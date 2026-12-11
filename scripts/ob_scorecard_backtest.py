"""Replay the engine's own A+ rule (orderblock_engine.aplus_trades) over the last ~60 sessions of
Yahoo 5-minute candles and upload every trade (the scorecard page's
BACKTEST tab) to Firebase /scorecard/backtest, which only the admin can read. Nothing is written
into the public website folder.

Run it on the server (it has the writer login in .env.kite):
    pip3 install --break-system-packages yfinance pandas numpy
    python3 scripts/ob_scorecard_backtest.py
"""
import sys, pickle, json
from pathlib import Path
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import orderblock_engine as E
import ob_backtest as B
data = B.download()
rows = []
for sym, df in sorted(data.items()):
    c = [[int(t.timestamp()), float(a), float(b), float(l), float(x), float(v)] for t, a, b, l, x, v in
         zip(df.index, df.Open, df.High, df.Low, df.Close, df.Volume)]
    for d in (1, -1):
        for t in E.aplus_trades(c, d, all_days=True):
            rows.append(dict(sym=sym, sector=E.SECTOR_OF.get(sym, 'Others'), side='LONG' if d > 0 else 'SHORT', day=t['day'],
                             t_entry=t['t_entry'], t_exit=t['t_exit'], zone_lo=round(t['bottom'], 2), zone_hi=round(t['top'], 2),
                             entry=round(t['entry'], 2), stop=round(t['stop'], 2), target=round(t['target'], 2),
                             exit=round(t['exit'] if t['exit'] is not None else t['last'], 2), status=t['status'],
                             vol_x=t['vol_x'], r=t['r'], r_net=t['r_net'], pct_net=t['pct_net']))
rows.sort(key=lambda r: (r['t_entry'], r['sym']))
days = sorted({r['day'] for r in rows})
import statistics as st
n = len(rows); w = sum(r['r_net'] > 0 for r in rows)
print(n, 'trades', len(days), 'days', 'win%', round(w / n * 100, 1), 'avgR', round(st.mean(r['r_net'] for r in rows), 3),
      'sumR', round(sum(r['r_net'] for r in rows), 1))
from collections import Counter; print(Counter(r['status'] for r in rows))
cut = days[int(len(days) * 0.65)]
for nm, sub in (('first', [r for r in rows if r['day'] < cut]), ('last', [r for r in rows if r['day'] >= cut])):
    print(nm, len(sub), round(sum(r['r_net'] > 0 for r in sub) / len(sub) * 100, 1), round(st.mean(r['r_net'] for r in sub), 3))
meta = dict(rule='A+ v2: 15m order block (first break of the day, >=1 ATR displacement) + inverted hammer + VWAP side + volume >=1.2x; '
                 'invalid level zone +/-0.5 ATR, 2R level, time exit 15:15',
            source='Yahoo Finance 5-minute candles', stocks=len(data), sessions=len(days), first_day=days[0], last_day=days[-1],
            cost_pct=E.APLUS_COST * 100, generated=E.datetime.now(E.IST).isoformat(timespec='seconds'))
import os, run_kite as rk
for k, v in rk.env_values().items():
    if v:
        os.environ.setdefault(k, v)
fb = E.FirebasePush.from_env()
if not fb:
    sys.exit("Firebase writer settings missing in .env.kite - run this on the server")
fb.put("scorecard/backtest", dict(meta=meta, trades=rows))
print("uploaded", len(rows), "trades to /scorecard/backtest (admin-only)")
