"""Order-block + A+ pattern backtest on the site's own Kite 5-minute candles (run on the server).

Uses the same engine functions the live board uses (find_setups, grade_setup, inverted hammer,
VWAP, volume) and the Kite login the server daemon already saved for today.

    python3 scripts/ob_kite_backtest.py            # last 10 sessions + today in detail
    python3 scripts/ob_kite_backtest.py --days 20

Rules: entry when the plan confirms (latest 15:00), loss at the invalid level (-1R),
win at 2R, otherwise closed at 15:20. Cost 0.05% of price per trade, in R.
Only stdlib: no numpy/pandas needed on the server.
"""
import argparse, json, os, random, sys, time
from datetime import datetime
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent))
import orderblock_engine as E
import run_kite as rk

COST, LAST, EXIT = 0.0005, 15 * 60, 15 * 60 + 20
CACHE = Path(os.environ.get('OB_BT_CACHE', '/tmp/kite5m.json'))


def mn(ts):
    return E._minutes_from_open(ts) + 555


def hhmm(ts):
    return datetime.fromtimestamp(ts, E.IST).strftime('%H:%M')


def walk(day, k0, d, entry, stop):
    risk = (entry - stop) * d
    tgt = entry + d * E.TARGET_R * risk
    for k in range(k0, len(day)):
        h, l, c = day[k][2], day[k][3], day[k][4]
        if (l <= stop) if d > 0 else (h >= stop):
            return -1.0, 'invalid'
        if (h >= tgt) if d > 0 else (l <= tgt):
            return E.TARGET_R, '2R'
        if mn(day[k][0]) >= EXIT:
            return (c - entry) * d / risk, '15:20'
    return (day[-1][4] - entry) * d / risk, 'close'


def fetch(days):
    cache = CACHE if os.environ.get('OB_BT_CACHE') else CACHE.with_name(f'kite5m_{days}d.json')
    if cache.exists() and time.time() - cache.stat().st_mtime < 6 * 3600:
        return json.loads(cache.read_text())
    env = rk.env_values()
    key = env.get('KITE_API_KEY')
    tok = rk.cached_token(key)
    if not tok:
        sys.exit('Aaj ka Kite token nahi mila - pehle phone se Kite login karo')
    k = E.Kite(key, tok)
    uni = k.fno_universe()
    syms = sorted(uni)
    out = {}
    for n, s in enumerate(syms):
        try:
            raw = k._hist(uni[s]['nse_token'], E.INTERVAL, days)
            out[s] = [[E._ts(E._fix_tz(c[0])), c[1], c[2], c[3], c[4], c[5]] for c in raw]
        except Exception as e:
            print('skip', s, e)
        if n % 25 == 0:
            print(f'  {n}/{len(syms)} stocks downloaded', flush=True)
    cache.write_text(json.dumps(out))
    return out


def aplus_all(full, d):
    """Every 15m inverted hammer at a 15m order block today (engine rules), not just the newest."""
    bars = E.to_tf(full, E.APLUS_TF)
    day = E.split_days(bars)[-1]
    off = len(bars) - len(day)
    atrs = E.atr(bars)
    vols = [b[5] for b in bars]
    pv = vv = 0.0
    vw = []
    for b in day:
        pv += (b[2] + b[3] + b[4]) / 3 * b[5]; vv += b[5]
        vw.append(pv / vv if vv else b[4])
    out = []
    for s in E.find_setups(day, d):
        i = s['i']
        if mn(day[i][0]) >= 14 * 60 + 45:
            continue
        near, far = (s['top'], s['bottom']) if d > 0 else (s['bottom'], s['top'])
        stop = far - d * max(0.5 * (atrs[off + i] or 0), 0.05)
        for k in range(i + 1, len(day)):
            o, h, l, c = day[k][1:5]
            if mn(day[k][0]) > LAST or (c - far) * d < 0:
                break
            lo = max(i + 1, k - 2)
            touched = min(x[3] for x in day[lo:k + 1]) <= near if d > 0 else max(x[2] for x in day[lo:k + 1]) >= near
            if not touched or not E.inverted_hammer(o, h, l, c, d):
                continue
            g = off + k
            pr = [x for x in vols[max(0, g - 20):g] if x > 0]
            vr = vols[g] / (sum(pr) / len(pr)) if pr else 0
            ok = (c - vw[k]) * d >= 0 and vr >= E.APLUS_VOL and (c - stop) * d > 0
            out.append(dict(t=day[k][0], end=day[k][0] + E.APLUS_TF * 60, entry=c, stop=stop,
                            vwap=(c - vw[k]) * d >= 0, vol=vr >= E.APLUS_VOL, vr=round(vr, 2), aplus=ok))
            if ok:
                break
    return out


