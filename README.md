# Backtest Database

A static GitHub Pages app holding every backtest run in one database file.

- **Site:** `index.html` — search, filter by symbol/status, sort by return/Sharpe/drawdown, add-a-run JSON builder. No build step.
- **Database:** `data/backtests.json` — one record per run: strategy, symbol, window, parameters (entry, take-profit, stop, hold), verified metrics, fills, run ID, code path, notes.
- **Code:** `strategies/` — the exact algorithm for each run family, e.g. `vxx_rsi_parameter_pilot.py` (parameterised: symbol, rsi_period, entry_rsi, exit_rsi, take_profit_pct, stop_loss_pct, max_hold_days).

## Rules

- Metrics stay `null` until a completed result is verified in the source engine (stats + orders/fills).
- Statuses: `planned`, `running`, `failed`, `completed_no_fills`, `verified_pilot`, `verified_full_window`.
- Never rank pilots against full-window runs, or runs from different engines/windows/cost models, without saying so.
- Sweep one parameter at a time; prefer a good neighbourhood over an isolated peak; keep a holdout.

## Adding a run

Use the form on the site to build a JSON record, paste it into the `backtests` array in `data/backtests.json`, and push. GitHub Pages redeploys automatically via `.github/workflows/pages.yml`.

Historical simulation only — backtests do not establish future profitability.
