"""Candle patterns at 15-minute order blocks, on the site's own Kite candles (run on the server).

For every 15m break-of-structure order block (engine find_setups on 15m bars) we walk forward while the
zone is alive. On a 15m bar that touches the zone (or whose previous 2 bars did) we look for a reversal
pattern in the trade direction:
  hammer      bull hammer / bear shooting star   (long wick against the trade)
  invhammer   bull inverted hammer / bear mirror (long wick with the trade) - the board's A+ pattern
  engulfing   bullish / bearish engulfing
  star        morning star (buy) / evening star (sell)
  motherbaby  inside bar (baby) inside the mother, then a close beyond the mother
  confirm     baseline: any candle closing back out of the zone with a body in trade direction
Entry = close of the pattern candle, loss at zone far edge -/+ 0.5 ATR(15m) = -1R, win at 2R, else closed
at 15:20 (checked on 5m bars). Last entry 15:00. Cost 0.05% of price per trade, in R.
Filters: VWAP side, volume >= 1.2x the last-20-bar average, EMA 9 vs 15 (15m).
Control: random later 15m bar of the same zone, same side, same risk.

    python3 scripts/ob_pattern_backtest.py --days 50
"""
import argparse, random, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import orderblock_engine as E
import ob_kite_backtest as K

PATS = ['hammer', 'invhammer', 'engulfing', 'star', 'motherbaby', 'confirm']
NAMES = {'hammer': 'Hammer / Shooting star', 'invhammer': 'Inverted hammer (A+)', 'engulfing': 'Engulfing',
         'star': 'Morning / Evening star', 'motherbaby': 'Mother-baby (inside bar)', 'confirm': 'Simple confirm candle',
         'random': 'Random entry (control)'}


def patterns(B, k, d, near):
    o, h, l, c = B[k][1:5]
    rng = max(h - l, 1e-9); body = abs(c - o)
    up, lo = h - max(o, c), min(o, c) - l
    out = []
    if body > 0.05 * rng:
        if (d > 0 and lo >= 2 * body and up <= 0.6 * body + 0.1 * rng) or (d < 0 and up >= 2 * body and lo <= 0.6 * body + 0.1 * rng):
            out.append('hammer')
        if E.inverted_hammer(o, h, l, c, d):
            out.append('invhammer')
    if k >= 1:
        po, pc = B[k - 1][1], B[k - 1][4]
        if d > 0 and pc < po and c > o and o <= pc and c >= po and body > abs(pc - po):
            out.append('engulfing')
        if d < 0 and pc > po and c < o and o >= pc and c <= po and body > abs(pc - po):
            out.append('engulfing')
    if k >= 2:
        o1, c1 = B[k - 2][1], B[k - 2][4]; o2, c2 = B[k - 1][1], B[k - 1][4]
        b1, b2 = abs(c1 - o1), abs(c2 - o2); mid = (o1 + c1) / 2
        if b1 > 0 and b2 <= 0.5 * b1 and body >= 0.5 * b1:
            if (d > 0 and c1 < o1 and c > o and c > mid) or (d < 0 and c1 > o1 and c < o and c < mid):
                out.append('star')
        mh, ml = B[k - 2][2], B[k - 2][3]
        if B[k - 1][2] <= mh and B[k - 1][3] >= ml:
            if (d > 0 and c > mh and c > o) or (d < 0 and c < ml and c < o):
                out.append('motherbaby')
    if (c - near) * d > 0 and (c - o) * d > 0:
        out.append('confirm')
    return out


