# Round 14 — eVRP champion validation (2027-01-02)

Champion: enter short only if VIX close > 200-day SMA **and** eVRP > 0
(VIX − 10-day realized SPY vol, prior close). Short next open, TP/SL
intrabar, 5bp/side, borrow modelled 3.5%/yr unless stressed.

- VXX TP50/SL25, 5% size, 2018–2026: **+17.01%, Sharpe 0.659, DD −3.62%, 17 trades**
- VIXY TP60/SL25, 5% size, 2011–2026: **+40.81%, Sharpe 0.942, DD −4.62%, 17 trades**
- VIXY TP60/SL25, 10% size: **+96.00%, Sharpe 0.947, DD −9.01%**

## Split halves (5% size)

| Run | Return | Sharpe | Max DD | Trades |
|---|---|---|---|---|
| VIXY 2011–2018 | +18.21% | 0.923 | −4.62% | 10 |
| VIXY 2019–2026 | +15.67% | 0.790 | −5.42% | 9 |
| VXX 2018–2021 | +7.42% | 0.651 | −3.62% | 7 |
| VXX 2022–2026 | +8.94% | 0.663 | −3.16% | 11 |

Both instruments positive in both halves with similar Sharpe — no
single-regime dependence. (Halves compound to slightly less than the
full window because each restarts at $100k flat.)

## Borrow stress

| Run | Return | Sharpe | Max DD |
|---|---|---|---|
| VIXY 10% size, borrow 10%/yr | +85.01% | 0.866 | −9.15% |
| VIXY 10% size, borrow 20%/yr | +69.19% | 0.741 | −9.35% |
| VXX 5% size, borrow 10%/yr | +14.87% | 0.583 | −3.65% |

Even 20%/yr borrow (vs ~3.4% actual Jan 2027) leaves the VIXY 10%
champion strongly positive. Borrow is not the fragility.

## Walk-forward (TP tuned 2011–2018 only, VIXY eVRP, SL25, 5%)

In-sample grid: TP40 +4.08%/Sharpe 0.202/DD −6.95%/25 trades ·
TP50 +8.07%/0.388/−6.55%/18 · **TP60 +18.21%/0.923/−4.62%/10** ·
TP70 +14.19%/0.801/−4.62%/8.

Best in-sample TP60 → out-of-sample 2019–2026: **+15.67%, Sharpe
0.790, DD −5.42%, 9 trades**. Walk-forward efficiency (OOS/IS Sharpe)
≈ 86%. The TP60 choice would have been made without seeing post-2018
data, and it held up.

## Monte Carlo (1,000×, trade-level, seed 42)

Reshuffling trade order cannot change compounded return, only the
drawdown path; bootstrap (resample with replacement) gives the return
distribution. Trade-level only — ignores intra-trade daily marks, so
true DD can be worse.

| | VIXY 5% (17 trades) | VXX 5% (17 trades) |
|---|---|---|
| Reshuffle return | +39.54% | +16.67% |
| Reshuffle median / 5th-pct / worst DD | −2.49% / −3.76% / −4.97% | −3.71% / −5.42% / −7.72% |
| Bootstrap median return | +39.55% | +16.70% |
| Bootstrap 5th–95th pct return | +22.96% to +58.44% | +3.59% to +31.09% |
| Bootstrap P(negative) | 0.0% | 2.0% |
| Bootstrap median / 5th-pct / worst DD | −2.49% / −3.76% / −6.30% | −3.71% / −6.82% / −13.25% |

## Gap shock math

SL25 plans a max loss of 25% of position = **1.25% of equity at 5%
size, 2.5% at 10% size** — but only if price trades through the stop.
An overnight gap jumps it (simulator exits at the open in that case):

| Overnight spike in VXX/VIXY | Hit at 5% size | Hit at 10% size |
|---|---|---|
| +25% (stop level, no gap) | −1.25% | −2.50% |
| +50% gap | −2.50% | −5.00% |
| +100% gap (Feb 2018-scale) | −5.00% | −10.00% |
| +200% gap | −10.00% | −20.00% |

Feb 5, 2018: VIX +115.6% in a day, short-term futures index ~+96%.
A repeat while positioned costs ~5% of equity at 5% size, ~10% at
10% — painful, not ruinous, and roughly 4× the planned SL25 loss.
This gap tail, not borrow or regime choice, is the main risk; it is
why size stays capped.

## Verdict

Robust on every test run: both halves positive on both instruments,
walk-forward TP selection holds out-of-sample (86% efficiency),
borrow stress to 20%/yr survives, Monte Carlo 5th-percentile returns
stay positive. Remaining caveats: only 17 trades per instrument
(Sharpe standard error ~0.3), trade-level Monte Carlo understates
daily-mark drawdown, and a Feb-2018-scale gap costs ~4× the planned
stop loss. Size discipline is the control.
