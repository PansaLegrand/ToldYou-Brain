# Strategy profiles

Strategies change often. This is the process that keeps every change traceable, so that
months from now we can still answer: *what rules were running, why, and what evidence
supported them?*

## The four artefacts

| Artefact | Location | Role |
| --- | --- | --- |
| **Profile** | `profiles/<name>.toml` | Executable source of truth. Validated by a strict schema; unknown keys fail. |
| **Spec** | `docs/strategy/<name>/spec.md` | Human explanation of every rule: what it does and why it exists. |
| **Changelog** | `docs/strategy/<name>/changelog.md` | Every version: what changed, why, evidence, fingerprint. |
| **Experiments** | `docs/experiments/` | Research that informed a change, including ideas that were rejected. |

## Versioning

Profiles use semantic versioning, interpreted for strategies:

| Bump | When | Examples |
| --- | --- | --- |
| **MAJOR** | The mandate or risk envelope changes | Cash floor, drawdown target, universe definition, long-only → long/short |
| **MINOR** | A rule is added, removed, or changes behaviour | New exit rule, different trailing method, regime filter added |
| **PATCH** | A parameter is retuned within the same rule | ATR multiple 2.25 → 2.0, time stop 60 → 50 sessions |

The `status` field tracks the lifecycle: `research` → `paper` → `live`. Promotion requires the
validation protocol in [backtesting.md §7](../backtesting.md#7-validation-protocol).

## Changing a strategy: checklist

1. **Write the hypothesis** in a new experiment note (`docs/experiments/YYYY-MM-DD-<slug>.md`).
2. **Run baseline vs. candidate** on the *same* snapshot and backtest config.
3. **Edit the profile** and bump `profile.version`.
4. **Update `spec.md`**: the rule text, its rationale, and the `Profile version` line.
5. **Add a changelog entry** at the top with the new version, date, summary, rationale, evidence
   link, and the new fingerprint from `uv run toldyou profile fingerprint profiles/<name>.toml`.
6. **Open a PR.** CI verifies the version and fingerprint match. Results that got *worse* are
   still worth documenting when a rule is changed for safety or realism.

## Experimenting without disturbing a profile

Copy the profile to a new name (e.g. `core70-tight-trail.toml`) with `status = "research"` and
its own `docs/strategy/<name>/` folder. Merge the winning idea back into the main profile with a
version bump, or delete the experiment profile and keep the experiment note.

## Changelog entry format

```markdown
## [0.2.0] - 2026-12-15

- Fingerprint: `sha256:...`
- Status: research
- Evidence: [2026-12-14 trailing stop comparison](../../experiments/2026-12-14-trailing-stop.md)

### Changed
- Stage-2 trailing stop uses 3 × ATR instead of 2 × ATR.

### Why
Out-of-sample payoff ratio improved from 1.7 to 2.0 with a 0.4 pt higher max drawdown.
```
