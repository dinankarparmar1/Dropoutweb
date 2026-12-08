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
