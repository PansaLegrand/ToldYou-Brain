# Agent guidelines

Instructions for AI coding agents (and a quick brief for humans) working in this repository.

## Read first

- `docs/architecture.md`: layers, the functional core, determinism rules.
- `docs/strategy/README.md`: how strategy profiles change.
- `docs/decision-api.md`: Phase 6 HTTP Decision API (`v0.2`) and cross-repo build sequence with `ToldYou-Broker`.
- `docs/README.md`: which document to update for each kind of change.

## Hard rules

1. **Layers.** `src/toldyou_brain/<pkg>` may import only from lower layers listed in
   `docs/architecture.md`. New package ⇒ register it in `tests/architecture/test_layers.py`
   and in the architecture table.
2. **Decimal for money, prices, and ratios.** Never `float`. Parse TOML with `parse_float=Decimal`.
3. **No wall clock** (`datetime.now`, `date.today`, `time.time`) outside `cli.py` and `live/`.
   No stdlib `random`.
4. **No I/O in decision code.** Data reaches strategies through an as-of `MarketView`.
5. **Strategy profile edits** require: version bump, `docs/strategy/<name>/spec.md` update, and a
   new top entry in `changelog.md` with the fingerprint from
   `uv run toldyou profile fingerprint profiles/<name>.toml`. Tests fail otherwise.
6. **Never commit market data, secrets, or run outputs.**
7. **Do not weaken risk defaults, tests, or coverage thresholds** to make a build pass.

## Verify before finishing

```bash
uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest
```
