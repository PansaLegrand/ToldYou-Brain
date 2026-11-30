"""Layer 7: performance, alpha/beta attribution, regime splits, and comparison reports."""

from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from math import sqrt

import numpy as np
from pydantic import BaseModel, ConfigDict

from toldyou_brain.contracts import BacktestResult, ClosedSlice


class BacktestSummary(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    sessions: int
    start_session: str
    end_session: str
    initial_equity: Decimal
    final_equity: Decimal
    total_return: Decimal
    cagr: Decimal
    benchmark_return: Decimal
    max_drawdown: Decimal
    annual_volatility: Decimal
    sharpe: Decimal
    alpha_annual: Decimal
    beta: Decimal
    avg_exposure: Decimal
    min_cash_share: Decimal
    closed_trades: int
    win_rate: Decimal
    bull_win_rate: Decimal | None
    non_bull_win_rate: Decimal | None
    avg_win_pct: Decimal
    avg_loss_pct: Decimal
    payoff_ratio: Decimal
    expectancy_pct: Decimal
    exits_by_reason: dict[str, int]


def _win_rate(slices: list[ClosedSlice]) -> Decimal | None:
    if not slices:
        return None
    wins = sum(1 for s in slices if s.net_pnl > 0)
    return Decimal(wins) / Decimal(len(slices))


def summarize_backtest(result: BacktestResult) -> BacktestSummary:
    """Compute portfolio, trade, attribution, and regime metrics from ``BacktestResult``."""
    curve = result.equity_curve
    n = len(curve)
    initial = result.initial_cash
    final = curve[-1].equity
    total_ret = (final - initial) / initial
    years = float(n) / 252.0
    cagr_f = (float(final / initial) ** (1.0 / years) - 1.0) if years > 0 else 0.0

    b0 = curve[0].benchmark_close
    bn = curve[-1].benchmark_close
    bench_ret = (bn - b0) / b0 if b0 > 0 else Decimal(0)

    max_dd = max((pt.drawdown for pt in curve), default=Decimal(0))
    avg_exp = sum((pt.exposure for pt in curve), start=Decimal(0)) / Decimal(n)
    min_cash_share = min(
        ((pt.cash / pt.equity) for pt in curve if pt.equity > 0), default=Decimal(1)
    )

    eq_vals = np.array([float(initial)] + [float(pt.equity) for pt in curve], dtype=np.float64)
    port_rets = np.diff(eq_vals) / eq_vals[:-1]
    bm_vals = np.array([float(pt.benchmark_close) for pt in curve], dtype=np.float64)
    bm_rets = np.diff(bm_vals) / bm_vals[:-1] if len(bm_vals) > 1 else np.zeros_like(port_rets)

    vol_f = float(np.std(port_rets, ddof=1) * sqrt(252.0)) if len(port_rets) > 1 else 0.0
    mean_ann = float(np.mean(port_rets) * 252.0) if len(port_rets) > 0 else 0.0
    rf_approx = 0.035
    sharpe_f = (mean_ann - rf_approx) / vol_f if vol_f > 1e-9 else 0.0

    aligned_port = port_rets[1:] if len(port_rets) > len(bm_rets) else port_rets
    if (
        len(aligned_port) > 2
        and len(bm_rets) == len(aligned_port)
        and float(np.var(bm_rets)) > 1e-12
    ):
        cov = np.cov(aligned_port, bm_rets, ddof=1)
        beta_f = float(cov[0, 1] / cov[1, 1])
        alpha_daily = float(np.mean(aligned_port)) - beta_f * float(np.mean(bm_rets))
        alpha_ann_f = alpha_daily * 252.0
    else:
        beta_f = 0.0
        alpha_ann_f = 0.0

    slices = list(result.closed_slices)
    wins = [s for s in slices if s.net_pnl > 0]
    losses = [s for s in slices if s.net_pnl <= 0]
    win_rate = Decimal(len(wins)) / Decimal(len(slices)) if slices else Decimal(0)
    avg_win = (
        sum((s.return_pct for s in wins), start=Decimal(0)) / Decimal(len(wins))
        if wins
        else Decimal(0)
    )
    avg_loss = (
        abs(sum((s.return_pct for s in losses), start=Decimal(0)) / Decimal(len(losses)))
        if losses
        else Decimal(0)
    )
    payoff = (avg_win / avg_loss) if avg_loss > 0 else Decimal(0)
    expectancy = win_rate * avg_win - (Decimal(1) - win_rate) * avg_loss if slices else Decimal(0)

    bull_slices = [s for s in slices if s.regime_bullish_at_exit]
    non_bull_slices = [s for s in slices if not s.regime_bullish_at_exit]
    reason_counts = dict(sorted(Counter(s.reason.value for s in slices).items()))

    return BacktestSummary(
        sessions=n,
        start_session=curve[0].session.isoformat(),
        end_session=curve[-1].session.isoformat(),
        initial_equity=initial.quantize(Decimal("0.01")),
        final_equity=final.quantize(Decimal("0.01")),
        total_return=total_ret.quantize(Decimal("0.0001")),
        cagr=Decimal(f"{cagr_f:.4f}"),
        benchmark_return=bench_ret.quantize(Decimal("0.0001")),
        max_drawdown=max_dd.quantize(Decimal("0.0001")),
        annual_volatility=Decimal(f"{vol_f:.4f}"),
        sharpe=Decimal(f"{sharpe_f:.2f}"),
        alpha_annual=Decimal(f"{alpha_ann_f:.4f}"),
        beta=Decimal(f"{beta_f:.2f}"),
        avg_exposure=avg_exp.quantize(Decimal("0.0001")),
        min_cash_share=min_cash_share.quantize(Decimal("0.0001")),
        closed_trades=len(slices),
        win_rate=win_rate.quantize(Decimal("0.0001")),
        bull_win_rate=_win_rate(bull_slices),
        non_bull_win_rate=_win_rate(non_bull_slices),
        avg_win_pct=avg_win.quantize(Decimal("0.0001")),
        avg_loss_pct=avg_loss.quantize(Decimal("0.0001")),
        payoff_ratio=payoff.quantize(Decimal("0.01")),
        expectancy_pct=expectancy.quantize(Decimal("0.0001")),
        exits_by_reason=reason_counts,
    )


def render_markdown_report(result: BacktestResult, summary: BacktestSummary) -> str:
    """Format a human-readable Markdown report and save it to ``result.run_dir / 'report.md'``."""
    bull_wr = f"{summary.bull_win_rate:.1%}" if summary.bull_win_rate is not None else "n/a"
    bear_wr = f"{summary.non_bull_win_rate:.1%}" if summary.non_bull_win_rate is not None else "n/a"
    exits_lines = (
        "\n".join(f"| `{reason}` | {count} |" for reason, count in summary.exits_by_reason.items())
        or "| *(none)* | 0 |"
    )

    report = f"""# Backtest Report: `{result.profile_name}` ({result.profile_version})

- **Run ID:** `{result.run_id}`
- **Snapshot:** `{result.snapshot_id}` (data quality grade: **`{result.quality_grade.value}`**)
- **Profile fingerprint:** `{result.profile_fingerprint}`
- **Window:** {summary.start_session} → {summary.end_session} ({summary.sessions} sessions)

## Portfolio Summary

| Metric | Value | Mandate Check |
| --- | --- | --- |
| Initial Equity | ${summary.initial_equity:,.2f} | — |
| Final Equity | ${summary.final_equity:,.2f} | — |
| Total Return | {summary.total_return:+.2%} | — |
| Annualised Return (CAGR) | {summary.cagr:+.2%} | Target ≥ +15.00% |
| Benchmark Total Return (SPY) | {summary.benchmark_return:+.2%} | — |
| Max Drawdown | {summary.max_drawdown:.2%} | Target ≤ 8.00% |
| Annual Volatility | {summary.annual_volatility:.2%} | — |
| Sharpe Ratio (rf≈3.5%) | {summary.sharpe} | — |
| Alpha (ann.) / Beta vs SPY | {summary.alpha_annual:+.2%} / {summary.beta} | — |
| Average Stock Exposure | {summary.avg_exposure:.1%} | Cap 70.0% |
| Minimum Cash Share | {summary.min_cash_share:.1%} | Floor ~30.0% (25% band) |

## Trade & Regime Diagnostics

| Metric | Value |
| --- | --- |
| Closed Trade Slices | {summary.closed_trades} |
| Overall Win Rate | {summary.win_rate:.1%} |
| Win Rate (Bull Regime / Non-Bull) | {bull_wr} / {bear_wr} |
| Avg Win / Avg Loss | +{summary.avg_win_pct:.2%} / -{summary.avg_loss_pct:.2%} |
| Payoff Ratio | {summary.payoff_ratio} |
| Expectancy per Slice | {summary.expectancy_pct:+.2%} |

## Exits by Reason

| Exit Reason | Count |
| --- | --- |
{exits_lines}
"""
    (result.run_dir / "report.md").write_text(report, encoding="utf-8")
    return report


def render_comparison_table(rows: Sequence[tuple[BacktestResult, BacktestSummary]]) -> str:
    """Render a side-by-side Markdown comparison table for multiple profiles on one snapshot."""
    first_res, first_sum = rows[0]
    grade = first_res.quality_grade.value
    header_cols = (
        "| Profile | CAGR | Max DD | Sharpe | Alpha / Beta | Avg Exp | "
        "Slices | Win Rate | Payoff | Expectancy |"
    )
    lines = [
        f"# Strategy Comparison (`{first_res.snapshot_id}`, grade: `{grade}`)",
        "",
        f"- **Window:** {first_sum.start_session} → {first_sum.end_session} "
        f"({first_sum.sessions} sessions, SPY total return: {first_sum.benchmark_return:+.2%})",
        "",
        header_cols,
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for res, s in rows:
        lines.append(
            f"| `{res.profile_name}` ({res.profile_version}) | {s.cagr:+.2%} | "
            f"{s.max_drawdown:.2%} | {s.sharpe} | {s.alpha_annual:+.2%} / {s.beta} | "
            f"{s.avg_exposure:.1%} | {s.closed_trades} | {s.win_rate:.1%} | "
            f"{s.payoff_ratio} | {s.expectancy_pct:+.2%} |"
        )
    return "\n".join(lines) + "\n"


__all__ = [
    "BacktestSummary",
    "render_comparison_table",
    "render_markdown_report",
    "summarize_backtest",
]
