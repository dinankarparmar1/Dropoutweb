# Order Block — backtest report (Dec 2026)

**Data:** 216 NSE F&O stocks, real 5-minute candles, 57 sessions (15 Sep – 8 Dec 2026), Yahoo Finance.
**Cost:** 0.05% of price per trade (brokerage + STT + slippage), counted in R.
**Re-run:** `python3 scripts/ob_backtest.py`

Accuracy = % trades that closed in profit. R = risk per trade (entry → SL). Net = after costs.
Data split: first 65% of days to find rules, last 35% only to check them (never used for tuning).

## Result

| Logic | Trades | Accuracy | Net per trade | vs random entry |
|---|---|---|---|---|
| OLD board (limit at zone edge, tight stop) | 53,765 | 34.7% | −0.28R | worse than random |
| NEW grade A (sweep + EMA 9/15 + day direction, confirmed entry) | 1,288 | **45.1%** | −0.01R | **+0.13R better** |
| NEW grade B (EMA 9/15 + day direction, confirmed entry) | 18,963 | 42.0% | −0.06R | +0.07R better |
| NEW grade C (EMA or day against) | 16,784 | 40.8% | −0.11R | +0.05R better |

Grade A beat random entries in **both** periods (+0.13R and +0.12R), so the edge is not a fluke of one month.

## What actually moved accuracy (tested one by one)

1. **Confirmation entry** (biggest win): wait for price to come back into the zone and a candle to
   close back out in the trade direction. Limit orders at the zone edge got run over.
2. **Wider stop: zone + 0.5 ATR.** 5-minute zones are tiny (~0.17% of price); with a tight stop the
   trading costs alone ate ~0.3R per trade.
3. **Liquidity sweep** by the OB candle (it took out the prior 10-bar low/high) → grade A.
4. **EMA 9 vs EMA 15** aligned with the trade, and the stock moving the same way on the day.
5. VWAP side, FVG and volume spikes helped a little but not consistently on their own.

## Honest limits

- 57 sessions is short; Sep–Nov was a trending market, late Nov–Dec was not. Every rule did worse in
  the last 35% of days, random entries included.
- Even grade A is roughly break-even after costs over this period. Grades rank setups by quality;
  they do not promise profit.
- Intraday targets: 2R is reached in ~20% of grade-A trades; the rest end at SL or at the 15:20 exit.

Analytics tool, not investment advice.

---

# Part 2 — candle patterns, volume and EMA (Dec 2026)

Same data and costs. Patterns checked on the candles that touch the order-block zone (and, separately,
at 1-hour swing support/resistance), entry at the pattern close, SL zone + 0.5 ATR, target 2R.

| At the order block (15m) | Trades | Accuracy | Net | vs random entry |
|---|---|---|---|---|
| Plain confirmation candle | 7,436 | 46.5% | −0.02R | +0.03R |
| Inverted hammer | 2,248 | 46.4% | −0.02R | **+0.10 to +0.14R** |
| Hammer | 3,115 | 43.1% | −0.07R | +0.08R |
| Mother-baby (inside bar break) | 1,332 | 48.4% | +0.01R | none |
| Engulfing / morning-evening star | ~3,000 / 1,585 | 44–45% | −0.05R | none |

- Volume on its own: no effect. EMA 9/15 + day direction: helps, but random entries gain the same (trend).
- 5-minute patterns lose after costs. At 1-hour support/resistance patterns were no better than random.

**Best combination → board grade A+:** 15-minute order block, price back in the zone, inverted hammer
closing on the right side of VWAP with volume ≥ 1.2× the previous 20 fifteen-minute bars.
345 trades, 50.4% accuracy, +0.074R after costs, positive in both periods, 77% of weeks,
+0.25R better than random (t = 4.8). Absolute profit not yet statistically proven (p ≈ 0.10).
Engine replay of the same rule (`aplus_setup`): 538 trades, 50.6%, +0.043R, positive in both periods.

---

# Part 3 — A+ v2: stricter order block + live scorecard (10 Dec 2026)

**Why:** on 10 Dec the board drew a zone on 143 of 218 stocks (114 of them grade B/C, which Part 1 already
showed lose money). The order block itself was too loose: every small 5-minute swing break made a new one.

**Data:** 216 F&O stocks, Yahoo 5-minute candles, 11 Sep – 10 Dec 2026 (60 sessions), 0.05% cost per trade.
Same split: rules picked on the first 65% of days, last 35% only checked. One trade at a time per stock and side.

| A+ variant (15m) | Trades | Win % (net) | Net / trade | First 65% | Last 35% |
|---|---|---|---|---|---|
| v1 (old A+, entries till 15:00) | 568 | 53.2% | +0.063R | +0.067R | +0.055R |
| + only the day's **first** break | 379 | 55.9% | +0.090R | +0.098R | +0.076R |
| + break closes **≥1 ATR** past the zone | 410 | 53.7% | +0.076R | +0.082R | +0.062R |
| first break + ≥1 ATR (both) | 270 | 57.4% | +0.116R | +0.130R | +0.089R |
| **v2 = both + no entry after 14:15** | **122** | **56.6%** | **+0.181R** | +0.263R | +0.071R |

Tried and dropped (did not hold in the last 35%): FVG required (too few trades), fresh-zone touch count,
zone width limits, volume ≥1.5×, trade only with the day's direction.

**Entry cutoff 14:15:** in v1, 82 of 267 trades were entered on the 15:00 bar and closed 15 minutes later —
not tradeable in practice. The cutoff was set for that reason (time to act), not tuned for profit.

**Honest limits**
- 122 trades in 60 sessions (~2.5 per day across all F&O stocks). t ≈ 2.4 — promising, not proven.
- The edge shrank in the last 35% (+0.26R → +0.07R). Expect live numbers closer to the lower one.
- 80% of trades end at the 15:15 time exit; the 2R level is reached only ~5% of the time.
  The result comes from small, mostly positive afternoon moves, not big wins.

**Board change:** only A+ v2 zones are drawn (both sides). No grade B/C zones, no "earlier setups" boxes.
**Scorecard (admin only):** every A+ trade the live engine finds is written to Firebase `/scorecard/live/<date>`
and shown on `ob-scorecard.html` with its outcome; the BACKTEST tab reads `/scorecard/backtest`, uploaded by
`python3 scripts/ob_scorecard_backtest.py` on the server. Database rules let only the admin read `/scorecard`;
the page and its sidebar link are hidden from everyone else and the page is `noindex`.
