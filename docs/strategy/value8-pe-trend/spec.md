# value8-pe-trend: strategy specification

- Profile: [`profiles/value8-pe-trend.toml`](../../../profiles/value8-pe-trend.toml)
- Profile version: `0.1.0`
- Status: research
- Changelog: [changelog.md](changelog.md)

Trend-confirmed variant of [value8-pe](../value8-pe/spec.md) that selects the **lowest positive
trailing P/E stock trading above its 100-session SMA (`trend_ma_period = 100`)** in each of the
same 8 GICS sectors (32 blue-chip candidates).

## Why Add `trend_ma_period = 100`?

Pure mechanical low-P/E selection (`value8-pe`) is vulnerable to **value traps**: companies whose
trailing P/E appears optically cheap (`6x–10x`) because forward earnings are structurally declining
while the stock is in a persistent downtrend. Requiring `close > SMA(100)` for entry (and exiting
if `close` breaks more than `5%` below `SMA(100)`) filters out falling knives and instead selects
the cheapest confirmed uptrending peer inside each sector.
