"""'AI trader' setup, backtested on the site's own Kite candles (run on the server, stdlib only).

Setup 1 + the extra rules:
  regime   yesterday's Nifty close above BOTH its 20- and 50-day averages -> BUY only,
           below both -> SELL only, otherwise no trades that day
  in play  stock's volume so far today >= 2x its 10-day average at the same time
  nifty    today Nifty above (below) its open AND 15m EMA9 above (below) EMA15
  setup    15m break-of-structure order block, zone retest, 1h support/resistance
           (>=2 touches) inside the zone, then an Engulfing / Hammer / Inverted hammer
           at the zone; entry at that candle's close
  risk     SL = zone far edge -/+ 0.5 ATR(15m); target 2R else exit 15:20
  new      skip if SL < 0.5% of price; entries 09:30-14:45 only;
           stop for the day after -2R or 2 stop-losses
Exits checked on 5m candles (stop first if both in one candle). Money uses Zerodha intraday charges.

    python3 scripts/ai_trader_backtest.py            # last 365 days up to yesterday
"""
import json, sys, time
from datetime import datetime, timedelta
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import orderblock_engine as E
import run_kite as rk
import ob_pattern_backtest as P

IST = E.IST
NIFTY = 256265
CACHE = Path('/tmp/aitrader')
EXIT, LAST_OLD, LAST_NEW = 15 * 60 + 20, 15 * 60, 14 * 60 + 45
PATS = ('engulfing', 'hammer', 'invhammer')


def mn(ts):
    return E._minutes_from_open(ts) + 555


def fetch(k, token, interval, days, step):
    to = datetime.now(IST).replace(hour=0, minute=0, second=0, microsecond=0)   # up to yesterday
    cur = to - timedelta(days=days)
    out = {}
    while cur < to:
        nxt = min(cur + timedelta(days=step), to)
        r = k._get(f"/instruments/historical/{token}/{interval}",
                   **{"from": cur.strftime("%Y-%m-%d %H:%M:%S"), "to": nxt.strftime("%Y-%m-%d %H:%M:%S")})
        time.sleep(0.35)
        for c in r.json()["data"]["candles"]:
            t = E._ts(E._fix_tz(c[0]))
            out[t] = [t, c[1], c[2], c[3], c[4], c[5]]
        cur = nxt
    return [out[t] for t in sorted(out)]


def kite():
    env = rk.env_values()
    key = env.get('KITE_API_KEY')
    tok = rk.cached_token(key)
    if not tok:
        sys.exit('Aaj ka Kite token nahi mila - pehle Kite login karo')
    return E.Kite(key, tok)


def cached(name, getter):
    """Small server (512 MB): keep every stock in its own file, load one at a time."""
    CACHE.mkdir(exist_ok=True)
    f = CACHE / f'{name}.json'
    if f.exists() and time.time() - f.stat().st_mtime < 12 * 3600:
        return json.loads(f.read_text())
    data = getter()
    f.write_text(json.dumps(data, separators=(',', ':')))
    return data


def stocks(days):
    """Yields (symbol, candles) one stock at a time (downloads on first run)."""
    import os
    if os.environ.get('AIT_DATA'):
        d = json.loads(Path(os.environ['AIT_DATA']).read_text())
        for s, c in d['stocks'].items():
            yield s, c
        return
    k = kite()
    uni = cached('universe', lambda: {s: v['nse_token'] for s, v in k.fno_universe().items()})
    for n, s in enumerate(sorted(uni)):
        try:
            yield s, cached('s_' + s, lambda: fetch(k, uni[s], '5minute', days + 20, 95))
        except Exception as e:
            print('skip', s, e)
        if n % 25 == 0:
            print(f'  {n}/{len(uni)} stocks', flush=True)


def nifty_data(days):
    import os
    if os.environ.get('AIT_DATA'):
        d = json.loads(Path(os.environ['AIT_DATA']).read_text())
        return d['nifty5'], d['niftyD']
    k = kite()
    return (cached('nifty5', lambda: fetch(k, NIFTY, '5minute', days + 20, 95)),
            cached('niftyD', lambda: fetch(k, NIFTY, 'day', days + 120, 1500)))


def clean(c):
    return [r for r in c if 555 <= mn(r[0]) <= 925]


def walk(day, k0, d, entry, stop, tgt=2.0):
    risk = (entry - stop) * d
    for k in range(k0, len(day)):
        h, l, c = day[k][2], day[k][3], day[k][4]
        if (l <= stop) if d > 0 else (h >= stop):
            return -1.0
        if (h >= entry + d * tgt * risk) if d > 0 else (l <= entry + d * tgt * risk):
            return tgt
        if mn(day[k][0]) >= EXIT:
            return (c - entry) * d / risk
    return (day[-1][4] - entry) * d / risk


