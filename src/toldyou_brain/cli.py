"""``toldyou`` command-line entry point (layer 9)."""

import argparse
import json
import sys
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from math import ceil
from pathlib import Path

from toldyou_brain import __version__
from toldyou_brain.analytics import (
    BacktestSummary,
    render_comparison_table,
    render_markdown_report,
    summarize_backtest,
)
from toldyou_brain.backtest import run_backtest
from toldyou_brain.config import ProfileError, fingerprint, load_profile
from toldyou_brain.contracts import BacktestResult
from toldyou_brain.core import Symbol, ToldYouError
from toldyou_brain.data import (
    BarProvider,
    CsvDirBarProvider,
    CsvFundamentalsProvider,
    CsvRateProvider,
    FredCsvRateProvider,
    FundamentalsProvider,
    RateProvider,
    SecEdgarFundamentalsProvider,
    SyntheticBarProvider,
    SyntheticFundamentalsProvider,
    SyntheticRateProvider,
    YFinanceBarProvider,
    list_snapshots,
    load_snapshot,
    nyse_sessions,
    resolve_data_dir,
    set_snapshot_alias,
    validate_dataset,
    write_snapshot,
)
from toldyou_brain.live import run_live_session
from toldyou_brain.validation import render_validation_markdown, run_validation


def _parse_opt_date(raw: str | None) -> date | None:
    return date.fromisoformat(raw) if raw is not None else None


def _cmd_version(_: argparse.Namespace) -> int:
    print(__version__)
    return 0


def _cmd_profile_validate(args: argparse.Namespace) -> int:
    failed = False
    for path in args.paths:
        try:
            profile = load_profile(path)
        except ProfileError as exc:
            print(f"FAIL {exc}", file=sys.stderr)
            failed = True
            continue
        meta = profile.profile
        print(f"OK   {path} ({meta.name} {meta.version}, {meta.status}) {fingerprint(profile)}")
    return 1 if failed else 0


def _cmd_profile_show(args: argparse.Namespace) -> int:
    try:
        profile = load_profile(args.path)
    except ProfileError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    document = {"fingerprint": fingerprint(profile), **profile.model_dump(mode="json")}
    print(json.dumps(document, indent=2))
    return 0


def _cmd_profile_fingerprint(args: argparse.Namespace) -> int:
    try:
        profile = load_profile(args.path)
    except ProfileError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    print(fingerprint(profile))
    return 0


def _select_providers(
    provider_name: str, data_dir: Path, csv_dir: Path | None
) -> tuple[BarProvider, RateProvider, FundamentalsProvider]:
    if provider_name == "synthetic":
        return SyntheticBarProvider(), SyntheticRateProvider(), SyntheticFundamentalsProvider()
    if provider_name == "yfinance":
        return (
            YFinanceBarProvider(cache_dir=data_dir / "raw" / "yfinance"),
            FredCsvRateProvider(),
            SecEdgarFundamentalsProvider(cache_dir=data_dir / "raw" / "sec_edgar"),
        )
    if provider_name == "csv":
        if csv_dir is None:
            raise ToldYouError("--csv-dir is required when --provider=csv")
        return (
            CsvDirBarProvider(csv_dir),
            CsvRateProvider(csv_dir),
            CsvFundamentalsProvider(csv_dir),
        )
    raise ToldYouError(f"unsupported provider: {provider_name}")


def _latest_completed_nyse_session(anchor: date) -> date:
    recent = nyse_sessions(anchor - timedelta(days=14), anchor)
    return recent[-1] if recent else anchor


