# Data

What data the brain needs, where it comes from, how it is stored, and how we keep it honest.
Update this file when you add a dataset, a provider, or change the storage layout.

## 1. Do we need a database?

**Not a database server, no.** The brain's data is:

- **Append-mostly time series** with a single writer (the ingest job).
- Read by **analytical** queries (scan a universe across years), not transactional lookups.
- Required to be **reproducible**: a backtest from six months ago must be re-runnable on
  byte-identical inputs.

Immutable columnar files are a better fit for all three than Postgres:

| Need | Choice |
| --- | --- |
| Storage format | **Parquet** (columnar, compressed, typed, language-neutral) |
| Query engine | **DuckDB** (embedded SQL over Parquet) and **polars** (dataframes) |
| Versioning | **Snapshots**: a manifest listing every file with its SHA-256 |
| Run outputs | Per-run directory of Parquet + JSON + Markdown |
| Live account state | Not ours: the **executor** owns it and sends snapshots |

**When we would add a server database:** multiple concurrent writers, a dashboard that needs
low-latency queries, or transactional order state. The last one belongs to the executor, which
will likely use Postgres or SQLite. Revisit via a new ADR. See [ADR-0002](adr/0002-file-based-storage.md).

## 2. Storage layout

Data lives **outside the repo**, in `$TOLDYOU_DATA_DIR` (default `~/.toldyou/data`).
Market data is never committed; it is large and usually licensed.

```
$TOLDYOU_DATA_DIR/
├── raw/yfinance/<SYMBOL>_bars.parquet            # per-symbol unadjusted raw cache
├── raw/yfinance/<SYMBOL>_actions.parquet         # per-symbol split & dividend cache
├── raw/sec_edgar/company_tickers.json            # SEC CIK directory cache
├── raw/sec_edgar/<SYMBOL>_fundamentals.parquet   # first-filed 10-Q/10-K diluted EPS cache
├── snapshots/
│   ├── aliases.json                              # human-readable aliases -> snapshot_id
│   ├── latest                                    # pointer to default snapshot_id
│   └── <snapshot_id>/
│       ├── manifest.json                         # SHA-256 hashes, counts, quality grade
│       ├── bars.parquet                          # immutable unadjusted OHLCV
│       ├── corporate_actions.parquet             # splits & cash dividends
│       ├── fundamentals.parquet                  # point-in-time EPS keyed by available_at
│       └── rates.parquet                         # cash yield series (T-bill)
└── runs/<run_id>/                                # backtest, validation, and live artefacts
```

### Reusing & inspecting stored snapshots

Use human-readable aliases so experiments and stress tests can be re-run months later without
re-downloading vendor data or memorising SHA-256 IDs:

```bash
# List all locally stored snapshots, date ranges, and aliases:
uv run toldyou data list

# Bind a memorable alias to a snapshot:
uv run toldyou data alias us-leaders-2020-2026 snap-e9eb57a0abc48a07

# Re-run any historical regime window offline against that exact frozen snapshot:
uv run toldyou compare profiles/core70.toml profiles/core70-wise.toml \
  --snapshot us-leaders-2020-2026 --start 2022-01-03 --end 2022-12-30
```

Rules:

- `raw/` is append-only and never edited. If a vendor corrects data, a new ingest lands beside it.
- `curated/` is rebuilt deterministically from `raw/`.
- A **snapshot** freezes a set of curated files: `manifest.json` lists paths, row counts,
  SHA-256 hashes, source providers, and the data quality grade. `snapshot_id` is the hash of
  the manifest. Backtests and live runs always reference a snapshot, never "whatever is on disk".

## 3. Datasets

| Dataset | Needed for | Phase | Notes |
| --- | --- | --- | --- |
| Daily OHLCV, unadjusted | Everything | 1 | Must include **delisted** symbols |
| Splits and dividends | Adjustment, simulated cash | 1 | Ex-date and pay-date |
| Security master | Universe, delisting handling | 1 | Listing/delisting dates, exchange, type (exclude ETFs/ADRs/OTC as configured) |
| Sector/industry | Concentration caps | 1 | Ideally point-in-time; SIC codes from SEC EDGAR are a free fallback |
| Cash yield | 30% cash sleeve return | 1 | FRED `DTB3` (3-month T-bill), free |
| Benchmarks | Regime filter, alpha/beta | 1 | SPY + sector ETFs (same bar source) |
| Earnings dates, fundamentals | Thesis stops, quality signals | 5 | SEC EDGAR XBRL is free; keyed by **filing date** |

