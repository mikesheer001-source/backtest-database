# Backtest Database

A static GitHub Pages site holding every backtest run in one place: the
rules, the exact strategy code, verified performance metrics (total return,
CAGR, max drawdown, Sharpe, Sortino, **profit factor**, win rate, fees,
final equity), fills, and an equity curve per run.

- **Live site:** https://mikesheer001-source.github.io/backtest-database/
- **Repo:** https://github.com/mikesheer001-source/backtest-database
- Historical simulation only — backtests do not establish future
  profitability.

## How the site works

No build step, no backend, no database server. `index.html` is a single
static page that fetches the JSON data files in the browser and renders:

- search, filter by symbol/status, and sort by return / Sharpe / drawdown;
- one card per run with strategy, symbol, window, parameters (entry,
  take-profit, stop, max hold), metrics, fills, run ID, and notes;
- an equity curve per run (see "Equity curves" below for sourcing);
- the strategy rules and logic code for each run family;
- an add-a-run form that builds a JSON record to paste into the database
  (Pages is static, so the site itself cannot write back — records are
  committed to the repo).

Plain-English definitions of every metric live in the `metrics_glossary`
object at the top level of `data/backtests.json`, and the RSI(2) pilot's
rules are written up in `docs/STRATEGY_RULES.md`.

## Files

| Path | What it is |
|---|---|
| `index.html` | The whole site (markup, styles, rendering, charts). |
| `data/backtests.json` | The database: one record per run — strategy, symbol, window, parameters, verified metrics (incl. `profit_factor`), fills, run ID, code path, notes — plus `metrics_glossary`. |
| `data/equity.json` | Equity-curve series per run, keyed by run `id`, each labelled with its source (see below). |
| `strategies/` | The exact algorithm code for each run family, e.g. `vxx_rsi_parameter_pilot.py` (parameterised: symbol, rsi_period, entry_rsi, exit_rsi, take_profit_pct, stop_loss_pct, max_hold_days). The code that produced a run is saved here, not just described. |
| `tools/` | Scripts that regenerate derived data (equity curves) from the strategy rules and price data. |
| `docs/STRATEGY_RULES.md` | Plain-English rules, sweep results, and caveats for the RSI(2) pilot. |
| `.github/workflows/pages.yml` | GitHub Actions Pages workflow. Present but **not** the live deploy route (see Deploy). |

## Rules of the database

- Metrics stay `null` until a completed result is verified in the source
  engine (statistics **and** orders/fills). `null` means "not yet read from
  the engine", never zero, and values are never estimated or back-filled
  from other runs. This includes `profit_factor`.
- Statuses: `planned`, `running`, `failed`, `completed_no_fills`,
  `verified_pilot`, `verified_full_window`.
- Never rank pilots against full-window runs, or runs from different
  engines/windows/cost models, without saying so.
- Sweep one parameter at a time; prefer a good neighbourhood over an
  isolated peak; keep a holdout.

## Adding a run

1. Run the backtest in the source engine (QuantConnect) and verify it:
   Overview statistics plus Orders/fills, actual symbol and dates covered.
2. Save the exact logic code under `strategies/` if it is new or changed.
   Parameter-only variants reuse the same file and record the parameter
   values in the record.
3. Build the record — either with the add-a-run form on the site or by
   copying an existing record — and paste it into the `backtests` array in
   `data/backtests.json`. Fill every metric from the engine's statistics,
   including **`profit_factor`** (gross winning profit ÷ gross losing loss;
   read it from the run's statistics — if the engine did not report it,
   leave it `null`, do not compute a guess). Note win rate, average
   win/loss, open position at end, and any sizing/data caveats in `notes`.
4. Add/regenerate the run's equity series in `data/equity.json` (below).
5. Validate both JSON files parse, then commit and push to `main`. The
   site redeploys automatically (see Deploy).

## Equity curves: generation and labelling

`data/equity.json` holds one series per run, keyed by the run's `id` from
`data/backtests.json`. Each series carries a **source label**, and the site
shows that label on the chart:

- **`quantconnect`** — the genuine equity series from the QuantConnect run
  itself. Authoritative, matches the recorded metrics.
- **`replica`** — re-simulated locally by the script in `tools/` from daily
  price data and the documented strategy rules. Useful for the shape of
  the curve when the engine series is not exported, but it can differ from
  QuantConnect because of fill timing (signal close vs actual fill), fee
  model, and price-data adjustments. Never quote returns off a replica
  curve; the verified metrics in `data/backtests.json` are the numbers of
  record.

After adding a run or changing strategy code/parameters, regenerate
`data/equity.json` with the `tools/` script and commit it together with
`data/backtests.json` so curves and metrics never drift apart. If a run has
no series yet, it simply shows no curve — do not fabricate one.

## Deploy

GitHub Pages serves the site **from the `main` branch, root folder**
(Settings → Pages → "Deploy from a branch", `main` / `(root)`). Pushing to
`main` is the deploy: Pages rebuilds and the live URL updates within a few
minutes.

An Actions workflow (`.github/workflows/pages.yml`) also exists in the
repo, but it is **not** what is live — its deploy failed (missing
`github-pages` artifact) and the branch route replaced it. Don't switch the
Pages source back to GitHub Actions without fixing and verifying that
workflow first.
