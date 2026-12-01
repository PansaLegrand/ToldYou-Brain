"""Layer 8: statistical validation, walk-forward, sensitivity sweeps, and Monte Carlo."""

import json
from collections.abc import Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path

import numpy as np
from pydantic import BaseModel, ConfigDict

from toldyou_brain.analytics import BacktestSummary, summarize_backtest
from toldyou_brain.backtest import run_backtest
from toldyou_brain.config import Profile, fingerprint
from toldyou_brain.config.profile import (
    LowestPeSectorConfig,
    PullbackUptrendConfig,
    RelativeStrengthConfig,
    TrendMomentumConfig,
)
from toldyou_brain.contracts import ParentTrade
from toldyou_brain.core import DataQualityError, QualityGrade
from toldyou_brain.data import LoadedSnapshot, MarketHistory

_CAGR_TARGET = Decimal("0.15")
_MAX_DD_CEILING = Decimal("0.08")
_SENSITIVITY_DD_CEILING = Decimal("0.10")


class WalkForwardFold(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    fold_index: int
    start_session: str
    end_session: str
    sessions: int
    cagr: Decimal
    max_drawdown: Decimal
    sharpe: Decimal
    parent_trades: int
    parent_win_rate: Decimal


class PerturbationRow(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    parameter: str
    direction: str
    value: str
    cagr: Decimal
    max_drawdown: Decimal
    sharpe: Decimal
    parent_win_rate: Decimal


class MonteCarloSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    paths: int
    seed: int
    sample_unit: str
    sample_count: int
    p05_total_return: Decimal
    p50_total_return: Decimal
    p95_total_return: Decimal
    p50_max_drawdown: Decimal
    p95_max_drawdown: Decimal
    p99_max_drawdown: Decimal
    prob_drawdown_above_ceiling: Decimal


class MandateGate(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    gate: str
    passed: bool
    observed: str
    requirement: str


class ValidationReport(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    validation_id: str
    output_dir: Path
    profile_name: str
    profile_version: str
    profile_fingerprint: str
    snapshot_id: str
    quality_grade: QualityGrade
    full_summary: BacktestSummary
    in_sample_summary: BacktestSummary
    out_of_sample_summary: BacktestSummary
    walk_forward_folds: tuple[WalkForwardFold, ...]
    profitable_folds: int
    perturbations: tuple[PerturbationRow, ...]
    monte_carlo: MonteCarloSummary
    gates: tuple[MandateGate, ...]
    overall_passed: bool


def run_monte_carlo(
    parent_trades: Sequence[ParentTrade],
    initial_cash: Decimal,
    daily_equities: Sequence[Decimal],
    paths: int = 2_000,
    seed: int = 42,
    dd_ceiling: Decimal = _MAX_DD_CEILING,
) -> MonteCarloSummary:
    """Bootstrap resample parent trade P&L contributions (or daily returns if <2 trades)."""
    if paths < 10:
        raise ValueError("paths must be >= 10")
    rng = np.random.default_rng(seed)

    if len(parent_trades) >= 2 and initial_cash > 0:
        unit = "parent_trades"
        contribs = np.array(
            [float(t.net_pnl / initial_cash) for t in parent_trades], dtype=np.float64
        )
    else:
        unit = "daily_returns"
        eq = np.array([float(initial_cash)] + [float(x) for x in daily_equities], dtype=np.float64)
        contribs = np.diff(eq) / eq[:-1] if len(eq) > 1 else np.zeros(1, dtype=np.float64)

    m = len(contribs)
    idx = rng.integers(0, m, size=(paths, m))
    sampled = contribs[idx]

    # Additive equity-fraction compounding bounded above -0.99 per step.
    step_factors = np.clip(1.0 + sampled, 0.01, None)
    curves = np.concatenate(
        [np.ones((paths, 1), dtype=np.float64), np.cumprod(step_factors, axis=1)], axis=1
    )
    peaks = np.maximum.accumulate(curves, axis=1)
    dds = (peaks - curves) / peaks
    max_dds = np.max(dds, axis=1)
    term_rets = curves[:, -1] - 1.0

    p05_r, p50_r, p95_r = np.percentile(term_rets, [5, 50, 95])
    p50_d, p95_d, p99_d = np.percentile(max_dds, [50, 95, 99])
    breach_prob = float(np.mean(max_dds > float(dd_ceiling)))

    return MonteCarloSummary(
        paths=paths,
        seed=seed,
        sample_unit=unit,
        sample_count=m,
        p05_total_return=Decimal(f"{float(p05_r):.4f}"),
        p50_total_return=Decimal(f"{float(p50_r):.4f}"),
        p95_total_return=Decimal(f"{float(p95_r):.4f}"),
        p50_max_drawdown=Decimal(f"{float(p50_d):.4f}"),
        p95_max_drawdown=Decimal(f"{float(p95_d):.4f}"),
        p99_max_drawdown=Decimal(f"{float(p99_d):.4f}"),
        prob_drawdown_above_ceiling=Decimal(f"{breach_prob:.4f}"),
    )


def _perturbed_profiles(profile: Profile) -> list[tuple[str, str, str, Profile]]:
    """Build ±20% single-parameter perturbations around ``profile``."""
    variants: list[tuple[str, str, str, Profile]] = []

    for label, mult in [("-20%", Decimal("0.8")), ("+20%", Decimal("1.2"))]:
        atr_m = (profile.stops.atr_multiple * mult).quantize(Decimal("0.01"))
        p_atr = profile.model_copy(
            update={"stops": profile.stops.model_copy(update={"atr_multiple": atr_m})}
        )
        variants.append(("stops.atr_multiple", label, format(atr_m, "f"), p_atr))

        raw_risk = (profile.sizing.risk_per_position * mult).quantize(Decimal("0.0001"))
        capped_risk = min(raw_risk, profile.sizing.max_risk_per_position)
        p_risk = profile.model_copy(
            update={"sizing": profile.sizing.model_copy(update={"risk_per_position": capped_risk})}
        )
        variants.append(("sizing.risk_per_position", label, format(capped_risk, "f"), p_risk))

        tp_r = (profile.take_profit.stage1_r_multiple * mult).quantize(Decimal("0.01"))
        p_tp = profile.model_copy(
            update={
                "take_profit": profile.take_profit.model_copy(update={"stage1_r_multiple": tp_r})
            }
        )
        variants.append(("take_profit.stage1_r_multiple", label, format(tp_r, "f"), p_tp))

        t_sess = max(5, round(float(profile.stops.time_stop_sessions) * float(mult)))
        p_time = profile.model_copy(
            update={"stops": profile.stops.model_copy(update={"time_stop_sessions": t_sess})}
        )
        variants.append(("stops.time_stop_sessions", label, str(t_sess), p_time))

        sig = profile.signal
        if isinstance(sig, TrendMomentumConfig):
            new_slow = max(sig.fast_ma_period + 5, round(float(sig.slow_ma_period) * float(mult)))
            p_sig = profile.model_copy(
                update={"signal": sig.model_copy(update={"slow_ma_period": new_slow})}
            )
            variants.append(("signal.slow_ma_period", label, str(new_slow), p_sig))
        elif isinstance(sig, PullbackUptrendConfig):
            new_tr = max(sig.anchor_ma_period + 5, round(float(sig.trend_ma_period) * float(mult)))
            p_sig = profile.model_copy(
                update={"signal": sig.model_copy(update={"trend_ma_period": new_tr})}
            )
            variants.append(("signal.trend_ma_period", label, str(new_tr), p_sig))
        elif isinstance(sig, RelativeStrengthConfig):
            new_tr = max(15, round(float(sig.trend_ma_period) * float(mult)))
            p_sig = profile.model_copy(
                update={"signal": sig.model_copy(update={"trend_ma_period": new_tr})}
            )
            variants.append(("signal.trend_ma_period", label, str(new_tr), p_sig))
        elif isinstance(sig, LowestPeSectorConfig):
            new_reb = max(5, min(252, round(float(sig.rebalance_every_sessions) * float(mult))))
            p_sig = profile.model_copy(
                update={"signal": sig.model_copy(update={"rebalance_every_sessions": new_reb})}
            )
            variants.append(("signal.rebalance_every_sessions", label, str(new_reb), p_sig))

    return variants


def run_validation(
    snapshot: LoadedSnapshot,
    profile: Profile,
    data_dir: Path,
    evaluation_sessions: int | None = None,
    start_session: date | None = None,
    end_session: date | None = None,
    oos_fraction: Decimal = Decimal("0.30"),
    folds: int = 4,
    mc_paths: int = 2_000,
    seed: int = 42,
) -> ValidationReport:
    """Execute full IS/OOS, walk-forward, ±20% sensitivity, and Monte Carlo validation."""
    history = MarketHistory(
        snapshot.bars, snapshot.rates, snapshot.corporate_actions, snapshot.fundamentals
    )
    all_sessions = history.sessions
    if folds < 2:
        raise ValueError("folds must be >= 2")

    if start_session is not None or end_session is not None:
        lo = start_session or all_sessions[0]
        hi = end_session or all_sessions[-1]
        window = tuple(s for s in all_sessions if lo <= s <= hi)
        if len(window) < 20:
            raise DataQualityError(f"need at least 20 sessions between {lo} and {hi}")
    else:
        eval_len = evaluation_sessions or profile.backtest.evaluation_sessions
        if len(all_sessions) < eval_len or eval_len < 20:
            raise DataQualityError(
                f"snapshot has {len(all_sessions)} sessions; need at least {max(20, eval_len)}"
            )
        window = all_sessions[-eval_len:]
    prof_fp = fingerprint(profile)
    short_fp = prof_fp.removeprefix("sha256:")[:10]
    val_id = (
        f"val-{profile.profile.name}-{window[0].strftime('%Y%m%d')}"
        f"-{window[-1].strftime('%Y%m%d')}-{short_fp}"
    )
    out_dir = data_dir / "runs" / val_id
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1. Full window + strict 70/30 In-Sample / Out-of-Sample split.
    full_res = run_backtest(
        snapshot=snapshot,
        profile=profile,
        data_dir=data_dir,
        start_session=window[0],
        end_session=window[-1],
        persist_artefacts=True,
    )
    full_sum = summarize_backtest(full_res)

    split_idx = max(5, min(len(window) - 5, round(len(window) * float(Decimal(1) - oos_fraction))))
    is_res = run_backtest(
        snapshot=snapshot,
        profile=profile,
        data_dir=data_dir,
        start_session=window[0],
        end_session=window[split_idx - 1],
        persist_artefacts=False,
    )
    oos_res = run_backtest(
        snapshot=snapshot,
        profile=profile,
        data_dir=data_dir,
        start_session=window[split_idx],
        end_session=window[-1],
        persist_artefacts=False,
    )
    is_sum = summarize_backtest(is_res)
    oos_sum = summarize_backtest(oos_res)

    # 2. Sequential non-overlapping walk-forward folds.
    eff_folds = min(folds, len(window) // 5)
    edges = [round(i * len(window) / eff_folds) for i in range(eff_folds + 1)]
    wf_rows: list[WalkForwardFold] = []
    for idx in range(eff_folds):
        seg = window[edges[idx] : edges[idx + 1]]
        fold_res = run_backtest(
            snapshot=snapshot,
            profile=profile,
            data_dir=data_dir,
            start_session=seg[0],
            end_session=seg[-1],
            persist_artefacts=False,
        )
        fold_sum = summarize_backtest(fold_res)
        wf_rows.append(
            WalkForwardFold(
                fold_index=idx + 1,
                start_session=fold_sum.start_session,
                end_session=fold_sum.end_session,
                sessions=fold_sum.sessions,
                cagr=fold_sum.cagr,
                max_drawdown=fold_sum.max_drawdown,
                sharpe=fold_sum.sharpe,
                parent_trades=fold_sum.parent_trades,
                parent_win_rate=fold_sum.parent_win_rate,
            )
        )
    profitable_folds = sum(1 for f in wf_rows if f.cagr > 0)

    # 3. ±20% single-parameter sensitivity grid.
    pert_rows: list[PerturbationRow] = []
    for param, direction, val_str, p_var in _perturbed_profiles(profile):
        p_res = run_backtest(
            snapshot=snapshot,
            profile=p_var,
            data_dir=data_dir,
            start_session=window[0],
            end_session=window[-1],
            persist_artefacts=False,
        )
        p_sum = summarize_backtest(p_res)
        pert_rows.append(
            PerturbationRow(
                parameter=param,
                direction=direction,
                value=val_str,
                cagr=p_sum.cagr,
                max_drawdown=p_sum.max_drawdown,
                sharpe=p_sum.sharpe,
                parent_win_rate=p_sum.parent_win_rate,
            )
        )

    # 4. Seeded Monte Carlo resampling of parent round-trip trades.
    mc = run_monte_carlo(
        parent_trades=full_res.parent_trades,
        initial_cash=full_res.initial_cash,
        daily_equities=[pt.equity for pt in full_res.equity_curve],
        paths=mc_paths,
        seed=seed,
    )

    # 5. Mandate promotion gates.
    pos_pert = sum(1 for row in pert_rows if row.cagr > 0)
    worst_pert_dd = max((row.max_drawdown for row in pert_rows), default=Decimal(0))
    plateau_ok = (
        len(pert_rows) > 0
        and Decimal(pos_pert) / Decimal(len(pert_rows)) >= Decimal("0.75")
        and worst_pert_dd <= _SENSITIVITY_DD_CEILING
    )

    gates = (
        MandateGate(
            gate="data_quality_validated",
            passed=snapshot.manifest.quality_grade is QualityGrade.VALIDATED,
            observed=snapshot.manifest.quality_grade.value,
            requirement="validated (survivorship-free + cross-checked)",
        ),
        MandateGate(
            gate="oos_cagr_target",
            passed=oos_sum.cagr >= _CAGR_TARGET,
            observed=f"{oos_sum.cagr:+.2%}",
            requirement=f">= {_CAGR_TARGET:+.2%}",
        ),
        MandateGate(
            gate="oos_max_drawdown",
            passed=oos_sum.max_drawdown <= _MAX_DD_CEILING,
            observed=f"{oos_sum.max_drawdown:.2%}",
            requirement=f"<= {_MAX_DD_CEILING:.2%}",
        ),
        MandateGate(
            gate="monte_carlo_p95_drawdown",
            passed=mc.p95_max_drawdown <= _MAX_DD_CEILING,
            observed=f"{mc.p95_max_drawdown:.2%}",
            requirement=f"<= {_MAX_DD_CEILING:.2%}",
        ),
        MandateGate(
            gate="parameter_sensitivity_plateau",
            passed=plateau_ok,
            observed=f"{pos_pert}/{len(pert_rows)} positive, worst DD {worst_pert_dd:.2%}",
            requirement=">= 75% positive & worst DD <= 10.00%",
        ),
    )
    overall = all(g.passed for g in gates)

    report = ValidationReport(
        validation_id=val_id,
        output_dir=out_dir,
        profile_name=profile.profile.name,
        profile_version=profile.profile.version,
        profile_fingerprint=prof_fp,
        snapshot_id=snapshot.manifest.snapshot_id,
        quality_grade=snapshot.manifest.quality_grade,
        full_summary=full_sum,
        in_sample_summary=is_sum,
        out_of_sample_summary=oos_sum,
        walk_forward_folds=tuple(wf_rows),
        profitable_folds=profitable_folds,
        perturbations=tuple(pert_rows),
        monte_carlo=mc,
        gates=gates,
        overall_passed=overall,
    )

    (out_dir / "validation.json").write_text(
        json.dumps(report.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8"
    )
    md = render_validation_markdown(report)
    (out_dir / "validation_report.md").write_text(md, encoding="utf-8")
    return report


def render_validation_markdown(rep: ValidationReport) -> str:
    """Format a complete institutional validation report in Markdown."""
    verdict = "PASS (Ready for Paper Promotion)" if rep.overall_passed else "HOLD (Research Only)"
    f_s = rep.full_summary
    is_s = rep.in_sample_summary
    oos_s = rep.out_of_sample_summary
    mc = rep.monte_carlo

    gate_lines = "\n".join(
        f"| `{g.gate}` | {'PASS' if g.passed else 'FAIL'} | {g.observed} | {g.requirement} |"
        for g in rep.gates
    )
    wf_lines = "\n".join(
        f"| Fold {f.fold_index} | {f.start_session} → {f.end_session} ({f.sessions}d) | "
        f"{f.cagr:+.2%} | {f.max_drawdown:.2%} | {f.sharpe} | "
        f"{f.parent_trades} | {f.parent_win_rate:.1%} |"
        for f in rep.walk_forward_folds
    )
    pert_lines = "\n".join(
        f"| `{r.parameter}` | {r.direction} (`{r.value}`) | {r.cagr:+.2%} | "
        f"{r.max_drawdown:.2%} | {r.sharpe} | {r.parent_win_rate:.1%} |"
        for r in rep.perturbations
    )

    def _split_row(label: str, s: BacktestSummary) -> str:
        return (
            f"| **{label}** | {s.start_session} → {s.end_session} ({s.sessions}d) | "
            f"{s.cagr:+.2%} | {s.max_drawdown:.2%} | {s.sharpe} / {s.sortino} | "
            f"{s.parent_trades} | {s.parent_win_rate:.1%} | {s.avg_r_multiple:+.2f}R |"
        )

    split_lines = "\n".join(
        [
            _split_row("Full", f_s),
            _split_row("In-Sample (70%)", is_s),
            _split_row("Out-of-Sample (30%)", oos_s),
        ]
    )
    wf_ratio = f"{rep.profitable_folds}/{len(rep.walk_forward_folds)}"
    mc_ret = f"{mc.p05_total_return:+.2%} / {mc.p50_total_return:+.2%} / {mc.p95_total_return:+.2%}"
    mc_dd = f"{mc.p50_max_drawdown:.2%} / {mc.p95_max_drawdown:.2%} / {mc.p99_max_drawdown:.2%}"

    return f"""# Validation Report: `{rep.profile_name}` ({rep.profile_version})

- **Validation ID:** `{rep.validation_id}`
- **Verdict:** **{verdict}**
- **Snapshot:** `{rep.snapshot_id}` (data grade: **`{rep.quality_grade.value}`**)
- **Profile fingerprint:** `{rep.profile_fingerprint}`

## 1. Promotion Gates

| Gate | Status | Observed | Requirement |
| --- | --- | --- | --- |
{gate_lines}

## 2. In-Sample vs. Out-of-Sample Split

| Split | Window | CAGR | Max DD | Sharpe / Sortino | Parent Trades | Parent Win% | Avg R |
| --- | --- | --- | --- | --- | --- | --- | --- |
{split_lines}

## 3. Walk-Forward Folds ({wf_ratio} profitable)

| Fold | Window | CAGR | Max DD | Sharpe | Parent Trades | Parent Win% |
| --- | --- | --- | --- | --- | --- | --- |
{wf_lines}

## 4. Parameter Sensitivity (±20% One-at-a-Time)

| Parameter | Perturbation | CAGR | Max DD | Sharpe | Parent Win% |
| --- | --- | --- | --- | --- | --- |
{pert_lines}

## 5. Seeded Monte Carlo ({mc.paths} paths, seed={mc.seed}, `{mc.sample_unit}` n={mc.sample_count})

| Metric | Value |
| --- | --- |
| Terminal Return (5th / 50th / 95th pct) | {mc_ret} |
| Max Drawdown (50th / 95th / 99th pct) | {mc_dd} |
| P(Max Drawdown > 8.00%) | {mc.prob_drawdown_above_ceiling:.1%} |
"""


__all__ = [
    "MandateGate",
    "MonteCarloSummary",
    "PerturbationRow",
    "ValidationReport",
    "WalkForwardFold",
    "render_validation_markdown",
    "run_monte_carlo",
    "run_validation",
]
