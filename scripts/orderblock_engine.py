#!/usr/bin/env python3
"""
Order Block engine for dropouttraders.in/orderblock.html

Reads intraday candles for every NSE F&O stock, finds:
  * order blocks   (last opposite candle before an impulsive move)
  * support / resistance (nearest unbroken swing low / high)
  * liquidity pools (clusters of equal highs / lows)
then scores each stock on momentum, OI build-up, volume and order-block
reaction, zeroes out choppy stocks, and writes data/orderblock.json.

Data sources
------------
  --source kite    Zerodha Kite Connect REST API (no kiteconnect package needed)
                   needs env KITE_API_KEY and KITE_ACCESS_TOKEN.
                   The access token expires every day (Kite rule), so a fresh
                   login is needed each morning.
  --source sample  Deterministic synthetic candles. Output is flagged
                   "is_sample": true and the page shows a SAMPLE badge.

IMPORTANT: Kite Connect market data is licensed for the API holder's own
use. Showing it to the public / paying users is redistribution and needs a
licensed data vendor. Use kite for personal testing only.

Usage
-----
  python3 scripts/orderblock_engine.py --source sample
  KITE_API_KEY=... KITE_ACCESS_TOKEN=... python3 scripts/orderblock_engine.py --source kite
"""
from __future__ import annotations

import argparse
import hashlib
import csv
import io
import json
import math
import os
import random
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT_FILE = ROOT / "data" / "orderblock.json"
IST = timezone(timedelta(hours=5, minutes=30))

# ---------------------------------------------------------------- tunables
INTERVAL = "5minute"      # candle size used for detection (finished candles only)
INTERVAL_MIN = 5
BARS_PER_DAY = 75         # 09:15-15:30 in 5-minute bars
LOOKBACK_DAYS = 10        # history pulled per stock
CANDLES_OUT = 80          # today's candles shipped with the board per stock (one session)
HIST_DAYS = 4             # previous sessions shipped separately for the chart popup
ATR_LEN = 14
IMPULSE_BARS = 3          # bars after the OB candle that must show displacement
IMPULSE_ATR = 1.5         # displacement must exceed this many ATRs
PIVOT_LEN = 3             # bars each side for a multi-day swing high/low
SWING_K = 2               # bars each side for an intraday swing (structure)
EQUAL_TOL = 0.0015        # 0.15% = "equal" highs/lows for liquidity pools
CHOP_LEN = 20
CHOP_ER = 0.20            # efficiency ratio below this = choppy -> score 0
SIGNAL_CUT = 55           # score needed (plus right side of VWAP) for a 'signal' gate
BOARD_SIZE = 20           # per side (20 bull + 20 bear on the board)
TICK_S = 3                # live candle push between full board updates (one Kite /quote call each)
OPEN_SKIP_MIN = 5         # 09:15-09:20 is the opening rush: strength restarts after it
OR_MIN = 15               # opening range used as the first structure level
OB_LOOKBACK = 12          # bars to look back from a break for the order-block candle
PICKS_PER_SIDE = 3
SECTOR_CAP = 2            # max picks from one sector
EVENT_RISK_X = 3.0        # a fall bigger than 3x the normal daily range ...
EVENT_RISK_MIN = 6.0      # ... and at least 6% = event risk (amber, no levels, no pick)
LEVEL_GAP = 0.0015        # targets closer than 0.15% are merged
# --- order-block quality rules, chosen by backtest (scripts/ob_backtest.py, Sep-Dec 2026, 216 F&O stocks)
STOP_ATR = 0.5            # stop sits 0.5 ATR beyond the far edge of the zone (tight stops got eaten by costs)
TARGET_R = 2.0            # fixed 2R target; 3R shown as the stretch level
SWEEP_LOOK = 10           # bars before the OB candle whose extreme it must run (liquidity sweep)
EMA_FAST, EMA_SLOW = 9, 15
# --- A+ rule (research Dec 2026, docs/ob-backtest.md): 15-minute order block, price back in the zone,
#     an INVERTED HAMMER (bull: long upper wick / bear: long lower wick) closing on the right side of VWAP
#     with volume >= 1.2x the previous 20 fifteen-minute bars -> enter at its close, SL zone + 0.5 ATR, 2R
APLUS_TF = 15
APLUS_VOL = 1.2
# --- A+ v2 (Dec 2026 re-test, docs/ob-backtest.md part 3): only the day's first break + >= 1 ATR displacement
APLUS_DISP = 1.0          # break bar must close >= 1 ATR beyond the OB far edge
APLUS_FIRST_ONLY = True   # only the first break of the day per side (opening-range order block)
APLUS_LAST_BREAK = 14 * 60 + 45 - 555   # no new order block after 14:45
APLUS_LAST_ENTRY = 14 * 60 + 15 - 555   # no new entry after the 14:15 bar (later entries had no time to work)
APLUS_EXIT = 15 * 60 - 555              # time exit at the close of the 15:00 bar (15:15)
APLUS_COST = 0.0005       # 0.05% per round trip (brokerage + STT + slippage) for the scorecard

# Sector map for common F&O names; anything missing shows as "Others".
SECTORS = {
    "PSU Banks": "SBIN BANKBARODA PNB CANBK UNIONBANK INDIANB BANKINDIA",
    "Private Banks": "HDFCBANK ICICIBANK KOTAKBANK AXISBANK INDUSINDBK FEDERALBNK IDFCFIRSTB AUBANK BANDHANBNK RBLBANK YESBANK",
    "NBFC & Lending": "BAJFINANCE BAJAJFINSV SHRIRAMFIN CHOLAFIN MUTHOOTFIN MANAPPURAM LICHSGFIN PFC RECLTD SBICARD LTF JIOFIN ABCAPITAL POONAWALLA IIFL HUDCO IRFC PNBHOUSING",
    "Insurance": "HDFCLIFE SBILIFE ICICIPRULI ICICIGI LICI POLICYBZR",
    "Capital Markets": "HDFCAMC BSE CDSL MCX ANGELONE NUVAMA KFINTECH CAMS 360ONE",
    "IT": "TCS INFY HCLTECH WIPRO TECHM LTIM MPHASIS PERSISTENT COFORGE OFSS KPITTECH TATAELXSI TATATECH CYIENT BSOFT NAUKRI",
    "Auto": "MARUTI TATAMOTORS M&M BAJAJ-AUTO EICHERMOT HEROMOTOCO TVSMOTOR ASHOKLEY",
    "Auto Ancillaries": "BHARATFORG MOTHERSON BOSCHLTD EXIDEIND TIINDIA SONACOMS UNOMINDA APOLLOTYRE MRF BALKRISIND",
    "Pharma": "SUNPHARMA DRREDDY CIPLA DIVISLAB LUPIN AUROPHARMA ZYDUSLIFE ALKEM TORNTPHARM BIOCON GLENMARK LAURUSLABS MANKIND GRANULES IPCALAB PPLPHARMA",
    "Healthcare": "APOLLOHOSP MAXHEALTH FORTIS SYNGENE",
    "FMCG": "HINDUNILVR ITC NESTLEIND BRITANNIA DABUR MARICO GODREJCP COLPAL TATACONSUM UNITDSPR VBL PATANJALI RADICO",
    "Metals & Mining": "TATASTEEL JSWSTEEL HINDALCO VEDL SAIL NMDC JINDALSTEL NATIONALUM HINDZINC COALINDIA APLAPOLLO",
    "Oil & Gas": "RELIANCE ONGC BPCL IOC HINDPETRO GAIL PETRONET OIL",
    "Power": "NTPC POWERGRID TATAPOWER ADANIGREEN ADANIENSOL NHPC JSWENERGY IREDA TORNTPOWER ADANIPOWER SUZLON INOXWIND",
    "Capital Goods": "SIEMENS ABB BHEL CGPOWER CUMMINSIND POLYCAB KEI SOLARINDS BLUESTARCO KAYNES PGEL",
    "Defence": "HAL BEL BDL MAZDOCK",
    "Infra & Construction": "LT NCC NBCC RVNL GMRAIRPORT ADANIENT",
    "Logistics": "ADANIPORTS CONCOR IRCTC DELHIVERY",
    "Cement & Building": "ULTRACEMCO GRASIM SHREECEM AMBUJACEM ACC DALBHARAT ASTRAL SUPREMEIND",
    "Chemicals": "PIIND UPL SRF DEEPAKNTR TATACHEM COROMANDEL PIDILITIND",
    "Consumer Durables": "TITAN HAVELLS VOLTAS DIXON KALYANKJIL CROMPTON AMBER ASIANPAINT PAGEIND",
    "Retail & Internet": "TRENT DMART ETERNAL NYKAA PAYTM SWIGGY JUBLFOOD INDHOTEL",
    "Telecom": "BHARTIARTL IDEA INDUSTOWER TATACOMM",
    "Media": "PVRINOX SUNTV",
    "Realty": "DLF GODREJPROP OBEROIRLTY PRESTIGE LODHA PHOENIXLTD",
}
# SECTORS above = the F&O sample universe (and a fallback sector for F&O names
# that are not in the Nifty 500 list). Real sectors come from NSE's official
# Nifty 500 list (data/nifty500.csv, column "Industry").
FNO_SAMPLE = sorted({s for names in SECTORS.values() for s in names.split()})
N500_FILE = ROOT / "data" / "nifty500.csv"
N500_URL = "https://archives.nseindia.com/content/indices/ind_nifty500list.csv"
CUSTOM_TO_OFFICIAL = {
    "PSU Banks": "Financial Services", "Private Banks": "Financial Services",
    "NBFC & Lending": "Financial Services", "Insurance": "Financial Services",
    "Capital Markets": "Financial Services", "IT": "Information Technology",
    "Auto": "Automobile and Auto Components", "Auto Ancillaries": "Automobile and Auto Components",
    "Pharma": "Healthcare", "Healthcare": "Healthcare", "FMCG": "Fast Moving Consumer Goods",
    "Metals & Mining": "Metals & Mining", "Oil & Gas": "Oil Gas & Consumable Fuels",
    "Power": "Power", "Capital Goods": "Capital Goods", "Defence": "Capital Goods",
    "Infra & Construction": "Construction", "Logistics": "Services",
    "Cement & Building": "Construction Materials", "Chemicals": "Chemicals",
    "Consumer Durables": "Consumer Durables", "Retail & Internet": "Consumer Services",
    "Telecom": "Telecommunication", "Media": "Media Entertainment & Publication",
    "Realty": "Realty",
}