def run_day(data, dk, rnd):
    rows = []
    for sym, cand in data.items():
        idx = [n for n, c in enumerate(cand) if E._day_key(c[0]) == dk]
        if len(idx) < 60 or idx[0] < 150:
            continue
        full = cand[:idx[-1] + 1]
        day5 = full[idx[0]:]
        bars = E.to_tf(full, 15)
        day = E.split_days(bars)[-1]
        off = len(bars) - len(day)
        atrs = E.atr(bars)
        cl = [b[4] for b in bars]
        ef, es = E.ema(cl, 9), E.ema(cl, 15)
        vols = [b[5] for b in bars]
        pv = vv = 0.0; vw = []
        for b in day:
            pv += (b[2] + b[3] + b[4]) / 3 * b[5]; vv += b[5]
            vw.append(pv / vv if vv else b[4])
        for d in (1, -1):
            for s in E.find_setups(day, d):
                i = s['i']
                if K.mn(day[i][0]) >= 14 * 60 + 45:
                    continue
                near, far = (s['top'], s['bottom']) if d > 0 else (s['bottom'], s['top'])
                stop = far - d * max(0.5 * (atrs[off + i] or 0), 0.05)
                done = set(); alive = []
                for k in range(i + 1, len(day)):
                    c = day[k][4]
                    if K.mn(day[k][0]) > K.LAST or (c - far) * d < 0:
                        break
                    alive.append(k)
                    lo = max(i + 1, k - 2)
                    touched = min(x[3] for x in day[lo:k + 1]) <= near if d > 0 else max(x[2] for x in day[lo:k + 1]) >= near
                    if not touched:
                        continue
                    pats = [p for p in patterns(day, k, d, near) if p not in done]
                    if not pats or (c - stop) * d <= 0:
                        continue
                    g = off + k
                    pr = [x for x in vols[max(0, g - 20):g] if x > 0]
                    vr = vols[g] / (sum(pr) / len(pr)) if pr else 0
                    end = day[k][0] + 15 * 60
                    k5 = next((q for q in range(len(day5)) if day5[q][0] >= end), None)
                    if k5 is None:
                        continue
                    risk = (c - stop) * d
                    r, how = K.walk(day5, k5, d, c, stop)
                    feat = dict(vwap=(c - vw[k]) * d >= 0, vol=vr >= 1.2, ema=(ef[g] - es[g]) * d > 0)
                    for p in pats:
                        done.add(p)
                        rows.append(dict(pat=p, side=d, date=dk, r=r, net=r - K.COST * c / risk, **feat))
                    if 'confirm' in pats or len(done) == 1:
                        q = rnd.choice(alive)          # control: random bar of this zone's life, same risk
                        e2 = day[q][4]; end2 = day[q][0] + 15 * 60
                        q5 = next((x for x in range(len(day5)) if day5[x][0] >= end2), None)
                        if q5 is not None:
                            r2, _ = K.walk(day5, q5, d, e2, e2 - d * risk)
                            rows.append(dict(pat='random', side=d, date=dk, r=r2, net=r2 - K.COST * e2 / risk, vwap=True, vol=True, ema=True))
    return rows


def stat(rows):
    n = len(rows)
    if n == 0:
        return '   0'
    w = sum(x['r'] > 0 for x in rows) / n * 100
    t = sum(x['r'] >= 2 for x in rows) / n * 100
    m = sum(x['net'] for x in rows) / n
    sd = (sum((x['net'] - m) ** 2 for x in rows) / max(n - 1, 1)) ** 0.5
    tval = m / (sd / n ** 0.5) if sd else 0
    return f'{n:>5}  win {w:5.1f}%  2R {t:5.1f}%  net {m:+.3f}R  t={tval:+.1f}  total {m * n:+.1f}R'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--days', type=int, default=50)
    a = ap.parse_args()
    data = K.fetch(int(a.days * 1.5) + 12)
    days = sorted({E._day_key(c[0]) for v in data.values() for c in v})
    test = days[-a.days:] if len(days) > a.days + 3 else days[3:]
    rows = []
    for n, dk in enumerate(test):
        rows += run_day(data, dk, random.Random(n))
    half = test[len(test) // 2]
    print(f'Kite data, {len(data)} F&O stocks, 15m order blocks, {len(test)} sessions {test[0]} .. {test[-1]}')
    print('(net = R per trade after 0.05% cost; t above ~2 = unlikely to be luck)\n')
    for p in PATS + ['random']:
        R = [x for x in rows if x['pat'] == p]
        print(f'== {NAMES[p]}')
        print(f'   all               {stat(R)}')
        if p != 'random':
            print(f'   + VWAP side       {stat([x for x in R if x["vwap"]])}')
            print(f'   + volume 1.2x     {stat([x for x in R if x["vol"]])}')
            print(f'   + VWAP + volume   {stat([x for x in R if x["vwap"] and x["vol"]])}')
            print(f'   + EMA 9/15        {stat([x for x in R if x["ema"]])}')
            print(f'   + all three       {stat([x for x in R if x["vwap"] and x["vol"] and x["ema"]])}')
            print(f'   BUY / SELL        {stat([x for x in R if x["side"] > 0])}  |  {stat([x for x in R if x["side"] < 0])}')
        print(f'   1st half / 2nd    {stat([x for x in R if x["date"] < half])}  |  {stat([x for x in R if x["date"] >= half])}\n')


if __name__ == '__main__':
    main()