def run_day(data, dk, rnd):
    ob, pat = [], []
    for sym, cand in data.items():
        idx = [n for n, c in enumerate(cand) if E._day_key(c[0]) == dk]
        if len(idx) < 60 or idx[0] < 150:
            continue
        prev = cand[idx[0] - 1][4]
        full = cand[:idx[-1] + 1]
        off = idx[0]
        day = full[off:]
        cl = [x[4] for x in full]
        ef, es, at = E.ema(cl, 9), E.ema(cl, 15), E.atr(full)
        for d in (1, -1):
            side = 'BUY' if d > 0 else 'SELL'
            for s in E.find_setups(day, d):
                i = s['i']
                if mn(day[i][0]) >= 14 * 60 + 45:
                    continue
                a = at[off + i] or 1e-9
                g = E.grade_setup(s, d, day, off, ef, es, a, (day[i][4] - prev) / prev * 100)
                if not g:
                    continue
                row = dict(sym=sym, side=side, grade=g['grade'], traded=False)
                if g['t_entry']:
                    k = next(q for q in range(len(day)) if E._ts(day[q][0]) == g['t_entry'])
                    if mn(day[k][0]) <= LAST:
                        far = s['bottom'] if d > 0 else s['top']
                        stop = far - d * max(E.STOP_ATR * a, 0.05)
                        e = day[k][4]; risk = (e - stop) * d
                        r, how = walk(day, k + 1, d, e, stop)
                        row.update(traded=True, r=r, how=how, net=r - COST * e / risk)
                        q = rnd.randint(i + 1, len(day) - 3)
                        if mn(day[q][0]) <= LAST:
                            e2 = day[q][4]
                            r2, _ = walk(day, q + 1, d, e2, e2 - d * risk)
                            row.update(rand=r2, rand_net=r2 - COST * e2 / risk)
                ob.append(row)
            for p in aplus_all(full, d):
                k = next((q for q in range(len(day)) if day[q][0] >= p['end']), None)
                risk = (p['entry'] - p['stop']) * d
                if k is None or risk <= 0:
                    continue
                r, how = walk(day, k, d, p['entry'], p['stop'])
                pat.append(dict(sym=sym, side=side, t=hhmm(p['t']), vr=p['vr'], vwap=p['vwap'], vol=p['vol'],
                                aplus=p['aplus'], r=r, how=how, net=r - COST * p['entry'] / risk))
    return ob, pat


def line(name, rows, r='r', net='net'):
    rows = [x for x in rows if r in x]
    if not rows:
        return f'{name:<26} trades 0'
    n = len(rows)
    win = sum(x[r] > 0 for x in rows) / n * 100
    t2 = sum(x[r] >= E.TARGET_R for x in rows) / n * 100
    inv = sum(x[r] <= -1 for x in rows) / n * 100
    nt = sum(x[net] for x in rows)
    return f'{name:<26} trades {n:>5}  win {win:5.1f}%  2R {t2:5.1f}%  invalid {inv:5.1f}%  net/trade {nt / n:+.3f}R  total {nt:+.1f}R'


def report(title, ob, pat):
    t = [x for x in ob if x['traded']]
    print(f'\n===== {title}')
    print(f'order blocks bane {len(ob)}, confirm hue (trade) {len(t)}')
    print(line('Saare order blocks', t))
    print(line('Random entry (control)', t, 'rand', 'rand_net'))
    for g in 'ABC':
        print(line(f'  Grade {g}', [x for x in t if x['grade'] == g]))
    for s in ('BUY', 'SELL'):
        print(line(f'  {s} side', [x for x in t if x['side'] == s]))
    print(line('15m inv. hammer at OB', pat))
    print(line('  A+ (VWAP + vol>=1.2x)', [x for x in pat if x['aplus']]))
    print(line('  hammer, filter fail', [x for x in pat if not x['aplus']]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--days', type=int, default=10, help='sessions to test')
    a = ap.parse_args()
    data = fetch(a.days * 2 + 12)
    days = sorted({E._day_key(c[0]) for v in data.values() for c in v})
    test = days[-a.days:]
    print(f'Kite data: {len(data)} F&O stocks, sessions {days[0]} .. {days[-1]}')
    allob, allpat, per = [], [], []
    for n, dk in enumerate(test):
        ob, pat = run_day(data, dk, random.Random(n))
        allob += ob; allpat += pat
        t = [x for x in ob if x['traded']]; ap_ = [x for x in pat if x['aplus']]
        ga = [x for x in t if x['grade'] == 'A']
        f = lambda rows: (f"{len(rows):>4} win {sum(x['r'] > 0 for x in rows) / len(rows) * 100:3.0f}% net {sum(x['net'] for x in rows) / len(rows):+.2f}R") if rows else '   0'
        per.append(f'{dk}  OB {f(t)} | A {f(ga)} | A+ {f(ap_)}')
        if dk == test[-1]:
            report(f'AAJ {dk}', ob, pat)
            print('\nAaj ke A+ (time = 15m pattern candle):')
            for x in sorted([x for x in pat if x['aplus']], key=lambda x: x['t']):
                print(f"  {x['t']}  {x['sym']:<12} {x['side']:<4} vol {x['vr']:>5}x  result {x['r']:+.2f}R ({x['how']})")
    report(f'{len(test)} SESSIONS {test[0]} .. {test[-1]}', allob, allpat)
    print('\nDin-ba-din:')
    print('\n'.join(per))


if __name__ == '__main__':
    main()