def refresh_nifty500(timeout=15):
    """Try to pull NSE's current Nifty 500 list (server only); keep the bundled copy on failure."""
    try:
        import requests
        r = requests.get(N500_URL, timeout=timeout, headers={"User-Agent": "Mozilla/5.0"})
        if r.ok and r.text.startswith("Company Name") and r.text.count("\n") > 400:
            N500_FILE.write_text(r.text)
            return True
    except Exception:
        pass
    return False


def load_nifty500():
    try:
        with open(N500_FILE, newline="") as f:
            return {r["Symbol"].strip(): r["Industry"].strip() for r in csv.DictReader(f) if r.get("Symbol")}
    except FileNotFoundError:
        return {}


NIFTY500 = load_nifty500()
SECTOR_OF = {s: CUSTOM_TO_OFFICIAL.get(sec, sec) for sec, names in SECTORS.items() for s in names.split()}
SECTOR_OF.update(NIFTY500)


# ============================================================ indicators
def ema(values, n):
    k = 2 / (n + 1)
    out, prev = [], None
    for v in values:
        prev = v if prev is None else v * k + prev * (1 - k)
        out.append(prev)
    return out


def atr(candles, n=ATR_LEN):
    trs = []
    for i, c in enumerate(candles):
        _, o, h, l, cl, _v = c[:6]
        pc = candles[i - 1][4] if i else cl
        trs.append(max(h - l, abs(h - pc), abs(l - pc)))
    out, prev = [], None
    for i, tr in enumerate(trs):
        prev = tr if prev is None else (prev * (n - 1) + tr) / n
        out.append(prev)
    return out


def efficiency_ratio(closes, n=CHOP_LEN):
    """Kaufman ER: 1 = straight-line trend, 0 = pure chop."""
    if len(closes) <= n:
        return 0.0
    seg = closes[-n - 1:]
    net = abs(seg[-1] - seg[0])
    path = sum(abs(seg[i] - seg[i - 1]) for i in range(1, len(seg)))
    return net / path if path else 0.0


# ============================================================ structure
def find_order_blocks(candles, atrs):
    """Return list of dicts {type, top, bottom, time, index, mitigated}."""
    obs = []
    n = len(candles)
    for i in range(1, n - IMPULSE_BARS):
        t, o, h, l, c, _ = candles[i][:6]
        a = atrs[i] or 1e-9
        fut = candles[i + 1:i + 1 + IMPULSE_BARS]
        hi_after = max(x[2] for x in fut)
        lo_after = min(x[3] for x in fut)
        # bullish OB: bearish candle followed by an up-move that clears its high
        if c < o and fut[-1][4] - c > IMPULSE_ATR * a and hi_after > h:
            obs.append({"type": "bull", "top": h, "bottom": l, "time": t, "index": i})
        # bearish OB: bullish candle followed by a down-move below its low
        elif c > o and c - fut[-1][4] > IMPULSE_ATR * a and lo_after < l:
            obs.append({"type": "bear", "top": h, "bottom": l, "time": t, "index": i})

    # mitigation: a later CLOSE through the far side of the zone invalidates it
    for ob in obs:
        later = candles[ob["index"] + IMPULSE_BARS + 1:]
        if ob["type"] == "bull":
            ob["mitigated"] = any(x[4] < ob["bottom"] for x in later)
        else:
            ob["mitigated"] = any(x[4] > ob["top"] for x in later)
    return obs


def pivots(candles, k=PIVOT_LEN):
    highs, lows = [], []
    for i in range(k, len(candles) - k):
        h, l = candles[i][2], candles[i][3]
        win = candles[i - k:i + k + 1]
        if h == max(x[2] for x in win):
            highs.append((i, h))
        if l == min(x[3] for x in win):
            lows.append((i, l))
    return highs, lows


def support_resistance(price, highs, lows):
    sup = max((p for _, p in lows if p < price), default=None)
    res = min((p for _, p in highs if p > price), default=None)
    return sup, res


def liquidity_pools(price, highs, lows, tol=EQUAL_TOL):
    """Equal highs above price = buy-side liquidity, equal lows below = sell-side."""
    pools = []

    def clusters(points):
        pts = sorted(p for _, p in points)
        out, cur = [], []
        for p in pts:
            if cur and abs(p - cur[0]) / cur[0] > tol:
                if len(cur) >= 2:
                    out.append(sum(cur) / len(cur))
                cur = []
            cur.append(p)
        if len(cur) >= 2:
            out.append(sum(cur) / len(cur))
        return out

    for lvl in clusters(highs):
        if lvl > price:
            pools.append({"type": "buy_side", "price": round(lvl, 2)})
    for lvl in clusters(lows):
        if lvl < price:
            pools.append({"type": "sell_side", "price": round(lvl, 2)})
    return pools


# ============================================================ session helpers
def _minutes_from_open(ts):
    d = datetime.fromtimestamp(_ts(ts), IST)
    return (d.hour * 60 + d.minute) - (9 * 60 + 15)


def split_days(candles):
    days = {}
    for c in candles:
        days.setdefault(_day_key(c[0]), []).append(c)
    return [days[k] for k in sorted(days)]


