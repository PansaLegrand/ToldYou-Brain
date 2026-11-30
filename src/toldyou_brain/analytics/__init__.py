"""Layer 7: performance, parent round-trip metrics, Sortino/Calmar/turnover, and reports."""

from collections import Counter
from collections.abc import Sequence
from decimal import Decimal
from math import sqrt

import numpy as np
from pydantic import BaseModel, ConfigDict

from toldyou_brain.contracts import BacktestResult, ClosedSlice, ParentTrade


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
    sortino: Decimal
    calmar: Decimal
    annual_turnover: Decimal
    alpha_annual: Decimal
    beta: Decimal
    avg_exposure: Decimal
    min_cash_share: Decimal
    # Parent round-trip position metrics
    parent_trades: int
    parent_win_rate: Decimal
    parent_bull_win_rate: Decimal | None
    parent_non_bull_win_rate: Decimal | None
    parent_avg_win_pct: Decimal
    parent_avg_loss_pct: Decimal
    parent_payoff_ratio: Decimal
    parent_expectancy_pct: Decimal
    avg_r_multiple: Decimal
    tp1_hit_rate: Decimal
    # Slice-level diagnostics
    closed_trades: int
    win_rate: Decimal
    bull_win_rate: Decimal | None
    non_bull_win_rate: Decimal | None
    avg_win_pct: Decimal
    avg_loss_pct: Decimal
    payoff_ratio: Decimal
    expectancy_pct: Decimal
    exits_by_reason: dict[str, int]


def _win_rate(items: Sequence[ClosedSlice | ParentTrade]) -> Decimal | None:
    if not items:
        return None
    wins = sum(1 for item in items if item.net_pnl > 0)
    return Decimal(wins) / Decimal(len(items))


def summarize_backtest(result: BacktestResult) -> BacktestSummary:
    """Compute portfolio, parent-trade, slice, attribution, and regime metrics."""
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
    avg_eq = sum((pt.equity for pt in curve), start=Decimal(0)) / Decimal(n)
    min_cash_share = min(
        ((pt.cash / pt.equity) for pt in curve if pt.equity > 0), default=Decimal(1)
    )

    # One-way annualised portfolio turnover: (total buy+sell notional / 2) / avg_equity / years.
    traded_notional = sum(
        (Decimal(f.quantity) * f.fill_price for f in result.fills), start=Decimal(0)
    )
    turnover_f = (
        float((traded_notional / Decimal(2)) / avg_eq) / years if avg_eq > 0 and years > 0 else 0.0
    )

    eq_vals = np.array([float(initial)] + [float(pt.equity) for pt in curve], dtype=np.float64)
    port_rets = np.diff(eq_vals) / eq_vals[:-1]
    bm_vals = np.array([float(pt.benchmark_close) for pt in curve], dtype=np.float64)
    bm_rets = np.diff(bm_vals) / bm_vals[:-1] if len(bm_vals) > 1 else np.zeros_like(port_rets)

    vol_f = float(np.std(port_rets, ddof=1) * sqrt(252.0)) if len(port_rets) > 1 else 0.0
    mean_ann = float(np.mean(port_rets) * 252.0) if len(port_rets) > 0 else 0.0
    rf_annual = 0.035
    rf_daily = rf_annual / 252.0
    sharpe_f = (mean_ann - rf_annual) / vol_f if vol_f > 1e-9 else 0.0

    downside_diff = np.minimum(0.0, port_rets - rf_daily)
    downside_dev = (
        float(sqrt(float(np.mean(downside_diff**2))) * sqrt(252.0)) if len(port_rets) > 0 else 0.0
    )
    sortino_f = (mean_ann - rf_annual) / downside_dev if downside_dev > 1e-9 else 0.0
    calmar_f = cagr_f / float(max_dd) if max_dd > Decimal("0.0001") else 0.0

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

    # Parent round-trip statistics.
    parents = list(result.parent_trades)
    p_wins = [p for p in parents if p.net_pnl > 0]
    p_losses = [p for p in parents if p.net_pnl <= 0]
    p_wr = Decimal(len(p_wins)) / Decimal(len(parents)) if parents else Decimal(0)
    p_avg_win = (
        sum((p.return_pct for p in p_wins), start=Decimal(0)) / Decimal(len(p_wins))
        if p_wins
        else Decimal(0)
    )
    p_avg_loss = (
        abs(sum((p.return_pct for p in p_losses), start=Decimal(0)) / Decimal(len(p_losses)))
        if p_losses
        else Decimal(0)
    )
    p_payoff = (p_avg_win / p_avg_loss) if p_avg_loss > 0 else Decimal(0)
    p_exp = p_wr * p_avg_win - (Decimal(1) - p_wr) * p_avg_loss if parents else Decimal(0)
    avg_r = (
        sum((p.r_multiple for p in parents), start=Decimal(0)) / Decimal(len(parents))
        if parents
        else Decimal(0)
    )
    tp1_rate = (
        Decimal(sum(1 for p in parents if p.scaled_out)) / Decimal(len(parents))
        if parents
        else Decimal(0)
    )
    p_bull = [p for p in parents if p.regime_bullish_at_exit]
    p_non_bull = [p for p in parents if not p.regime_bullish_at_exit]

    # Slice-level statistics.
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
        sortino=Decimal(f"{sortino_f:.2f}"),
        calmar=Decimal(f"{calmar_f:.2f}"),
        annual_turnover=Decimal(f"{turnover_f:.2f}"),
        alpha_annual=Decimal(f"{alpha_ann_f:.4f}"),
        beta=Decimal(f"{beta_f:.2f}"),
        avg_exposure=avg_exp.quantize(Decimal("0.0001")),
        min_cash_share=min_cash_share.quantize(Decimal("0.0001")),
        parent_trades=len(parents),
        parent_win_rate=p_wr.quantize(Decimal("0.0001")),
        parent_bull_win_rate=_win_rate(p_bull),
        parent_non_bull_win_rate=_win_rate(p_non_bull),
        parent_avg_win_pct=p_avg_win.quantize(Decimal("0.0001")),
        parent_avg_loss_pct=p_avg_loss.quantize(Decimal("0.0001")),
        parent_payoff_ratio=p_payoff.quantize(Decimal("0.01")),
        parent_expectancy_pct=p_exp.quantize(Decimal("0.0001")),
        avg_r_multiple=avg_r.quantize(Decimal("0.01")),
        tp1_hit_rate=tp1_rate.quantize(Decimal("0.0001")),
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
    p_bull = (
        f"{summary.parent_bull_win_rate:.1%}" if summary.parent_bull_win_rate is not None else "n/a"
    )
    p_bear = (
        f"{summary.parent_non_bull_win_rate:.1%}"
        if summary.parent_non_bull_win_rate is not None
        else "n/a"
    )
    bull_wr = f"{summary.bull_win_rate:.1%}" if summary.bull_win_rate is not None else "n/a"
    bear_wr = f"{summary.non_bull_win_rate:.1%}" if summary.non_bull_win_rate is not None else "n/a"
    p_avg_w = f"+{summary.parent_avg_win_pct:.2%}"
    p_avg_l = f"-{summary.parent_avg_loss_pct:.2%}"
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
| Sharpe / Sortino / Calmar | {summary.sharpe} / {summary.sortino} / {summary.calmar} | — |
| Alpha (ann.) / Beta vs SPY | {summary.alpha_annual:+.2%} / {summary.beta} | — |
| Average Stock Exposure | {summary.avg_exposure:.1%} | Cap 70.0% |
| Minimum Cash Share | {summary.min_cash_share:.1%} | Floor ~30.0% (25% band) |
| Annual Portfolio Turnover | {summary.annual_turnover}x | — |