def _cmd_data_ingest(args: argparse.Namespace) -> int:
    try:
        profiles = [load_profile(p) for p in args.profile]
        data_dir = resolve_data_dir(args.data_dir)
        raw_end = (
            date.fromisoformat(args.end)
            if args.end is not None
            else datetime.now(tz=UTC).date() - timedelta(days=1)
        )
        end_date = _latest_completed_nyse_session(raw_end)

        min_sessions = max(
            (args.sessions or prof.backtest.evaluation_sessions) + prof.warmup_sessions
            for prof in profiles
        )
        calendar_days = ceil(min_sessions * 1.60) + 20
        start_date = end_date - timedelta(days=calendar_days)

        bar_provider, rate_provider, fund_provider = _select_providers(
            args.provider, data_dir, args.csv_dir
        )
        symbols: list[Symbol] = sorted({sym for prof in profiles for sym in prof.required_symbols})
        bars, actions = bar_provider.fetch_bars_and_actions(symbols, start=start_date, end=end_date)
        rates = rate_provider.fetch_rates(
            profiles[0].allocation.cash_yield_series, start=start_date, end=end_date
        )
        fund_symbols: list[Symbol] = sorted(
            {
                sym
                for prof in profiles
                if args.with_fundamentals or prof.signal.requires_fundamentals
                for sym in prof.required_symbols
            }
        )
        need_fundamentals = bool(fund_symbols)
        fundamentals = (
            fund_provider.fetch_fundamentals(fund_symbols, start=start_date, end=end_date)
            if need_fundamentals
            else []
        )
        providers = [bar_provider.name, rate_provider.name]
        grades = [bar_provider.quality_grade, rate_provider.quality_grade]
        if need_fundamentals:
            providers.append(fund_provider.name)
            grades.append(fund_provider.quality_grade)

        summary = validate_dataset(
            bars=bars,
            rates=rates,
            required_symbols=symbols,
            min_sessions=min_sessions,
            corporate_actions=actions,
            fundamentals=fundamentals,
        )
        manifest = write_snapshot(
            data_dir=data_dir,
            bars=bars,
            rates=rates,
            summary=summary,
            providers=providers,
            grades=grades,
            corporate_actions=actions,
            fundamentals=fundamentals,
        )
        if args.alias:
            set_snapshot_alias(data_dir, args.alias, manifest.snapshot_id)
    except (ToldYouError, ValueError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1

    alias_note = f" alias={args.alias}" if args.alias else ""
    fund_note = f" fundamentals={summary.fundamental_points}" if summary.fundamental_points else ""
    print(
        f"OK   snapshot={manifest.snapshot_id}{alias_note} grade={manifest.quality_grade.value} "
        f"symbols={summary.symbol_count} bars={summary.total_bars} "
        f"actions={summary.corporate_actions}{fund_note} "
        f"range={summary.first_session}..{summary.last_session}"
    )
    return 0


def _cmd_data_list(args: argparse.Namespace) -> int:
    data_dir = resolve_data_dir(args.data_dir)
    entries = list_snapshots(data_dir)
    if not entries:
        print(f"No snapshots stored in {data_dir / 'snapshots'}")
        return 0
    print(
        "| Snapshot ID | Aliases | Range | Symbols | Bars | Actions | Grade | Providers |\n"
        "| --- | --- | --- | --- | --- | --- | --- | --- |"
    )
    for manifest, aliases, is_latest in entries:
        tags = list(aliases)
        if is_latest:
            tags.append("latest")
        tag_str = ", ".join(f"`{t}`" for t in tags) if tags else "—"
        s = manifest.summary
        prov_str = ", ".join(manifest.providers)
        print(
            f"| `{manifest.snapshot_id}` | {tag_str} | {s.first_session}..{s.last_session} | "
            f"{s.symbol_count} | {s.total_bars} | {s.corporate_actions} | "
            f"`{manifest.quality_grade.value}` | {prov_str} |"
        )
    return 0


def _cmd_data_alias(args: argparse.Namespace) -> int:
    try:
        data_dir = resolve_data_dir(args.data_dir)
        resolved = set_snapshot_alias(data_dir, args.alias, args.snapshot)
    except ToldYouError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1
    print(f"OK   alias {args.alias!r} -> {resolved}")
    return 0


def _cmd_backtest(args: argparse.Namespace) -> int:
    try:
        profile = load_profile(args.profile)
        data_dir = resolve_data_dir(args.data_dir)
        snapshot = load_snapshot(data_dir, snapshot_id=args.snapshot)
        result = run_backtest(
            snapshot=snapshot,
            profile=profile,
            data_dir=data_dir,
            evaluation_sessions=args.sessions,
            start_session=_parse_opt_date(args.start),
            end_session=_parse_opt_date(args.end),
        )
        summary = summarize_backtest(result)
        report = render_markdown_report(result, summary)
    except (ToldYouError, ValueError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1

    print(report)
    print(f"Artefacts written to: {result.run_dir}")
    return 0


def _cmd_compare(args: argparse.Namespace) -> int:
    try:
        profiles = [load_profile(p) for p in args.profiles]
        data_dir = resolve_data_dir(args.data_dir)
        snapshot = load_snapshot(data_dir, snapshot_id=args.snapshot)
        start_dt = _parse_opt_date(args.start)
        end_dt = _parse_opt_date(args.end)
        rows: list[tuple[BacktestResult, BacktestSummary]] = []
        for profile in profiles:
            res = run_backtest(
                snapshot=snapshot,
                profile=profile,
                data_dir=data_dir,
                evaluation_sessions=args.sessions,
                start_session=start_dt,
                end_session=end_dt,
            )
            summ = summarize_backtest(res)
            render_markdown_report(res, summ)
            rows.append((res, summ))
    except (ToldYouError, ValueError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1

    print(render_comparison_table(rows), end="")
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    try:
        profile = load_profile(args.profile)
        data_dir = resolve_data_dir(args.data_dir)
        snapshot = load_snapshot(data_dir, snapshot_id=args.snapshot)
        report = run_validation(
            snapshot=snapshot,
            profile=profile,
            data_dir=data_dir,
            evaluation_sessions=args.sessions,
            start_session=_parse_opt_date(args.start),
            end_session=_parse_opt_date(args.end),
            folds=args.folds,
            mc_paths=args.mc_paths,
            seed=args.seed,
        )
    except (ToldYouError, ValueError) as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1

    print(render_validation_markdown(report))
    print(f"Validation artefacts written to: {report.output_dir}")
    return 0


def _cmd_decide(args: argparse.Namespace) -> int:
    try:
        profile = load_profile(args.profile)
        data_dir = resolve_data_dir(args.data_dir)
        snapshot = load_snapshot(data_dir, snapshot_id=args.snapshot)
        out = run_live_session(
            snapshot=snapshot,
            profile=profile,
            data_dir=data_dir,
            account_path=args.account,
        )
    except ToldYouError as exc:
        print(f"FAIL {exc}", file=sys.stderr)
        return 1

    payload = {
        "run_id": out.decision.run_id,
        "session_as_of": out.decision.session_as_of,
        "equity": format(out.decision.equity, "f"),
        "regime_bullish": out.decision.regime_bullish,
        "breaker_active": out.decision.breaker.breaker_active,
        "intents_count": len(out.decision.intents),
        "intents_path": str(out.intents_path),
        "audit_path": str(out.audit_path),
        "intents": [intent.model_dump(mode="json") for intent in out.decision.intents],
    }
    print(json.dumps(payload, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="toldyou", description="ToldYou-Brain command line.")
    commands = parser.add_subparsers(dest="command", required=True)

    version = commands.add_parser("version", help="print the package version")
    version.set_defaults(handler=_cmd_version)

    profile = commands.add_parser("profile", help="work with strategy profiles")
    profile_commands = profile.add_subparsers(dest="profile_command", required=True)

    validate = profile_commands.add_parser("validate", help="validate one or more profiles")
    validate.add_argument("paths", nargs="+", type=Path)
    validate.set_defaults(handler=_cmd_profile_validate)

    show = profile_commands.add_parser("show", help="print a parsed profile as JSON")
    show.add_argument("path", type=Path)
    show.set_defaults(handler=_cmd_profile_show)

    fp = profile_commands.add_parser("fingerprint", help="print a profile's fingerprint")
    fp.add_argument("path", type=Path)
    fp.set_defaults(handler=_cmd_profile_fingerprint)

    data = commands.add_parser("data", help="ingest, list, and alias market data snapshots")
    data_commands = data.add_subparsers(dest="data_command", required=True)

    ingest = data_commands.add_parser("ingest", help="fetch bars + rates and freeze a snapshot")
    ingest.add_argument("--profile", required=True, nargs="+", type=Path)
    ingest.add_argument(
        "--provider",
        choices=("yfinance", "synthetic", "csv"),
        default="yfinance",
        help="market data source (default: yfinance; use synthetic for offline runs)",
    )
    ingest.add_argument("--csv-dir", type=Path, default=None)
    ingest.add_argument("--end", type=str, default=None, help="end session YYYY-MM-DD")
    ingest.add_argument("--sessions", type=int, default=None, help="override evaluation sessions")
    ingest.add_argument("--alias", type=str, default=None, help="assign reusable alias to snapshot")
    ingest.add_argument(
        "--with-fundamentals",
        action="store_true",
        help="also fetch point-in-time SEC EDGAR / synthetic fundamentals",
    )
    ingest.add_argument("--data-dir", type=Path, default=None)
    ingest.set_defaults(handler=_cmd_data_ingest)

    ls_cmd = data_commands.add_parser("list", help="list stored snapshots and aliases")
    ls_cmd.add_argument("--data-dir", type=Path, default=None)
    ls_cmd.set_defaults(handler=_cmd_data_list)

    alias_cmd = data_commands.add_parser("alias", help="bind a human-readable alias to a snapshot")
    alias_cmd.add_argument("alias", type=str)
    alias_cmd.add_argument("snapshot", type=str, help="snapshot id or existing alias")
    alias_cmd.add_argument("--data-dir", type=Path, default=None)
    alias_cmd.set_defaults(handler=_cmd_data_alias)

    bt = commands.add_parser("backtest", help="run a daily event-driven backtest")
    bt.add_argument("--profile", required=True, type=Path)
    bt.add_argument("--snapshot", type=str, default=None, help="snapshot id or alias")
    bt.add_argument("--sessions", type=int, default=None, help="override evaluation sessions")
    bt.add_argument("--start", type=str, default=None, help="window start YYYY-MM-DD")
    bt.add_argument("--end", type=str, default=None, help="window end YYYY-MM-DD")
    bt.add_argument("--data-dir", type=Path, default=None)
    bt.set_defaults(handler=_cmd_backtest)

    cmp = commands.add_parser("compare", help="compare multiple profiles on the same snapshot")
    cmp.add_argument("profiles", nargs="+", type=Path)
    cmp.add_argument("--snapshot", type=str, default=None, help="snapshot id or alias")
    cmp.add_argument("--sessions", type=int, default=None, help="override evaluation sessions")
    cmp.add_argument("--start", type=str, default=None, help="window start YYYY-MM-DD")
    cmp.add_argument("--end", type=str, default=None, help="window end YYYY-MM-DD")
    cmp.add_argument("--data-dir", type=Path, default=None)
    cmp.set_defaults(handler=_cmd_compare)

    val = commands.add_parser(
        "validate", help="run IS/OOS, walk-forward, sensitivity, and Monte Carlo validation"
    )
    val.add_argument("--profile", required=True, type=Path)
    val.add_argument("--snapshot", type=str, default=None, help="snapshot id or alias")
    val.add_argument("--sessions", type=int, default=None, help="override evaluation sessions")
    val.add_argument("--start", type=str, default=None, help="window start YYYY-MM-DD")
    val.add_argument("--end", type=str, default=None, help="window end YYYY-MM-DD")
    val.add_argument("--folds", type=int, default=4, help="walk-forward folds (default: 4)")
    val.add_argument("--mc-paths", type=int, default=2000, help="Monte Carlo paths (default: 2000)")
    val.add_argument("--seed", type=int, default=42, help="Monte Carlo RNG seed (default: 42)")
    val.add_argument("--data-dir", type=Path, default=None)
    val.set_defaults(handler=_cmd_validate)

    dec = commands.add_parser("decide", help="emit next-session order intents from latest snapshot")
    dec.add_argument("--profile", required=True, type=Path)
    dec.add_argument("--snapshot", type=str, default=None, help="snapshot id or alias")
    dec.add_argument("--account", type=Path, default=None, help="executor AccountSnapshot JSON")
    dec.add_argument("--data-dir", type=Path, default=None)
    dec.set_defaults(handler=_cmd_decide)

    return parser


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    result: int = args.handler(args)
    return result


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
