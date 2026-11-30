# Contributing

Thanks for helping. Please read [docs/README.md](docs/README.md) and
[docs/architecture.md](docs/architecture.md) before your first PR.

## Setup

```bash
uv sync                      # creates .venv with Python 3.12 and dev tools
uv run pre-commit install    # optional: run checks on every commit
```

## Everyday commands

| Task | Command |
| --- | --- |
| Run tests | `uv run pytest` |
| Tests with coverage | `uv run pytest --cov` |
| Lint / auto-fix | `uv run ruff check --fix` |
| Format | `uv run ruff format` |
| Type-check | `uv run mypy` |
| Validate profiles | `uv run toldyou profile validate profiles/*.toml` |
| Profile fingerprint | `uv run toldyou profile fingerprint profiles/core70.toml` |

## Non-negotiables

1. **Tests for new behaviour.** Risk and sizing code gets property-based tests (hypothesis).
2. **No floats for money, prices, or risk ratios.** Use `Decimal` (see ADR-0005).
3. **No wall clock or unseeded randomness in decision code** (see architecture §4).
4. **Respect the layers.** A package imports only from lower layers.
5. **Docs move with code.** See the "Which document do I update?" table in `docs/README.md`.
6. **Strategy changes follow [docs/strategy/README.md](docs/strategy/README.md)**: version bump,
   spec, changelog with fingerprint, and evidence.

## Commits and PRs

- [Conventional Commits](https://www.conventionalcommits.org/): `feat:`, `fix:`, `docs:`,
  `refactor:`, `test:`, `chore:`, and `strategy(core70):` for profile changes.
- Keep PRs focused. Fill in the PR template.
- Significant technical decisions get an ADR in `docs/adr/`.