## Parent Round-Trip Trade Diagnostics

| Metric | Value |
| --- | --- |
| Closed Parent Positions | {summary.parent_trades} |
| Parent Win Rate | {summary.parent_win_rate:.1%} |
| Parent Win Rate (Bull / Non-Bull) | {p_bull} / {p_bear} |
| Parent Avg Win / Avg Loss | {p_avg_w} / {p_avg_l} |
| Parent Payoff Ratio | {summary.parent_payoff_ratio} |
| Parent Expectancy | {summary.parent_expectancy_pct:+.2%} |
| Mean Net R-Multiple | {summary.avg_r_multiple:+.2f}R |
| Stage-1 (+1.5R) Hit Rate | {summary.tp1_hit_rate:.1%} |

## Slice-Level Diagnostics

| Metric | Value |
| --- | --- |
| Closed Trade Slices | {summary.closed_trades} |
| Slice Win Rate (All / Bull / Non-Bull) | {summary.win_rate:.1%} ({bull_wr} / {bear_wr}) |
| Slice Payoff / Expectancy | {summary.payoff_ratio} / {summary.expectancy_pct:+.2%} |

## Exits by Reason

| Exit Reason | Count |
| --- | --- |
{exits_lines}
"""
    if result.run_dir.exists():
        (result.run_dir / "report.md").write_text(report, encoding="utf-8")
    return report


def render_comparison_table(rows: Sequence[tuple[BacktestResult, BacktestSummary]]) -> str:
    """Render a side-by-side Markdown comparison table for multiple profiles on one snapshot."""
    first_res, first_sum = rows[0]
    grade = first_res.quality_grade.value
    header_cols = (
        "| Profile | CAGR | Max DD | Sharpe / Sortino | Alpha / Beta | Avg Exp | "
        "Parent Trades | Parent Win% | Avg R | Turnover |"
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
            f"{s.max_drawdown:.2%} | {s.sharpe} / {s.sortino} | "
            f"{s.alpha_annual:+.2%} / {s.beta} | {s.avg_exposure:.1%} | "
            f"{s.parent_trades} | {s.parent_win_rate:.1%} | {s.avg_r_multiple:+.2f}R | "
            f"{s.annual_turnover}x |"
        )
    return "\n".join(lines) + "\n"


__all__ = [
    "BacktestSummary",
    "render_comparison_table",
    "render_markdown_report",
    "summarize_backtest",
]
