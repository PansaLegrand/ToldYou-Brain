## Summary

<!-- What changed and why. Link issues. -->

## Type of change

- [ ] Code (no strategy behaviour change)
- [ ] Strategy profile change
- [ ] Backtest assumptions (fills, costs, validation): historical results will shift
- [ ] Docs only

## Checklist

- [ ] `uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest` pass
- [ ] Docs updated per the table in [`docs/README.md`](../docs/README.md#which-document-do-i-update)
- [ ] Root `CHANGELOG.md` updated for user-facing changes

### If a strategy profile changed

- [ ] Version bumped (MAJOR/MINOR/PATCH per [`docs/strategy/README.md`](../docs/strategy/README.md#versioning))
- [ ] `spec.md` and `changelog.md` updated, with the new fingerprint
- [ ] Experiment note linked, with baseline vs. candidate on the same snapshot
