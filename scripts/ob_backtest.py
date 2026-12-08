"""Order-block backtest on real NSE 5-minute candles.

Compares the OLD board logic (limit entry at the zone edge, stop 0.1 ATR beyond the zone)
with the NEW engine logic (grade_setup: confirmation entry, 0.5 ATR stop, 2R target, A/B/C grades),
plus a random-entry control (same day, same direction, same stop size) so we know whether the
order block itself adds anything beyond "trade with the trend".

Data: Yahoo Finance via yfinance (5-minute bars, last ~60 sessions). Research only; the live
board still runs on Kite.  Costs: 0.05% of price per round trip (brokerage+STT+slippage), in R.

    pip install yfinance pandas numpy
    python3 scripts/ob_backtest.py            # downloads, runs, prints the tables
"""
import sys, pickle, random
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import orderblock_engine as E
import numpy as np, pandas as pd

COST = 0.0005
CACHE = Path('/tmp/ob_5m.pkl')
LAST_ENTRY = 15 * 60
EXIT = 15 * 60 + 20


def download():
    if CACHE.exists():
        return pickle.load(open(CACHE, 'rb'))
    import yfinance as yf
    syms = sorted(E.SECTOR_OF)
    out = {}
    for i in range(0, len(syms), 40):
        chunk = syms[i:i + 40]
        df = yf.download([s + '.NS' for s in chunk], period='60d', interval='5m', group_by='ticker', progress=False, auto_adjust=False)
        for s in chunk:
            try:
                d = df[s + '.NS'].dropna()
                if len(d) > 500:
                    out[s] = d[['Open', 'High', 'Low', 'Close', 'Volume']]
            except Exception:
                pass
    pickle.dump(out, open(CACHE, 'wb'))
    return out


def mins(t):
    return t.hour * 60 + t.minute


def walk(day, start, d, entry, stop, fill_counts):
    """Gross R of a trade filled at bar `start` (fill_counts: the fill bar may hit target)."""
    risk = (entry - stop) * d
    tgt = entry + d * 2 * risk
    for k in range(start, len(day)):
        lo, hi, cl = day[k][3], day[k][2], day[k][4]
        hs = lo <= stop if d > 0 else hi >= stop
        ht = hi >= tgt if d > 0 else lo <= tgt
        if hs:
            return -1.0
        if ht and (k > start or fill_counts):
            return 2.0
        if mins(day[k][0]) >= EXIT:
            return (cl - entry) * d / risk
    return (day[-1][4] - entry) * d / risk


def main():
    data = download()
    rnd = random.Random(7)
    rows = []
    for sym, df in data.items():
        df = df[df.index.dayofweek < 5]
        cand = [[t, float(o), float(h), float(l), float(c), float(v)] for t, o, h, l, c, v in
                zip(df.index, df.Open, df.High, df.Low, df.Close, df.Volume)]
        closes = [x[4] for x in cand]
        ef, es, at = E.ema(closes, 9), E.ema(closes, 15), E.atr(cand)
        dates = df.index.date
        prev = None
        for di, dd in enumerate(sorted(set(dates))):
            ix = np.where(dates == dd)[0]
            if di < 3 or len(ix) < 60 or prev is None:
                prev = cand[ix[-1]][4]; continue
            day = [cand[k] for k in ix]; off = ix[0]
            for d in (1, -1):
                for s in E.find_setups(day, d):
                    i = s['i']
                    if mins(day[i][0]) >= 14 * 60 + 45:
                        continue
                    a = at[off + i] or 1e-9
                    near, far = (s['top'], s['bottom']) if d > 0 else (s['bottom'], s['top'])
                    # OLD: limit at the zone edge, tight stop
                    stop_old = far - d * max(0.1 * a, 0.05)
                    for k in range(i + 1, len(day)):
                        if mins(day[k][0]) > LAST_ENTRY: break
                        if (day[k][3] <= near) if d > 0 else (day[k][2] >= near):
                            r = walk(day, k, d, near, stop_old, False)
                            risk = (near - stop_old) * d
                            rows.append(dict(logic='old', date=dd, grade='-', r=r, net=r - COST * near / risk)); break
                        if (day[k][4] - stop_old) * d < 0: break
                    # NEW: the engine's own trade plan
                    pchg = (day[i][4] - prev) / prev * 100
                    g = E.grade_setup(s, d, day, off, ef, es, a, pchg)
                    if g and g['status'] in ('confirmed', 'stopped', 'target hit'):
                        r = 2.0 if g['status'] == 'target hit' else -1.0 if g['status'] == 'stopped' else \
                            (next(x[4] for x in reversed(day) if mins(x[0]) <= EXIT) - g['entry']) * d / g['risk']
                        rows.append(dict(logic='new', date=dd, grade=g['grade'], r=r, net=r - COST * g['entry'] / g['risk']))
                        # control: random later bar, same direction and stop distance
                        k = rnd.randint(i + 1, max(i + 2, len(day) - 3))
                        if k < len(day) - 2 and mins(day[k][0]) <= LAST_ENTRY:
                            ent = day[k][4]; st = ent - d * g['risk']
                            r = walk(day, k + 1, d, ent, st, True)
                            rows.append(dict(logic='random', date=dd, grade=g['grade'], r=r, net=r - COST * ent / g['risk']))
            prev = cand[ix[-1]][4]
    R = pd.DataFrame(rows)
    days = sorted(R.date.unique()); cut = days[int(len(days) * 0.65)]
    R['period'] = np.where(R.date < cut, 'first 65%', 'last 35%')
    agg = dict(trades=('r', 'size'), accuracy_pct=('r', lambda x: (x > 0).mean() * 100),
               target_hit_pct=('r', lambda x: (x >= 2).mean() * 100), gross_R=('r', 'mean'), net_R=('net', 'mean'))
    pd.set_option('display.width', 200)
    print(f"{len(data)} stocks, {len(days)} sessions ({days[0]} to {days[-1]}), cost {COST*100:.2f}%/trade\n")
    print(R.groupby(['logic', 'grade']).agg(**agg).round(3).to_string(), '\n')
    print(R.groupby(['logic', 'grade', 'period']).agg(**agg).round(3).to_string())


if __name__ == '__main__':
    main()