def charges(turn):
    brk = 2 * min(20, 0.0003 * turn)
    exch = 2 * 0.0000297 * turn
    return brk + 0.00025 * turn + exch + 2e-6 * turn + 0.00003 * turn + 0.18 * (brk + exch) + 0.0002 * turn


class Nifty:
    def __init__(self, n5, nd):
        self.t = [r[0] for r in n5]
        self.c = [r[4] for r in n5]
        self.open = {}
        for r in n5:
            self.open.setdefault(E._day_key(r[0]), r[1])
        b = E.to_tf(n5, 15)
        self.bt = [x[0] for x in b]
        cl = [x[4] for x in b]
        self.e9, self.e15 = E.ema(cl, 9), E.ema(cl, 15)
        self.reg = {}
        closes = [(E._day_key(r[0]), r[4]) for r in nd]
        for i in range(50, len(closes)):
            dk = closes[i][0]
            prev = [x[1] for x in closes[:i]]
            pc = prev[-1]
            up20, up50 = pc > sum(prev[-20:]) / 20, pc > sum(prev[-50:]) / 50
            self.reg[dk] = 1 if (up20 and up50) else (-1 if (not up20 and not up50) else 0)

    def intraday(self, ts_end):
        import bisect
        i = bisect.bisect_left(self.t, ts_end) - 1
        j = bisect.bisect_left(self.bt, ts_end - 900 + 1) - 1
        if i < 0 or j < 0:
            return 0
        dk = E._day_key(ts_end - 1)
        a = self.c[i] - self.open.get(dk, self.c[i])
        b = self.e9[j] - self.e15[j]
        return 1 if (a > 0 and b > 0) else (-1 if (a < 0 and b < 0) else 0)


def sr_ok(H, hend, end, d, lo_z, hi_z, price):
    import bisect
    hb = H[:bisect.bisect_right(hend, end)]
    if len(hb) < 10:
        return False
    tol = 0.003 * price
    for p in range(2, len(hb) - 2):
        if d > 0:
            lv = hb[p][3]
            if lv > min(hb[q][3] for q in range(p - 2, p + 3)) or not (lo_z - tol <= lv <= hi_z + tol):
                continue
            t = sum(1 for b in hb if abs(b[3] - lv) <= tol and b[4] > lv - tol)
        else:
            lv = hb[p][2]
            if lv < max(hb[q][2] for q in range(p - 2, p + 3)) or not (lo_z - tol <= lv <= hi_z + tol):
                continue
            t = sum(1 for b in hb if abs(b[2] - lv) <= tol and b[4] < lv + tol)
        if t >= 2:
            return True
    return False


