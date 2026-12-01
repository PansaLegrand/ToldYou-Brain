# Documentation

Docs in this repo are part of the code: they are reviewed in the same PR and some of them are
checked by tests. If the docs and the code disagree, that is a bug.

## Map

| Document | Answers |
| --- | --- |
| [architecture.md](architecture.md) | How the system is structured; layers; determinism rules |
| [data.md](data.md) | Do we need a database? Where data comes from; storage; quality gate |
| [backtesting.md](backtesting.md) | How the simulator works; fill/cost assumptions; validation protocol |
| [reproducibility.md](reproducibility.md) | How runs stay reproducible; how the live job runs reliably |
| [decision-api.md](decision-api.md) | Phase 6 HTTP Decision API (`v0.2`) and `ToldYou-Broker` integration spec |
| [strategy/](strategy/README.md) | How strategy profiles are versioned and changed |
| [strategy/core70/spec.md](strategy/core70/spec.md) | The current `core70` rules and the reasoning behind each |
| [strategy/core70-wise/spec.md](strategy/core70-wise/spec.md) | PnL-cushion-scaled 3-tranche bull-runner sell strategy (`core70-wise`) |
| [strategy/core70-pullback/spec.md](strategy/core70-pullback/spec.md) | Controlled RSI pullback-bounce variant (`core70-pullback`) |
| [strategy/core70-rs/spec.md](strategy/core70-rs/spec.md) | Volatility-adjusted relative-strength variant (`core70-rs`) |
| [strategy/value8-pe/spec.md](strategy/value8-pe/spec.md) | Cross-sectional 8-sector lowest trailing P/E value strategy (`value8-pe`) |
| [strategy/value8-pe-trend/spec.md](strategy/value8-pe-trend/spec.md) | Trend-confirmed 8-sector lowest trailing P/E variant (`value8-pe-trend`) |
| [strategy/core70/changelog.md](strategy/core70/changelog.md) | Every `core70` rule change, with evidence |
| [experiments/](experiments/README.md) | Research notes: hypotheses, results, decisions |
| [adr/](adr/) | Architecture Decision Records: why things are the way they are |

## Which document do I update?

| You changed... | Update |
| --- | --- |
| A strategy parameter or rule | Profile TOML, `spec.md`, `changelog.md` (version + fingerprint), an experiment note |
| A new package or a layer boundary | `architecture.md`, `tests/architecture/test_layers.py` |
| A dataset, provider, or storage layout | `data.md` (and an ADR if it's a new direction) |
| Fill, cost, or validation rules | `backtesting.md`, root `CHANGELOG.md` (results will shift) |
| How the live job runs | `reproducibility.md` |
| A significant, hard-to-reverse technical choice | New ADR in `adr/` |
| User-facing behaviour (CLI, contracts) | Root `CHANGELOG.md`, `README.md` if relevant |

## What tests enforce

- Every profile has a `spec.md` and `changelog.md` whose version and fingerprint match the TOML.
- Every package under `src/toldyou_brain/` is registered in the layer map and named in `architecture.md`.
- Decision code does not read the wall clock.

## ADR conventions

Copy [adr/0000-template.md](adr/0000-template.md), take the next number, and never edit an
accepted ADR's decision. Supersede it with a new one instead and update the old status line.
