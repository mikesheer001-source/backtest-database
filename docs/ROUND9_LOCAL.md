# Round 9 — local free-stack runs (2026-12-29)

First runs from the local $0 stack (vectorbt + backtesting.py + custom
simulator) instead of QuantConnect, whose free tier is now metered
($0.25/backtest after starting credit).

Strategy: naked short VXX/VIXY when VIX close > 200-day SMA, enter next
open if flat, 5% of equity, take-profit/stop-loss bracket, 5bp costs each
side, borrow modelled at 3.5%/yr. Code: `strategies/vxx_naked_short_local.py`.
Data: Yahoo split-adjusted daily (VXX from 2018-01-25, VIXY from 2011-01-04),
CBOE VIX history. Equity curves for these runs are the simulator's actual
series (`source: local-engine`), not replicas.

## Findings
- 49-cell TP/SL grid on VXX (2018–2026): best TP50/SL25, +16.35%,
  Sharpe 0.601, max DD −6.48%, 20 trades. Tight stops (SL25) fill the top
  of the grid; wide stops are worse (TP50/SL300 +3.11%, Sharpe 0.097 —
  matches QuantConnect's +3.2%/0.10 for that cell).
- Same grid on VIXY (2011–2026, covers the pre-2018 regime): TP50/SL25
  again best by Sharpe (0.657, +32.31%, DD −7.06%, 34 trades). The cell
  was not cherry-picked on VXX alone.
- Period split of TP50/SL25 on VXX: 2018–2021 +6.76% (Sharpe 0.536),
  2022–2026 +8.99% (Sharpe 0.666). Both halves positive.
- Size sensitivity (TP50/SL25 VXX): 10% size +34.27% DD −12.55%;
  20% size +74.68% DD −23.59%. Return scales, drawdown scales with it.
- Caveats: single-cell numbers move a few % with fill conventions
  (TP50/SL100: local +1.55% vs QuantConnect +9.9% vs backtesting.py
  +8.57%); borrow is modelled, not observed; Yahoo data is unofficial;
  20 trades is a small sample. Historical simulation only.