### Point-in-time universe

We define the universe **by rules computed from the data itself** on each decision date,
for example: common stock, price ≥ \$5, 60-session median dollar volume ≥ \$20M, top 1,000 by
dollar volume. This avoids needing licensed historical index membership, and it is only
survivorship-free if the bar data includes delisted names, which is why that requirement
is non-negotiable for validation.

## 4. Where to fetch data

Every provider sits behind one interface (`BarProvider` and friends), so switching vendors is
a config change, not a refactor. Each adapter declares a **quality grade**, and backtest
reports inherit the lowest grade among their inputs.

| Grade | Meaning | Allowed use |
| --- | --- | --- |
| `prototype` | Unofficial, survivorship-biased, or unstable | Developing code, smoke tests |
| `research` | Official API, delisted coverage, documented adjustments | Strategy research |
| `validated` | `research` + cross-checked against a second source | Validation reports, live |

### Candidate providers

> [!NOTE]
> Coverage, pricing, and licence terms change. Verify them before subscribing, and record
> what you verified in the provider's ADR or adapter docstring.

| Provider | Delisted coverage | Typical grade | Notes |
| --- | --- | --- | --- |
| **Norgate Data** | Yes, deep US history, historical index constituents | research/validated | Gold standard for survivorship-free US equities; check OS/client support for your setup |
| **Nasdaq Data Link – Sharadar** (SEP, SF1) | Yes | research/validated | Prices + point-in-time fundamentals via a plain HTTP API |
| **Tiingo** | Many delisted tickers | research | Low-cost EOD API; good first paid provider |
| **EODHD** | Delisted tickers available | research | Low-cost; broad coverage, spot-check quality |
| **Polygon.io / Massive** | Yes | research | Good API; relevant if you later go intraday |
| **FRED** | n/a | validated | Rates (`DTB3`); free official API |
| **SEC EDGAR** | n/a | validated | Filings, XBRL fundamentals, SIC codes; free, needs a User-Agent |
| **yfinance (Yahoo)** | No | prototype | Unofficial, breaks often, terms restrict use; never for reports |
| **IBKR historical** | No | — | Pacing-limited; used by the **executor** for quotes, not by the brain for history |

### Recommendation

1. **Phase 1:** build the provider interface, a local CSV/Parquet adapter, a FRED adapter, and
   one low-cost `research`-grade EOD adapter (Tiingo or EODHD). A `yfinance` adapter is fine
   for offline development but is hard-labelled `prototype`.
2. **Before the Phase 5 validation report:** move to a survivorship-free source (Norgate or
   Sharadar) and cross-check a sample against a second source to earn the `validated` grade.
3. **Live:** the brain uses **the same vendor and the same end-of-day bars** it was
   backtested on. The live brain must see exactly the kind of data the backtest saw. IBKR data
   is for the executor's limit pricing and fills, not for the brain's signals.

## 5. Adjustments

- Store **unadjusted** prices plus corporate actions. Compute adjusted series on read.
- **Signals** use total-return-adjusted prices (splits + dividends) so indicators are continuous.
- **Orders, stops, and position sizes** use **actual traded prices**. When a split happens,
  share counts and stop levels of open positions are adjusted by the split ratio.

## 6. Quality gate

Ingest fails closed. A snapshot is not created if any check fails:

- Missing sessions vs. the NYSE calendar for active symbols
- Duplicate `(symbol, session)` rows
- `high < max(open, close)`, `low > min(open, close)`, non-positive prices, negative volume
- Unexplained one-day moves beyond a threshold (e.g. > 50%) without a matching corporate action
- Benchmark and cash-yield series present for every session in range
- Row counts within tolerance of the previous snapshot

Failures are written to a quality report in the snapshot directory so they can be reviewed.

## 7. Point-in-time rule

Every record has an `available_at` timestamp:

| Data | `available_at` |
| --- | --- |
| End-of-day bar | Session close + vendor delay (configurable, default 18:00 ET) |
| Corporate action | Announcement date where known, otherwise ex-date (flagged) |
| Fundamentals | SEC **filing** acceptance time |
| Rates | FRED publication date |

`MarketView` enforces it. A strategy cannot read a value before it was knowable.
