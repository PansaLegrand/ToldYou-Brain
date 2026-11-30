# Changelog

All notable changes to the code are documented here. Strategy rule changes are tracked
per profile in `docs/strategy/<name>/changelog.md`.

The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project
uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added
- Foundation docs: architecture, data, backtesting, reproducibility, ADRs 0001–0007.
- Strategy documentation workflow with version and fingerprint enforcement.
- Project scaffold: uv, ruff, mypy (strict), pytest + hypothesis, pre-commit, GitHub Actions CI.
- Core domain types (`Symbol`, `Side`, `Bar`) and Decimal money helpers.
- Strict strategy profile schema, loader, fingerprinting, and the `core70` profile.
- `toldyou` CLI: `version`, `profile validate`, `profile show`, `profile fingerprint`.
- Architecture tests for layering and wall-clock usage.
- Apache-2.0 `LICENSE`.
- End-to-end vertical pipeline across all layers (`contracts`, `data`, `features`, `signals`,
  `portfolio`, `risk`, `engine`, `backtest`, `analytics`, `live`, and `cli` commands
  `data ingest`, `backtest`, and `decide`) targeting user-curated North American ≥ \$10B sector
  leaders over a 1-year window (`core70` `0.2.0`).