def scan(sym, c, NF, first_day):
    c = clean(c)
    days = {}
    for n, r in enumerate(c):
        days.setdefault(E._day_key(r[0]), []).append(n)
    keys = sorted(days)
    cum = {}
    for dk in keys:
        v = [0.0] * 75
        s = 0
        for n in days[dk]:
            m = E._minutes_from_open(c[n][0]) // 5
            if 0 <= m < 75:
                s += c[n][5]
                v[m] = s
        for m in range(1, 75):
            if v[m] == 0:
                v[m] = v[m - 1]
        cum[dk] = v
    rows = []
    for di, dk in enumerate(keys):
        if di < 11 or dk < first_day or len(days[dk]) < 70:
            continue
        full = c[days[keys[di - 10]][0]: days[dk][-1] + 1]
        day5 = full[len(full) - len(days[dk]):]
        prevs = [cum[keys[di - q]] for q in range(1, 11)]
        bars = E.to_tf(full, 15)
        day = E.split_days(bars)[-1]
        off = len(bars) - len(day)
        at = E.atr(bars)
        H = E.to_tf(full, 60)
        hend = [b[0] + (900 if E._minutes_from_open(b[0]) >= 360 else 3600) for b in H]
        t5 = [b[0] for b in day5]
        for d in (1, -1):
            for s in E.find_setups(day, d):
                i = s['i']
                if mn(day[i][0]) >= 14 * 60 + 45:
                    continue
                near, far = (s['top'], s['bottom']) if d > 0 else (s['bottom'], s['top'])
                stop = far - d * max(0.5 * (at[off + i] or 0), 0.05)
                done = set()
                for k in range(i + 1, len(day)):
                    cc = day[k][4]
                    if mn(day[k][0]) > LAST_OLD or (cc - far) * d < 0:
                        break
                    lo = max(i + 1, k - 2)
                    touched = min(x[3] for x in day[lo:k + 1]) <= near if d > 0 else max(x[2] for x in day[lo:k + 1]) >= near
                    if not touched:
                        continue
                    pats = [p for p in P.patterns(day, k, d, near) if p in PATS and p not in done]
                    if not pats or (cc - stop) * d <= 0:
                        continue
                    done.update(pats)
                    end = day[k][0] + 900
                    k5 = next((q for q in range(len(t5)) if t5[q] >= end), None)
                    if k5 is None:
                        continue
                    m = min(74, max(0, (E._minutes_from_open(end) - 5) // 5))
                    base = sum(q[m] for q in prevs) / len(prevs)
                    rv = cum[dk][m] / base if base > 0 else 0
                    if rv < 2 or NF.intraday(end) != d:
                        continue
                    if not sr_ok(H, hend, end, d, s['bottom'], s['top'], cc):
                        continue
                    risk = (cc - stop) * d
                    rows.append(dict(sym=sym, date=str(dk), side=d, t=mn(end), entry=cc, sl_pct=risk / cc * 100,
                                     r=walk(day5, k5, d, cc, stop), reg=NF.reg.get(dk, 0)))
    return rows


def levels(piv, t_now, price, tol=0.0025):
    ps = sorted(p for ct, p in piv if ct <= t_now)
    out, i = [], 0
    while i < len(ps):
        j = i
        while j + 1 < len(ps) and ps[j + 1] - ps[i] <= 2 * tol * price:
            j += 1
        if j > i:
            out.append(sum(ps[i:j + 1]) / (j - i + 1))
        i = j + 1
    return out


def scan_disp(sym, c, NF, first_day):
    """Displacement OB (5m, break body >= 1.5 ATR) -> user's candle at a 1h S/R level (>=2 swings)."""
    import bisect
    c = clean(c)
    days = {}
    for n, r in enumerate(c):
        days.setdefault(E._day_key(r[0]), []).append(n)
    keys = sorted(days)
    cum = {}
    for dk in keys:
        v = [0.0] * 75
        s = 0
        for n in days[dk]:
            m = E._minutes_from_open(c[n][0]) // 5
            if 0 <= m < 75:
                s += c[n][5]
                v[m] = s
        for m in range(1, 75):
            if v[m] == 0:
                v[m] = v[m - 1]
        cum[dk] = v
    rows = []
    for di, dk in enumerate(keys):
        if di < 11 or dk < first_day or len(days[dk]) < 70:
            continue
        full = c[days[keys[di - 10]][0]: days[dk][-1] + 1]
        day = full[len(full) - len(days[dk]):]
        off = len(full) - len(day)
        prevs = [cum[keys[di - q]] for q in range(1, 11)]
        at = E.atr(full)
        H = E.to_tf(full, 60)
        hend = [b[0] + (900 if E._minutes_from_open(b[0]) >= 360 else 3600) for b in H]
        lows, highs = [], []
        for p in range(2, len(H) - 2):
            if H[p][3] <= min(H[q][3] for q in range(p - 2, p + 3)):
                lows.append((hend[p + 2], H[p][3]))
            if H[p][2] >= max(H[q][2] for q in range(p - 2, p + 3)):
                highs.append((hend[p + 2], H[p][2]))
        for d in (1, -1):
            for s in E.find_setups(day, d):
                i = s['i']
                if mn(day[i][0]) >= 14 * 60 + 45:
                    continue
                a = at[off + i] or 1e-9
                if abs(day[i][4] - day[i][1]) / a < 1.5:
                    continue
                far = s['bottom'] if d > 0 else s['top']
                for k in range(i + 1, len(day) - 1):
                    cc = day[k][4]
                    end = day[k][0] + 300
                    if mn(day[k][0]) + 5 > LAST_OLD or (cc - far) * d < 0:
                        break
                    pats = [p for p in P.patterns(day, k, d, cc) if p in PATS + ('star', 'motherbaby')]
                    if not pats:
                        continue
                    lo3 = min(x[3] for x in day[max(i + 1, k - 2):k + 1])
                    hi3 = max(x[2] for x in day[max(i + 1, k - 2):k + 1])
                    band = 0.0025 * cc
                    stop = None
                    for L in levels(lows if d > 0 else highs, end, cc):
                        if d > 0 and lo3 <= L + band and lo3 >= L - 3 * band and cc > L:
                            stop = min(lo3, L - band) - 0.5 * (at[off + k] or a)
                            break
                        if d < 0 and hi3 >= L - band and hi3 <= L + 3 * band and cc < L:
                            stop = max(hi3, L + band) + 0.5 * (at[off + k] or a)
                            break
                    if stop is None or (cc - stop) * d <= 0:
                        continue
                    m = min(74, max(0, (E._minutes_from_open(end) - 5) // 5))
                    base = sum(q[m] for q in prevs) / len(prevs)
                    rv = cum[dk][m] / base if base > 0 else 0
                    ok = rv >= 2 and NF.intraday(end) == d and NF.reg.get(dk, 0) == d
                    rows.append(dict(sym=sym, date=str(dk), side=d, t=mn(end), entry=cc, sl_pct=(cc - stop) * d / cc * 100,
                                     r=walk(day, k + 1, d, cc, stop), ok=ok))
                    break                       # first S/R candle per displacement OB
    return rows


def money(rows, cap, risk_rs):
    out = []
    for x in rows:
        val = min(risk_rs / (x['sl_pct'] / 100), cap * 5)
        out.append(x['r'] * val * x['sl_pct'] / 100 - charges(val))
    return out


def stats(name, rows):
    if not rows:
        print(f'{name:<34} trades 0')
        return
    n = len(rows)
    net = [x['r'] - 0.0005 * 100 / x['sl_pct'] for x in rows]
    m = sum(net) / n
    sd = (sum((v - m) ** 2 for v in net) / max(n - 1, 1)) ** 0.5
    w = sum(x['r'] > 0 for x in rows) / n * 100
    tg = sum(x['r'] >= 2 for x in rows) / n * 100
    sl = sum(x['r'] <= -1 for x in rows) / n * 100
    p10 = money(rows, 10000, 250)
    p1l = money(rows, 100000, 1000)
    eq = pk = dd = 0
    for v in p10:
        eq += v; pk = max(pk, eq); dd = min(dd, eq - pk)
    print(f'{name:<34} n {n:>4} win {w:4.1f}% 2R {tg:4.1f}% SL {sl:4.1f}% net {m:+.3f}R t {m / (sd / n ** 0.5) if sd else 0:+.1f} '
          f'| 10k Rs{sum(p10):+7.0f} DD {dd:6.0f} | 1L Rs{sum(p1l):+8.0f}')


def caps(rows):
    out, day, lossR, sls = [], None, 0, 0
    for x in sorted(rows, key=lambda x: (x['date'], x['t'])):
        if x['date'] != day:
            day, lossR, sls = x['date'], 0, 0
        if lossR <= -2 or sls >= 2:
            continue
        out.append(x)
        lossR += min(x['r'], 0)
        sls += x['r'] <= -1
    return out


def main():
    days = 365
    n5, nd = nifty_data(days)
    NF = Nifty(clean(n5), nd)
    first = (datetime.now(IST) - timedelta(days=days)).date()
    rows, drows, ns = [], [], 0
    for s, c in stocks(days):
        rows += scan(s, c, NF, first)
        drows += scan_disp(s, c, NF, first)
        ns += 1
    rows.sort(key=lambda x: (x['date'], x['t']))
    drows.sort(key=lambda x: (x['date'], x['t']))
    print(f"Kite data: {ns} F&O stocks, {rows[0]['date'] if rows else '-'} .. {rows[-1]['date'] if rows else '-'}")
    print('=== SETUP A: 15m OB + In play + Nifty + 1h S/R + Engulfing/Hammer/InvHammer ===')
    base = rows
    reg = [x for x in base if x['reg'] == x['side']]
    big = [x for x in reg if x['sl_pct'] >= 0.5]
    win = [x for x in big if 570 <= x['t'] <= LAST_NEW]
    final = caps(win)
    stats('1 Setup 1 (purana)', base)
    stats('2 + Nifty trend 20+50', reg)
    stats('3 + SL >= 0.5%', big)
    stats('4 + entry 9:30-14:45', win)
    stats('5 + din ka max -2R / 2 SL', final)
    for nm, rr in (('2 (trend) pehla aadha', reg), ('2 (trend) doosra aadha', reg)):
        ds = sorted({x['date'] for x in rr})
        if ds:
            mid = ds[len(ds) // 2]
            stats('  ' + nm, [x for x in rr if (x['date'] < mid) == ('pehla' in nm)])
    print('=== SETUP B: 5m Displacement OB -> candle at 1h S/R ===')
    stats('B bina filter', drows)
    ok = [x for x in drows if x['ok']]
    stats('B + trend + in play + Nifty aaj', ok)
    ds = sorted({x['date'] for x in ok})
    if ds:
        mid = ds[len(ds) // 2]
        stats('  B pehla aadha', [x for x in ok if x['date'] < mid])
        stats('  B doosra aadha', [x for x in ok if x['date'] >= mid])
    print('Mahine (A step 2, Rs10k / Rs250):')
    mon = {}
    for x, p in zip(reg, money(reg, 10000, 250)):
        mon.setdefault(x['date'][:7], [0, 0.0])
        mon[x['date'][:7]][0] += 1
        mon[x['date'][:7]][1] += p
    print('  ' + '  '.join(f'{k[2:]}:{v[0]}/{v[1]:+.0f}' for k, v in sorted(mon.items())))
    CACHE.mkdir(exist_ok=True)
    (CACHE / 'report.json').write_text(json.dumps({'A': reg, 'B': ok}))


if __name__ == '__main__':
    main()