def normal_range_pct(days):
    """Median high-low range (% of close) of the previous sessions.
    The median ignores a one-off split/bonus day, so the score isn't inflated after one."""
    rngs = []
    for d in days[-11:-1]:
        h, l, cl = max(x[2] for x in d), min(x[3] for x in d), d[-1][4]
        if cl:
            rngs.append((h - l) / cl * 100)
    if not rngs:
        return 2.0
    rngs.sort()
    m = rngs[len(rngs) // 2]
    return max(m, 0.5)


def finished(today, now_ts=None):
    """Drop the candle that is still forming, so levels only change when a bar closes."""
    if now_ts and today and _ts(today[-1][0]) + INTERVAL_MIN * 60 > now_ts:
        return today[:-1]
    return today


def _tick(x):
    return round(round(x / 0.05) * 0.05, 2)


def intraday_strength(done, prev_close, rng_pct):
    """0-100: how far the stock moved for its normal range, times how straight it moved.
    Reading starts after the opening rush (09:20)."""
    if not done or not prev_close:
        return 0.0, 0.0, 0
    after = [c for c in done if _minutes_from_open(c[0]) >= OPEN_SKIP_MIN]
    if len(after) >= 2:
        before = len(done) - len(after)
        closes = [done[before - 1][4] if before else after[0][1]] + [c[4] for c in after]
    else:
        closes = [prev_close] + [c[4] for c in done]
    net = closes[-1] - closes[0]
    path = sum(abs(closes[i] - closes[i - 1]) for i in range(1, len(closes)))
    er = abs(net) / path if path else 0.0
    pchg = (done[-1][4] - prev_close) / prev_close * 100
    direction = 1 if pchg > 0 else -1 if pchg < 0 else 0
    # a stock that ran one way since 09:20 but is net the other way for the day is not clean
    if direction == 0 or (net and (net > 0) != (direction > 0)):
        return 0.0, er, direction
    move = min(abs(pchg) / rng_pct, 1.5) / 1.5
    return round(100 * move * (0.4 + 0.6 * er), 1), er, direction


def intraday_swings(day, k=SWING_K):
    highs, lows = [], []
    for i in range(k, len(day) - k):
        win = day[i - k:i + k + 1]
        if day[i][2] == max(x[2] for x in win):
            highs.append(i)
        if day[i][3] == min(x[3] for x in win):
            lows.append(i)
    return highs, lows


def find_setups(day, d, k=SWING_K):
    """Break-of-structure order blocks for side d (+1 bull, -1 bear) in today's finished bars.

    Structure starts at the opening range (first 15 min). Each later confirmed swing
    becomes the next level. When a bar CLOSES through the level, the order block is the
    last opposite candle before that move. Returns oldest -> newest."""
    n = len(day)
    or_n = max(1, OR_MIN // INTERVAL_MIN)
    if n <= or_n or d == 0:
        return []
    hi_sw, lo_sw = intraday_swings(day, k)
    swings = set(hi_sw if d > 0 else lo_sw)
    level = max(x[2] for x in day[:or_n]) if d > 0 else min(x[3] for x in day[:or_n])
    broken, out = False, []
    for i in range(or_n, n):
        p = i - k
        if p >= or_n and p in swings:                # a swing just got confirmed
            level, broken = (day[p][2] if d > 0 else day[p][3]), False
        c = day[i][4]
        if not broken and ((d > 0 and c > level) or (d < 0 and c < level)):
            broken = True
            j = i - 1
            while j >= 0 and i - j <= OB_LOOKBACK:
                o_, cl = day[j][1], day[j][4]
                if (d > 0 and cl < o_) or (d < 0 and cl > o_):
                    break
                j -= 1
            if j < 0 or i - j > OB_LOOKBACK:
                continue
            ob = day[j]
            out.append({"t": _ts(ob[0]), "t_break": _ts(day[i][0]), "top": ob[2], "bottom": ob[3],
                        "level": level, "i": i, "j": j})
    for s in out:
        later = day[s["i"] + 1:]
        s["mitigated"] = any((x[4] < s["bottom"]) if d > 0 else (x[4] > s["top"]) for x in later)
    return out


def _merge(levels, ref):
    out = []
    for x in sorted(set(levels), key=lambda v: abs(v - ref)):
        if all(abs(x - y) / ref > LEVEL_GAP for y in out):
            out.append(x)
    return out


def grade_setup(setup, d, day, off, ema_f, ema_s, atr_v, pchg):
    """Backtest-validated order-block trade plan (see scripts/ob_backtest.py).

    - quality: liquidity sweep by the OB candle, EMA 9/15 aligned with the trade, day moving the same way
    - entry: wait for price to come back INTO the zone, then a bar that CLOSES back out with a body
      in the trade direction -> enter at that close (confirmation). Before that the plan is 'waiting'.
    - stop: far edge of the zone +/- 0.5 ATR.  target: 2R (3R stretch).  No R1/R2/S1/S2 levels.
    off = index of day[0] inside the full candle list (for the EMA arrays)."""
    top, bot = setup["top"], setup["bottom"]
    near, far = (top, bot) if d > 0 else (bot, top)
    i, j = setup["i"], setup["j"]
    stop = far - d * max(STOP_ATR * atr_v, 0.05)
    # liquidity sweep: the OB candle (or the 2 before it) ran the prior extreme
    lb = day[max(0, j - 2 - SWEEP_LOOK):max(0, j - 2)]
    if lb:
        if d > 0:
            sweep = min(x[3] for x in day[max(0, j - 2):j + 1]) < min(x[3] for x in lb)
        else:
            sweep = max(x[2] for x in day[max(0, j - 2):j + 1]) > max(x[2] for x in lb)
    else:
        sweep = False
    gi = off + i
    ema_ok = (ema_f[gi] - ema_s[gi]) * d > 0 if 0 <= gi < len(ema_f) else False
    day_ok = pchg * d > 0
    # walk forward from the break bar
    status, entry, k_conf, inside = "waiting", near, None, False
    for k in range(i + 1, len(day)):
        o_, h_, l_, c_ = day[k][1], day[k][2], day[k][3], day[k][4]
        if k_conf is None:
            if (c_ - far) * d < 0:
                status = "invalid"; break
            if (l_ <= near) if d > 0 else (h_ >= near):
                inside = True; status = "in zone"
            if inside and (c_ - near) * d > 0 and (c_ - o_) * d > 0:
                k_conf, entry, status = k, c_, "confirmed"
        else:
            risk_ = (entry - stop) * d
            if (l_ <= stop) if d > 0 else (h_ >= stop):
                status = "stopped"; break
            if risk_ > 0 and ((h_ >= entry + d * TARGET_R * risk_) if d > 0 else (l_ <= entry + d * TARGET_R * risk_)):
                status = "target hit"; break
    risk = (entry - stop) * d
    if risk <= 0:
        return None
    grade = "A" if (sweep and ema_ok and day_ok) else "B" if (ema_ok and day_ok) else "C"
    t2 = entry + d * TARGET_R * risk
    t3 = entry + d * (TARGET_R + 1) * risk
    return {
        "zone": _tick(near), "zone_lo": _tick(bot), "zone_hi": _tick(top),
        "entry": _tick(entry), "stop": _tick(stop), "t1": _tick(t2), "t2": _tick(t3),
        "target": _tick(t2), "stretch": _tick(t3), "projected": False, "extra": [],
        "rr": TARGET_R, "risk": round(risk, 2),
        "status": status, "grade": grade, "sweep": bool(sweep), "ema_ok": bool(ema_ok), "day_ok": bool(day_ok),
        "dist_pct": 0.0, "t": setup["t"], "t_break": setup["t_break"],
        "t_entry": _ts(day[k_conf][0]) if k_conf is not None else None,
    }


def to_tf(candles, tf=APLUS_TF, now_ts=None):
    """Group 5-minute candles into tf-minute bars aligned to 09:15. A bar is used only once all of its
    5-minute bars are finished (or the session ended)."""
    out, cur, key = [], None, None
    per = tf // INTERVAL_MIN
    for c in candles:
        m = _minutes_from_open(c[0])
        k = (_day_key(c[0]), m // tf)
        if k != key:
            if cur: out.append(cur)
            key, cur = k, [c[0], c[1], c[2], c[3], c[4], c[5], 1]
        else:
            cur[2] = max(cur[2], c[2]); cur[3] = min(cur[3], c[3]); cur[4] = c[4]; cur[5] += c[5]; cur[6] += 1
    if cur: out.append(cur)
    if out and now_ts is not None:
        last = out[-1]
        end = _ts(last[0]) - (_minutes_from_open(last[0]) % tf) * 60 + tf * 60
        if end > now_ts:
            out.pop()                                   # still forming
    return [b[:6] for b in out]


def inverted_hammer(o, h, l, c, d):
    """Bull: long upper wick (>= 2x body), small lower wick. Bear: the mirror (long lower wick)."""
    rng_ = max(h - l, 1e-9); body = abs(c - o)
    if body <= 0.05 * rng_:
        return False
    up_w, lo_w = h - max(o, c), min(o, c) - l
    if d > 0:
        return up_w >= 2 * body and lo_w <= 0.6 * body + 0.1 * rng_
    return lo_w >= 2 * body and up_w <= 0.6 * body + 0.1 * rng_


def aplus_trades(candles, d, now_ts=None, all_days=False):
    """Every A+ trade for direction d (today only, or every day with all_days=True).

    A+ rule v2 (research Dec 2026, docs/ob-backtest.md part 3, 216 F&O stocks, 60 sessions):
      * 15-minute order block, and only the FIRST break of the day for that side
        (the opening-range break) -- later re-breaks were mostly noise
      * displacement: the break bar closes >= 1 ATR beyond the far edge of the order block
      * price comes back to the zone, then an inverted hammer (bull: long upper wick, bear: long lower
        wick) closes on the right side of VWAP with volume >= 1.2x the previous 20 bars
      * confirm level = that close, invalid level = zone far edge +/- 0.5 ATR, 2R level, time exit 15:15
    One trade at a time per stock and side. Each trade: status confirmed / target hit / stopped / time exit."""
    bars = to_tf(candles, APLUS_TF, now_ts)
    if len(bars) < 30 or d == 0:
        return []
    atrs = atr(bars)
    vols = [b[5] for b in bars]
    days = split_days(bars)
    out, pos = [], 0
    for di, day in enumerate(days):
        off = pos; pos += len(day)
        if not all_days and di != len(days) - 1:
            continue
        if di == 0 or len(day) < 4:
            continue
        pv = vv = 0.0
        vwap = []
        for b in day:
            pv += (b[2] + b[3] + b[4]) / 3 * b[5]; vv += b[5]
            vwap.append(pv / vv if vv else b[4])
        setups = find_setups(day, d)[:1] if APLUS_FIRST_ONLY else find_setups(day, d)
        for s in setups:
            i = s["i"]
            if _minutes_from_open(day[i][0]) >= APLUS_LAST_BREAK:
                continue
            a = atrs[off + i] or 1e-9
            near, far = (s["top"], s["bottom"]) if d > 0 else (s["bottom"], s["top"])
            if (day[i][4] - far) * d < APLUS_DISP * a:
                continue                                   # no real displacement = weak order block
            stop = far - d * max(STOP_ATR * a, 0.05)
            plan = None
            for k in range(i + 1, len(day)):
                o_, h_, l_, c_ = day[k][1], day[k][2], day[k][3], day[k][4]
                if plan is None:
                    if _minutes_from_open(day[k][0]) > APLUS_LAST_ENTRY or (c_ - far) * d < 0:
                        break
                    lo_k = max(i + 1, k - 2)
                    touched = min(x[3] for x in day[lo_k:k + 1]) <= near if d > 0 else max(x[2] for x in day[lo_k:k + 1]) >= near
                    if not touched or not inverted_hammer(o_, h_, l_, c_, d):
                        continue
                    g = off + k
                    prev = [x for x in vols[max(0, g - 20):g] if x > 0]
                    volr = vols[g] / (sum(prev) / len(prev)) if prev else 0
                    if (c_ - vwap[k]) * d < 0 or volr < APLUS_VOL or (c_ - stop) * d <= 0:
                        continue
                    if out and out[-1]["side"] == d and _ts(day[k][0]) <= (out[-1]["t_exit"] or 10 ** 12):
                        break                                  # already in a trade on this side
                    risk = (c_ - stop) * d
                    plan = {"side": d, "k": k, "entry": c_, "stop": stop, "risk": risk, "vol_x": round(volr, 2),
                            "target": c_ + d * TARGET_R * risk, "status": "confirmed", "exit": None, "t_exit": None,
                            "t": s["t"], "t_break": s["t_break"], "t_entry": _ts(day[k][0]),
                            "top": s["top"], "bottom": s["bottom"], "near": near, "day": str(_day_key(day[k][0]))}
                else:
                    if (l_ <= plan["stop"]) if d > 0 else (h_ >= plan["stop"]):
                        plan.update(status="stopped", exit=plan["stop"], t_exit=_ts(day[k][0])); break
                    if (h_ >= plan["target"]) if d > 0 else (l_ <= plan["target"]):
                        plan.update(status="target hit", exit=plan["target"], t_exit=_ts(day[k][0])); break
                    if _minutes_from_open(day[k][0]) >= APLUS_EXIT:
                        plan.update(status="time exit", exit=c_, t_exit=_ts(day[k][0])); break
            if plan:
                last = day[-1][4]
                plan["last"] = last
                ex = plan["exit"] if plan["exit"] is not None else last
                plan["r"] = round((ex - plan["entry"]) * d / plan["risk"], 3)
                plan["r_net"] = round(plan["r"] - APLUS_COST * plan["entry"] / plan["risk"], 3)
                plan["pct_net"] = round((ex - plan["entry"]) * d / plan["entry"] * 100 - APLUS_COST * 100, 3)
                out.append(plan)
    return out


def aplus_setup(candles, d, now_ts=None):
    """Newest A+ trade plan today for direction d (board format), or None."""
    tr = aplus_trades(candles, d, now_ts)
    if not tr:
        return None
    b = tr[-1]
    e, r = b["entry"], b["risk"]
    return {
        "zone": _tick(b["near"]), "zone_lo": _tick(b["bottom"]), "zone_hi": _tick(b["top"]),
        "entry": _tick(e), "stop": _tick(b["stop"]), "t1": _tick(e + d * TARGET_R * r), "t2": _tick(e + d * (TARGET_R + 1) * r),
        "target": _tick(e + d * TARGET_R * r), "stretch": _tick(e + d * (TARGET_R + 1) * r), "projected": False, "extra": [],
        "rr": TARGET_R, "risk": round(r, 2), "status": b["status"], "grade": "A+", "pattern": "Inverted Hammer",
        "tf": APLUS_TF, "vol_x": b["vol_x"], "side": d, "r_now": b["r"],
        "sweep": False, "ema_ok": True, "day_ok": True, "vwap_ok": True,
        "dist_pct": 0.0, "t": b["t"], "t_break": b["t_break"], "t_entry": b["t_entry"], "t_exit": b["t_exit"],
    }



# ============================================================ scoring
def score_stock(candles, prev_close, oi_change_pct=None, now_ts=None):
    closes = [c[4] for c in candles]
    price = closes[-1]
    ema_f, ema_s = ema(closes, EMA_FAST), ema(closes, EMA_SLOW)
    atrs = atr(candles)
    obs = find_order_blocks(candles, atrs)
    live_obs = [o for o in obs if not o["mitigated"]]
    highs, lows = pivots(candles)
    sup, res = support_resistance(price, highs, lows)
    pools = liquidity_pools(price, highs, lows)
    pchg = (price - prev_close) / prev_close * 100 if prev_close else 0.0

    days = split_days(candles)
    today = days[-1] if days else candles[-1:]
    done = finished(today, now_ts) or today[:1]
    rng = normal_range_pct(days)
    strength, er, direction = intraday_strength(done, prev_close, rng)
    vols = [c[5] for c in candles[-21:-1]] or [1]
    vol_ratio = candles[-1][5] / (sum(vols) / len(vols) or 1)

    choppy = er < CHOP_ER or strength == 0
    score = 0.0
    if not choppy:
        oi_pts = 0.0
        if oi_change_pct is not None and oi_change_pct > 0:   # fresh positions behind the move
            oi_pts = min(oi_change_pct / 10.0, 1.0) * 10
        score = round(min(100.0, strength * 0.9 + oi_pts), 1)
    if direction == 0:
        direction = 1 if pchg > 0 else -1 if pchg < 0 else 0

    path = [round((c[4] - prev_close) / prev_close * 100, 3) if prev_close else 0 for c in today]
    pv = sum((c[2] + c[3] + c[4]) / 3 * c[5] for c in today)
    vv = sum(c[5] for c in today)
    vwap = pv / vv if vv else price
    if oi_change_pct is None:
        buildup = None
    elif pchg >= 0:
        buildup = "Long build-up" if oi_change_pct >= 0 else "Short covering"
    else:
        buildup = "Short build-up" if oi_change_pct >= 0 else "Long unwinding"

    event_risk = pchg < 0 and abs(pchg) >= max(EVENT_RISK_MIN, EVENT_RISK_X * rng)

    # Board shows ONLY the backtested A+ rule (both sides). Grade B/C zones lost money in the backtest
    # and are no longer drawn; no "earlier setups" boxes either.
    setup, history, aplus_today = None, [], []
    if not event_risk:
        plans = []
        for d_ in (1, -1):
            ap = aplus_setup(candles, d_, now_ts)
            if ap:
                plans.append(ap)
            for t in aplus_trades(candles, d_, now_ts):
                aplus_today.append({k: (round(v, 2) if isinstance(v, float) else v) for k, v in t.items()
                                    if k not in ("k", "near")})
        if plans:
            # an open (confirmed) trade first, the board's own side first, then the newest
            plans.sort(key=lambda p: (p["status"] == "confirmed", p["side"] == direction, p["t_entry"] or 0))
            setup = plans[-1]
            setup["dist_pct"] = round((price - setup["entry"]) / price * 100, 2) if price else 0

    rr = setup["rr"] if setup else None
    side_ok = (direction > 0 and price >= vwap) or (direction < 0 and price <= vwap)
    if setup and setup["status"] == "confirmed":
        gate = "A+ setup"                               # the only rule the board signals
    elif setup:
        gate = "A+ " + setup["status"]                  # today's A+ already finished: target hit / stopped / time exit
    elif choppy:
        gate = "choppy · no signal"
    else:
        gate = "no A+ setup"

    return {
        "price": round(price, 2),
        "prev_close": round(prev_close, 2) if prev_close else None,
        "path": path,
        "path_t": [_ts(c[0]) for c in today],
        "vwap": round(vwap, 2),
        "ema9": round(ema_f[-1], 2), "ema15": round(ema_s[-1], 2),
        "ema_trend": 1 if ema_f[-1] > ema_s[-1] else -1,
        "vs_vwap_pct": round((price - vwap) / vwap * 100, 2) if vwap else 0,
        "buildup": buildup,
        "rr": rr,
        "gate": gate,
        "pChange": round(pchg, 2),
        "score": score,
        "direction": direction,
        "choppy": choppy,
        "er": round(er, 3),
        "range_pct": round(rng, 2),
        "event_risk": event_risk,
        "vol_ratio": round(vol_ratio, 2),
        "oi_change_pct": None if oi_change_pct is None else round(oi_change_pct, 2),
        "day_open": round(today[0][1], 2),
        "day_high": round(max(c[2] for c in today), 2),
        "day_low": round(min(c[3] for c in today), 2),
        "support": None if sup is None else round(sup, 2),
        "resistance": None if res is None else round(res, 2),
        "setup": setup,
        "setups": history,
        "aplus_today": aplus_today,
        "liquidity": pools[-4:],
        "order_blocks": [
            {k: (round(v, 2) if isinstance(v, float) else v) for k, v in ob.items() if k != "index"}
            for ob in (live_obs[-3:] + [o for o in obs if o["mitigated"]][-2:])
        ],
    }


# ============================================================ data sources
INCLUDE_ALL_N500 = os.environ.get("OB_ALL_N500") == "1"   # off: F&O stocks only


def sample_universe():
    """F&O stocks (plus the whole Nifty 500 if OB_ALL_N500=1)."""
    return sorted(set(FNO_SAMPLE) | (set(NIFTY500) if INCLUDE_ALL_N500 else set()))


def sample_candles(symbol, n=LOOKBACK_DAYS * BARS_PER_DAY):
    rnd = random.Random(symbol)
    sec = random.Random("sector:" + SECTOR_OF.get(symbol, "Others"))
    sec_drift = sec.uniform(-0.0003, 0.0003)
    sec_shock = [sec.gauss(0, 1) for _ in range(n)]   # shared moves inside a sector
    price = rnd.uniform(150, 4500)
    drift = sec_drift + rnd.uniform(-0.00025, 0.00025)
    vol = rnd.uniform(0.0012, 0.0035)
    start = datetime.now(IST).replace(hour=9, minute=15, second=0, microsecond=0) - timedelta(days=LOOKBACK_DAYS)
    out = []
    t = start
    while t.weekday() >= 5:
        t += timedelta(days=1)
    for i in range(n):
        o = price
        c = o * (1 + drift + vol * (0.65 * sec_shock[i] + 0.75 * rnd.gauss(0, 1)))
        h = max(o, c) * (1 + abs(rnd.gauss(0, vol / 2)))
        l = min(o, c) * (1 - abs(rnd.gauss(0, vol / 2)))
        v = int(rnd.uniform(5e4, 3e5) * (1 + abs(c - o) / o * 80))
        out.append([t.isoformat(), round(o, 2), round(h, 2), round(l, 2), round(c, 2), v])
        price = c
        t += timedelta(minutes=INTERVAL_MIN)
        if t.hour * 60 + t.minute > 15 * 60 + 25:  # last bar starts 15:25
            t = (t + timedelta(days=1)).replace(hour=9, minute=15)
            while t.weekday() >= 5:
                t += timedelta(days=1)
    days = split_days(out)
    prev_close = days[-2][-1][4] if len(days) > 1 else out[0][1]
    oi = rnd.uniform(-8, 15)
    return out, prev_close, oi


class Kite:
    BASE = "https://api.kite.trade"

    def __init__(self, api_key, access_token):
        import requests  # only needed for the live source
        self.s = requests.Session()
        self.s.headers.update({
            "X-Kite-Version": "3",
            "Authorization": f"token {api_key}:{access_token}",
        })

    def _get(self, path, **params):
        for attempt in range(3):
            r = self.s.get(self.BASE + path, params=params, timeout=20)
            if r.status_code == 429:
                time.sleep(1 + attempt)
                continue
            r.raise_for_status()
            return r
        r.raise_for_status()

    def universe(self, extra=()):
        """Every F&O stock (with its nearest future) plus every symbol in `extra` (Nifty 500)."""
        fno = self.fno_universe()
        out = {u: {**v, "fno": True} for u, v in fno.items()}
        for sym in extra:
            if sym not in out and sym in self.nse_tok:
                out[sym] = {"nse_token": self.nse_tok[sym], "fno": False}
        return out

    def fno_universe(self):
        """Nearest-month stock futures -> {underlying: {nse_token, fut_token}}."""
        nfo = list(csv.DictReader(io.StringIO(self._get("/instruments/NFO").text)))
        nse = list(csv.DictReader(io.StringIO(self._get("/instruments/NSE").text)))
        nse_tok = {r["tradingsymbol"]: r["instrument_token"] for r in nse if r["segment"] == "NSE"}
        self.nse_tok = nse_tok
        futs = {}
        for r in nfo:
            if r["instrument_type"] != "FUT" or r["segment"] != "NFO-FUT":
                continue
            und = r["name"]
            if und not in nse_tok:   # skips index futures (NIFTY, BANKNIFTY...)
                continue
            if und not in futs or r["expiry"] < futs[und]["expiry"]:
                futs[und] = {"expiry": r["expiry"], "fut_token": r["instrument_token"],
                             "fut_symbol": r["tradingsymbol"]}
        return {u: {"nse_token": nse_tok[u], **f} for u, f in futs.items()}

    def quotes(self, keys):
        out = {}
        for i in range(0, len(keys), 450):          # 450 instruments per call
            data = self._get("/quote", i=keys[i:i + 450]).json()["data"]
            out.update(data)
        return out

    def _hist(self, token, interval, days, oi=False):
        to = datetime.now(IST)
        frm = to - timedelta(days=days)
        params = {"from": frm.strftime("%Y-%m-%d %H:%M:%S"), "to": to.strftime("%Y-%m-%d %H:%M:%S")}
        if oi:
            params["oi"] = 1
        r = self._get(f"/instruments/historical/{token}/{interval}", **params)
        time.sleep(0.35)  # historical API allows ~3 req/s
        return r.json()["data"]["candles"]

    def candles(self, token):
        # Kite sends "2026-12-07T09:15:00+0530"; older Pythons can't parse "+0530",
        # so turn it into unix seconds here.
        out = []
        for c in self._hist(token, INTERVAL, LOOKBACK_DAYS):
            out.append([_ts(_fix_tz(c[0])), c[1], c[2], c[3], c[4], c[5]])
        return out

    def prev_day_oi(self, fut_token):
        """Closing OI of the last completed session (daily candle with oi=1)."""
        today = datetime.now(IST).date()
        prev = [c for c in self._hist(fut_token, "day", 10, oi=True)
                if len(c) > 6 and _day_key(_ts(_fix_tz(c[0]))) < today]
        return prev[-1][6] if prev else None


def _fix_tz(t):
    if isinstance(t, str) and len(t) > 5 and t[-5] in "+-" and t[-4:].isdigit():
        return t[:-2] + ":" + t[-2:]
    return t


def _bucket(ts, minutes=INTERVAL_MIN):
    """Start (unix s) of the IST candle bucket that contains ts, anchored at 09:15."""
    d = datetime.fromtimestamp(ts, IST)
    open_ = d.replace(hour=9, minute=15, second=0, microsecond=0)
    k = max(0, int((d - open_).total_seconds() // (minutes * 60)))
    return int((open_ + timedelta(minutes=minutes * k)).timestamp())


def market_open(now=None):
    n = now or datetime.now(IST)
    m = n.hour * 60 + n.minute
    return n.weekday() < 5 and 9 * 60 + 15 <= m <= 15 * 60 + 30


class KiteFeed:
    """
    Live state for every F&O stock.
      bootstrap(): one time - universe, 5m history, previous-day futures OI
      refresh():   every few seconds - ONE /quote call for all stocks + futures,
                   folds LTP / volume / OI into the current 5m candle
      rows():      (symbol, candles, prev_close, oi_change_pct) for build()
    """

    def __init__(self, kite, debug=False):
        self.k, self.debug, self.state = kite, debug, {}

    def log(self, *a):
        if self.debug:
            print(*a, flush=True)

    def bootstrap(self):
        uni = self.k.universe(NIFTY500.keys() if INCLUDE_ALL_N500 else ())
        self.log(f"Stocks: {len(uni)} (F&O {sum(1 for v in uni.values() if v.get('fno'))}) - "
                 "loading history (takes a few minutes)...")
        for i, (sym, info) in enumerate(sorted(uni.items()), 1):
            try:
                c = self.k.candles(info["nse_token"])
                poi = self.k.prev_day_oi(info["fut_token"]) if info.get("fno") else None
            except Exception as e:  # one bad symbol shouldn't kill the run
                self.log(f"  skip {sym}: {e}")
                continue
            if len(c) > 40:
                self.state[sym] = {**info, "candles": c, "prev_oi": poi, "prev_close": None,
                                   "oi": None, "vol0": None}
            if i % 25 == 0:
                self.log(f"  {i}/{len(uni)}")
        self.refresh()
        return len(self.state)

    def refresh(self, now_ts=None):
        st = self.state
        keys = [f"NSE:{s}" for s in st] + [f"NFO:{v['fut_symbol']}" for v in st.values() if v.get("fut_symbol")]
        q = self.k.quotes(keys)
        now_ts = now_ts or int(time.time())
        live = market_open(datetime.fromtimestamp(now_ts, IST))
        b = _bucket(now_ts)
        for sym, v in st.items():
            eq = q.get(f"NSE:{sym}") or {}
            fut = (q.get(f"NFO:{v['fut_symbol']}") or {}) if v.get("fut_symbol") else {}
            v["prev_close"] = (eq.get("ohlc") or {}).get("close") or v["prev_close"]
            v["oi"] = fut.get("oi") or v["oi"]
            v["oi_lo"] = fut.get("oi_day_low")
            ltp, cum = eq.get("last_price"), eq.get("volume")
            if not ltp:
                continue
            c = v["candles"]
            last = c[-1]
            if live and b > last[0]:                     # a new candle starts
                c.append([b, ltp, ltp, ltp, ltp, 0])
                v["vol0"] = cum
                if len(c) > LOOKBACK_DAYS * BARS_PER_DAY + 5:
                    del c[0]
            else:                                         # update the running candle
                if v["vol0"] is None and cum is not None and _day_key(last[0]) == _day_key(now_ts):
                    v["vol0"] = cum - last[5]
                last[2], last[3], last[4] = max(last[2], ltp), min(last[3], ltp), ltp
            if cum is not None and v["vol0"] is not None:
                c[-1][5] = max(0, cum - v["vol0"])

    def bars(self):
        """The candle that is forming right now, per stock: {SYM: [t, o, h, l, c, v]}."""
        out = {}
        for sym, v in self.state.items():
            c = v["candles"][-1] if v["candles"] else None
            if c:
                out[sym.replace(".", "_")] = [_ts(c[0]), round(c[1], 2), round(c[2], 2), round(c[3], 2), round(c[4], 2), int(c[5])]
        return out

    def ticks(self):
        """{SYM: [price, pChange, oi_change_pct]} for the 2-second board ticks."""
        out = {}
        for sym, v in self.state.items():
            pc, c = v.get("prev_close"), v["candles"]
            if not pc or not c:
                continue
            price = c[-1][4]
            oi, poi = v.get("oi"), v.get("prev_oi")
            oi_chg = round((oi - poi) / poi * 100, 2) if oi and poi else None
            out[sym] = [round(price, 2), round((price - pc) / pc * 100, 2), oi_chg]
        return out

    def rows(self):
        for sym, v in self.state.items():
            if not v["prev_close"]:
                continue
            oi, poi = v["oi"], v["prev_oi"]
            if oi and poi:
                oi_chg = (oi - poi) / poi * 100
            elif oi and v.get("oi_lo"):                  # fallback if no previous-day OI
                oi_chg = (oi - v["oi_lo"]) / v["oi_lo"] * 100
            else:
                oi_chg = None
            yield sym, v["candles"], v["prev_close"], oi_chg, bool(v.get("fno", True))


def kite_from_env():
    key, tok = os.environ.get("KITE_API_KEY"), os.environ.get("KITE_ACCESS_TOKEN")
    if not key or not tok:
        sys.exit("KITE_API_KEY and KITE_ACCESS_TOKEN must be set for --source kite")
    return Kite(key, tok)


def load_kite(debug):
    feed = KiteFeed(kite_from_env(), debug)
    feed.bootstrap()
    yield from feed.rows()


def load_sample(debug):
    fno = set(FNO_SAMPLE)
    for sym in sample_universe():
        c, pc, oi = sample_candles(sym)
        yield sym, c, pc, (oi if sym in fno else None), sym in fno


# ============================================================ main
def _day_key(t):
    if isinstance(t, (int, float)):
        return datetime.fromtimestamp(t, IST).date()
    return datetime.fromisoformat(str(t).replace("Z", "+00:00")).astimezone(IST).date()


def _ts(t):
    if isinstance(t, (int, float)):
        return int(t)
    return int(datetime.fromisoformat(str(t).replace("Z", "+00:00")).timestamp())


_PREV_RANKS = {}      # (side, symbol) -> rank in the previous build, for rank-change markers
DEPTH_EDGES = [1, 2, 3, 4, 5]


def pick_side(order, stocks, label):
    """Top-3 picks per side: only open (confirmed) A+ trades on that side, max 2 per sector."""
    picks, per_sector = [], {}
    d = 1 if label == "BULLISH" else -1
    # Only open A+ trades on this side can be picked (the one rule that held up in the backtest)
    live_aplus = sorted((s for s, r in stocks.items() if r.get("fno", True)
                         and (r.get("setup") or {}).get("side") == d and r["setup"]["status"] == "confirmed"
                         and not r["event_risk"]), key=lambda s: -stocks[s]["score"])
    order = live_aplus + [s for s in order if s not in live_aplus]
    for i, s in enumerate(order):
        r = stocks[s]
        sec = r["sector"]
        if r["event_risk"]:
            r["rule"] = "NOT PICKED · event risk"
            continue
        if len(picks) >= PICKS_PER_SIDE:
            r["rule"] = "NOT PICKED · outside top 3"
            continue
        if not r["setup"]:
            r["rule"] = "NOT PICKED · no A+ setup"
            continue
        if r["setup"]["side"] != d:
            r["rule"] = "NOT PICKED · A+ is on the other side"
            continue
        if r["setup"]["status"] != "confirmed":
            r["rule"] = "NOT PICKED · today's A+ already played out"
            continue
        if per_sector.get(sec, 0) >= SECTOR_CAP:
            r["rule"] = "NOT PICKED · sector cap"
            continue
        picks.append(s)
        per_sector[sec] = per_sector.get(sec, 0) + 1
        r["pick"] = len(picks)
        r["rule"] = f"PICK · {label} #{len(picks)} · A+"
    return picks


def build(rows, now_ts=None):
    stocks, hist = {}, {}
    for row in rows:
        sym, candles, prev_close, oi_chg = row[:4]
        fno = row[4] if len(row) > 4 else True
        r = score_stock(candles, prev_close, oi_chg, now_ts)
        r["sector"] = SECTOR_OF.get(sym, "Others")
        r["fno"] = fno
        # compact: [unix_seconds, o, h, l, c, v]
        def compact(cs):
            return [[_ts(c[0]), round(c[1], 2), round(c[2], 2), round(c[3], 2), round(c[4], 2), int(c[5])] for c in cs]
        days = split_days(candles)
        r["candles"] = compact(days[-1][-CANDLES_OUT:]) if days else []
        hist[sym] = [x for d in days[-1 - HIST_DAYS:-1] for x in compact(d)]
        for ob in r["order_blocks"]:
            ob["time"] = _ts(ob["time"])
        r["pick"] = None
        r["rule"] = None
        stocks[sym] = r

    ranked = sorted(stocks.items(), key=lambda kv: kv[1]["score"], reverse=True)
    # the Liquidity Board is F&O only (it leans on futures OI); every stock still
    # shows in the flow, funnel and sectors
    bull = [s for s, r in ranked if r["fno"] and r["direction"] > 0 and r["score"] > 0][:BOARD_SIZE]
    bear = [s for s, r in ranked if r["fno"] and r["direction"] < 0 and r["score"] > 0][:BOARD_SIZE]

    # percentile on one signed scale: strongest bullish ~p100, strongest bearish ~p0
    signed = sorted((r["score"] * (r["direction"] or 0), s) for s, r in stocks.items())
    N = len(signed)
    for idx, (_, s) in enumerate(signed):
        stocks[s]["pct"] = round(100 * idx / (N - 1), 1) if N > 1 else 50.0
    side_n = {1: sum(1 for r in stocks.values() if r["direction"] > 0),
              -1: sum(1 for r in stocks.values() if r["direction"] < 0)}
    for s, r in stocks.items():
        r["side_n"] = side_n.get(r["direction"], 0)

    global _PREV_RANKS
    now_ranks = {}
    for side, order in (("bull", bull), ("bear", bear)):
        for i, s in enumerate(order):
            rank = i + 1
            stocks[s]["rank"] = rank
            prev = _PREV_RANKS.get((side, s))
            stocks[s]["rank_delta"] = None if prev is None else prev - rank
            stocks[s]["new_top10"] = rank <= 10 and (prev is None or prev > 10) and bool(_PREV_RANKS)
            now_ranks[(side, s)] = rank
    _PREV_RANKS = now_ranks

    picks = {"bullish": pick_side(bull, stocks, "BULLISH"), "bearish": pick_side(bear, stocks, "BEARISH")}
    for s in bull + bear:
        stocks[s]["contender"] = True

    session_t = []
    for r in stocks.values():
        if len(r["path_t"]) > len(session_t):
            session_t = r["path_t"]
    for r in stocks.values():
        del r["path_t"]

    # market line: average % path across all stocks, aligned on the longest session
    L = max((len(r["path"]) for r in stocks.values()), default=0)
    mkt = []
    for k in range(L):
        vals = [r["path"][k] for r in stocks.values() if len(r["path"]) > k]
        mkt.append(round(sum(vals) / len(vals), 3) if vals else 0)

    groups = {}
    for s, r in stocks.items():
        groups.setdefault(r["sector"], []).append(s)
    sector_rows = []
    for name, members in groups.items():
        members.sort(key=lambda m: stocks[m]["pChange"], reverse=True)
        chg = [stocks[m]["pChange"] for m in members]
        path = []
        for k in range(L):
            vals = [stocks[m]["path"][k] for m in members if len(stocks[m]["path"]) > k]
            path.append(round(sum(vals) / len(vals), 3) if vals else 0)
        lead = members[0] if chg and chg[0] > 0 else None
        lag = members[-1] if chg and chg[-1] < 0 else None
        sector_rows.append({
            "name": name,
            "avg": round(sum(chg) / len(chg), 2),
            "count": len(members),
            "adv": sum(1 for c in chg if c > 0),
            "dec": sum(1 for c in chg if c < 0),
            "path": path,
            "top": lead,
            "bottom": lag,
            "stocks": members,          # sorted best -> worst
        })
    sector_rows.sort(key=lambda x: x["avg"], reverse=True)
    named = [x for x in sector_rows if x["name"] != "Others"] or sector_rows

    # market depth: how many stocks sit in each 1% bucket, up and down
    up, dn = [0] * (len(DEPTH_EDGES) + 1), [0] * (len(DEPTH_EDGES) + 1)
    for r in stocks.values():
        v = r["pChange"]
        b = sum(1 for e in DEPTH_EDGES if abs(v) >= e)
        if v > 0:
            up[b] += 1
        elif v < 0:
            dn[b] += 1

    return {
        "fno_count": sum(1 for r in stocks.values() if r["fno"]),
        "bull_count": sum(1 for r in stocks.values() if r["pChange"] > 0),
        "bear_count": sum(1 for r in stocks.values() if r["pChange"] < 0),
        "choppy_count": sum(1 for r in stocks.values() if r["choppy"]),
        "board": {"bullish": bull, "bearish": bear},
        "picks": picks,
        "leading": {"name": named[0]["name"], "avg": named[0]["avg"]} if named else None,
        "lagging": {"name": named[-1]["name"], "avg": named[-1]["avg"]} if named else None,
        "depth": {"edges": DEPTH_EDGES, "up": up, "down": dn},
        "sectors": sector_rows,
        "market_path": mkt,
        "session_t": session_t,
        "stocks": stocks,
        "_hist": hist,              # previous sessions; written / pushed separately
    }


def hist_file(out):
    out = Path(out)
    return out.with_name(out.stem + ".hist" + out.suffix)


def write_payload(rows, source, out, now_ts=None):
    payload = build(rows, now_ts)
    if not payload["stocks"]:
        sys.exit("No stocks came back - check the Kite token / historical-data access.")
    payload = {
        "updated": datetime.now(timezone.utc).isoformat(),
        "source": source,
        "is_sample": source == "sample",
        "interval": INTERVAL,
        **payload,
    }
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    hist = payload.pop("_hist", {})
    for path, body in ((out, payload), (hist_file(out), {"updated": payload["updated"], "hist": hist})):
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(body, separators=(",", ":")))
        os.replace(tmp, path)       # atomic: the page never reads a half-written file
    payload["_hist"] = hist
    return payload


class FirebasePush:
    """
    Pushes the live board to Firebase Realtime Database so the private,
    family-only page on the website can show it.
      /ob/summary   gzip+base64 JSON of the board WITHOUT candles (~50 KB, every update)
      /ob/candles   {SYMBOL: [[t,o,h,l,c,v], ...]} (every CANDLE_PUSH_S seconds)
    The laptop signs in as a "writer" e-mail/password user; database rules
    (see scripts/run_kite.py --rules) let only that user write and only the
    family e-mails read.
    """
    CANDLE_PUSH_S = 120

    def __init__(self, api_key, db_url, email, password):
        import requests
        self.r = requests.Session()
        self.api_key, self.db = api_key, db_url.rstrip("/")
        self.email, self.password = email, password
        self.id_token, self.refresh_token, self.expires = None, None, 0
        self.last_candles = 0

    @classmethod
    def from_env(cls):
        need = ["FIREBASE_API_KEY", "FIREBASE_DB_URL", "FIREBASE_WRITER_EMAIL", "FIREBASE_WRITER_PASSWORD"]
        if not all(os.environ.get(k) for k in need):
            return None
        return cls(*(os.environ[k] for k in need))

    def _auth(self):
        if self.id_token and time.time() < self.expires - 120:
            return self.id_token
        if self.refresh_token:
            r = self.r.post(f"https://securetoken.googleapis.com/v1/token?key={self.api_key}",
                            data={"grant_type": "refresh_token", "refresh_token": self.refresh_token}, timeout=20)
            if r.ok:
                j = r.json()
                self.id_token, self.refresh_token = j["id_token"], j["refresh_token"]
                self.expires = time.time() + int(j.get("expires_in", 3600))
                return self.id_token
        r = self.r.post("https://identitytoolkit.googleapis.com/v1/accounts:signInWithPassword"
                        f"?key={self.api_key}",
                        json={"email": self.email, "password": self.password, "returnSecureToken": True},
                        timeout=20)
        if not r.ok:
            raise RuntimeError(f"Firebase writer login failed: {r.text[:200]}")
        j = r.json()
        self.id_token, self.refresh_token = j["idToken"], j["refreshToken"]
        self.expires = time.time() + int(j.get("expiresIn", 3600))
        return self.id_token

    def push_ticks(self, ticks):
        """ticks: {SYM: [price, pChange, oi_change_pct]} -> /ob/ticks (members) and an
        anonymous /preview_ticks {id: scaled %} for the public preview."""
        tok = self._auth()
        stamp = datetime.now(timezone.utc).isoformat()
        r = self.r.put(f"{self.db}/ob/ticks.json", params={"auth": tok},
                       data=json.dumps({"u": stamp, "t": ticks}, separators=(",", ":")), timeout=15)
        r.raise_for_status()
        ids = getattr(self, "_ids", None)
        if ids:
            pv = {ids[k]: round(v[1] * self._scale, 2) for k, v in ticks.items() if k in ids}
            r = self.r.put(f"{self.db}/preview_ticks.json", params={"auth": tok},
                           data=json.dumps({"u": stamp, "t": pv}, separators=(",", ":")), timeout=15)
            r.raise_for_status()

    def get(self, path):
        r = self.r.get(f"{self.db}/{path}.json", params={"auth": self._auth()}, timeout=20)
        r.raise_for_status()
        return r.json()

    def put(self, path, value):
        r = self.r.put(f"{self.db}/{path}.json", params={"auth": self._auth()},
                       data=json.dumps(value), timeout=20)
        r.raise_for_status()

    def seed_allowed(self, emails):
        """Approve these e-mails (family/admin) so they never have to request access."""
        keys = {e.strip().lower().replace(".", ","): True for e in emails if e.strip()}
        if keys:
            r = self.r.patch(f"{self.db}/allowed.json", params={"auth": self._auth()},
                             data=json.dumps(keys), timeout=20)
            r.raise_for_status()

    _salt = None
    _scale = None

    def preview(self, payload):
        """
        Anonymous live board for public visitors: real movement, no identities.
        Names -> shuffled ids, no prices, % paths multiplied by a random factor
        (picked once per run) so exact figures can't be read back.
        """
        import random as _r
        if self._salt is None:
            self._salt = _r.random()
            self._scale = _r.uniform(0.7, 1.3)
        syms = sorted(payload["stocks"], key=lambda k: hashlib.sha256(f"{self._salt}{k}".encode()).hexdigest())
        ids = {k: f"X{i:03d}" for i, k in enumerate(syms)}
        self._ids = ids
        sc = self._scale

        def scaled(xs):
            return [round(x * sc, 2) for x in xs]
        stocks = {}
        for k, v in payload["stocks"].items():
            stocks[ids[k]] = {
                "sector": v["sector"], "path": scaled(v["path"]), "pChange": round(v["pChange"] * sc, 2),
                "fno": v.get("fno", True),
                "direction": v["direction"], "choppy": v["choppy"], "score": round(v["score"] / 5) * 5,
                "rank": v.get("rank"), "buildup": v.get("buildup"), "gate": v["gate"],
                "rank_delta": v.get("rank_delta"), "new_top10": v.get("new_top10"), "pick": v.get("pick"),
                "contender": v.get("contender"), "event_risk": v.get("event_risk"), "pct": v.get("pct"),
                "side_n": v.get("side_n"), "rule": (v.get("rule") or "").split(" #")[0] or None,
                "setup": None, "setups": [],
                "vs_vwap_pct": 1 if v["vs_vwap_pct"] >= 0 else -1,
                "price": None, "vwap": None, "support": None, "resistance": None, "rr": None,
                "oi_change_pct": None, "order_blocks": [], "liquidity": [],
            }
        return {
            "updated": payload["updated"], "source": "preview", "is_sample": False, "is_preview": True,
            "interval": payload.get("interval"),
            "bull_count": payload["bull_count"], "bear_count": payload["bear_count"],
            "choppy_count": payload["choppy_count"],
            "board": {"bullish": [ids[k] for k in payload["board"]["bullish"]],
                      "bearish": [ids[k] for k in payload["board"]["bearish"]]},
            "picks": {side: [ids[k] for k in v] for side, v in payload.get("picks", {}).items()},
            "leading": payload.get("leading"), "lagging": payload.get("lagging"),
            "depth": payload.get("depth"),
            "sectors": [{"name": x["name"], "count": x["count"], "adv": x["adv"], "dec": x["dec"],
                         "avg": round(x["avg"] * sc, 2), "path": scaled(x["path"]),
                         "top": None, "bottom": None,
                         "stocks": [ids[k] for k in x["stocks"]]} for x in payload["sectors"]],
            "market_path": scaled(payload.get("market_path", [])),
            "session_t": payload.get("session_t", []),
            "stocks": stocks,
        }

    @staticmethod
    def pack(payload):
        import base64
        import gzip
        slim = dict(payload)
        slim.pop("_hist", None)
        # candles, liquidity and (except for board stocks) order blocks are fetched only when someone opens that stock
        slim["stocks"] = {k: {kk: vv for kk, vv in v.items()
                              if kk not in ("candles", "liquidity", "aplus_today") and (kk != "order_blocks" or v.get("rank"))}
                          for k, v in payload["stocks"].items()}
        raw = json.dumps(slim, separators=(",", ":")).encode()
        return base64.b64encode(gzip.compress(raw, 6)).decode()

    hist_day = None
    _score_sent = None

    @staticmethod
    def scorecard_entries(payload):
        """Today's A+ trades from every stock -> {key: entry} for /scorecard/live/<day> (admin-only path).
        Keys never change, so a trade that was logged once stays logged (patched, never deleted)."""
        out = {}
        for sym, v in payload["stocks"].items():
            for t in v.get("aplus_today") or []:
                side = "L" if t["side"] > 0 else "S"
                key = f"{sym.replace('.', '_')}_{side}_{t['t_entry']}"
                out[key] = {
                    "sym": sym, "sector": v.get("sector"), "side": "LONG" if t["side"] > 0 else "SHORT",
                    "day": t["day"], "t_ob": t["t"], "t_entry": t["t_entry"], "t_exit": t.get("t_exit"),
                    "zone_lo": t["bottom"], "zone_hi": t["top"], "entry": t["entry"], "stop": t["stop"],
                    "target": t["target"], "exit": t.get("exit"), "last": t.get("last"), "status": t["status"],
                    "vol_x": t.get("vol_x"), "r": t.get("r"), "r_net": t.get("r_net"), "pct_net": t.get("pct_net"),
                }
        return out

    def push_scorecard(self, payload):
        entries = self.scorecard_entries(payload)
        if not entries or entries == self._score_sent:
            return
        by_day = {}
        for k, e in entries.items():
            by_day.setdefault(e["day"], {})[k] = e
        for day, body in by_day.items():
            r = self.r.patch(f"{self.db}/scorecard/live/{day}.json", params={"auth": self._auth()},
                             data=json.dumps(body, separators=(",", ":")), timeout=20)
            r.raise_for_status()
        self._score_sent = entries

    def push_bars(self, bars):
        """Forming candle of every stock. The page listens to one stock's child only."""
        r = self.r.put(f"{self.db}/ob/bars.json", params={"auth": self._auth()},
                       data=json.dumps(bars, separators=(",", ":")), timeout=20)
        r.raise_for_status()

    def push(self, payload, force_candles=False):
        tok = self._auth()
        hist = payload.get("_hist") or {}
        day = datetime.now(IST).date()
        if hist and self.hist_day != day:            # previous sessions: once per day is enough
            body = {k.replace(".", "_"): v for k, v in hist.items()}
            r = self.r.put(f"{self.db}/ob/hist.json", params={"auth": tok},
                           data=json.dumps(body, separators=(",", ":")), timeout=120)
            r.raise_for_status()
            self.hist_day = day
        r = self.r.put(f"{self.db}/ob/summary.json", params={"auth": tok},
                       data=json.dumps(self.pack(payload)), timeout=30)
        r.raise_for_status()
        r = self.r.put(f"{self.db}/preview.json", params={"auth": tok},
                       data=json.dumps(self.pack(self.preview(payload))), timeout=30)
        r.raise_for_status()
        try:
            self.push_scorecard(payload)              # live A+ scorecard (never blocks the board)
        except Exception as e:
            print("scorecard push failed:", e, file=sys.stderr)
        if force_candles or time.time() - self.last_candles > self.CANDLE_PUSH_S:
            detail = {k.replace(".", "_"): {"c": v["candles"], "ob": v.get("order_blocks", []),
                                             "lq": v.get("liquidity", [])}
                      for k, v in payload["stocks"].items()}
            r = self.r.put(f"{self.db}/ob/detail.json", params={"auth": tok},
                           data=json.dumps(detail, separators=(",", ":")), timeout=90)
            r.raise_for_status()
            self.last_candles = time.time()


def run_live(out, every=30, debug=False, tick=None):
    """
    Bootstrap once, then until the market closes:
      every `tick` s  (default 2): one Kite /quote call for every stock -> price/%/OI ticks
      every `every` s (default 30): full rebuild (order blocks, scores, board, sectors)
    """
    tick = tick or float(os.environ.get("TICK_EVERY") or 2)
    feed = KiteFeed(kite_from_env(), debug=True)
    fb = FirebasePush.from_env()
    n = feed.bootstrap()
    p = write_payload(feed.rows(), "kite", out, time.time())
    if fb:
        fb.seed_allowed((os.environ.get("FAMILY_EMAILS", "") + "," + os.environ.get("ADMIN_EMAILS", "")).split(","))
        fb.push(p, force_candles=True)
        print("Website live view connected via Firebase (approved members only).", flush=True)
    else:
        print("Firebase not configured - live data only on this machine.", flush=True)
    print(f"LIVE: {n} stocks. Prices every {tick:g}s, full board every {every}s. Ctrl+C to stop.", flush=True)
    closed_written = False
    next_full = time.time() + every
    while True:
        now = datetime.now(IST)
        if now.weekday() >= 5 or now.hour * 60 + now.minute > 15 * 60 + 35:
            if not closed_written:
                feed.refresh(); p = write_payload(feed.rows(), "kite", out, time.time())
                if fb:
                    try:
                        fb.push(p, force_candles=True)
                    except Exception as e:
                        print(f"Firebase push failed: {e}")
                print("Market closed - final board saved. Bye!")
            return
        t0 = time.time()
        try:
            feed.refresh()
            if t0 >= next_full:                      # full board: scores, zones, picks
                next_full = t0 + every
                p = write_payload(feed.rows(), "kite", out, time.time())
                if fb:
                    fb.push(p)
                    fb.push_bars(feed.bars())
                    fb.push_ticks(feed.ticks())
                b = p["board"]
                print(f"{now:%H:%M:%S}  ▲{p['bull_count']} ▼{p['bear_count']}  "
                      f"top bull {', '.join(b['bullish'][:3])} | top bear {', '.join(b['bearish'][:3])}", flush=True)
            elif fb:                                 # in between: prices every tick + the forming candles
                fb.push_ticks(feed.ticks())
                fb.push_bars(feed.bars())
        except KeyboardInterrupt:
            raise
        except Exception as e:      # network blip / rate limit: keep going
            print(f"{now:%H:%M:%S}  update failed ({e}) - retrying", flush=True)
        time.sleep(max(1.0, min(tick if fb else every, max(1.0, next_full - time.time())) - (time.time() - t0)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["kite", "sample"], default="sample")
    ap.add_argument("--out", default=str(OUT_FILE))
    ap.add_argument("--live", action="store_true", help="kite only: keep updating until market close")
    ap.add_argument("--every", type=int, default=20, help="seconds between live updates")
    ap.add_argument("--debug", action="store_true")
    a = ap.parse_args()

    if a.live:
        if a.source != "kite":
            sys.exit("--live needs --source kite")
        try:
            run_live(a.out, a.every, a.debug)
        except KeyboardInterrupt:
            print("\nStopped.")
        return
    rows = load_kite(a.debug) if a.source == "kite" else load_sample(a.debug)
    p = write_payload(rows, a.source, a.out)
    print(f"wrote {a.out}: {len(p['stocks'])} stocks, "
          f"{len(p['board']['bullish'])} bull / {len(p['board']['bearish'])} bear on board")


if __name__ == "__main__":
    main()
