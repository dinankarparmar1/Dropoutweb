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
INTERVAL = "15minute"     # candle size used for detection
LOOKBACK_DAYS = 10        # history pulled per stock
CANDLES_OUT = 50          # candles shipped to the page per stock
ATR_LEN = 14
IMPULSE_BARS = 3          # bars after the OB candle that must show displacement
IMPULSE_ATR = 1.5         # displacement must exceed this many ATRs
PIVOT_LEN = 3             # bars each side for a swing high/low
EQUAL_TOL = 0.0015        # 0.15% = "equal" highs/lows for liquidity pools
CHOP_LEN = 20
CHOP_ER = 0.20            # efficiency ratio below this = choppy -> score 0
SIGNAL_CUT = 55           # score needed (plus right side of VWAP) for a 'signal' gate
BOARD_SIZE = 20           # per side (20 bull + 20 bear on the board)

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


# ============================================================ scoring
def score_stock(candles, prev_close, oi_change_pct=None):
    closes = [c[4] for c in candles]
    price = closes[-1]
    atrs = atr(candles)
    obs = find_order_blocks(candles, atrs)
    live_obs = [o for o in obs if not o["mitigated"]]
    highs, lows = pivots(candles)
    sup, res = support_resistance(price, highs, lows)
    pools = liquidity_pools(price, highs, lows)
    er = efficiency_ratio(closes)
    pchg = (price - prev_close) / prev_close * 100 if prev_close else 0.0

    e9, e21 = ema(closes, 9)[-1], ema(closes, 21)[-1]
    vols = [c[5] for c in candles[-21:-1]] or [1]
    vol_ratio = candles[-1][5] / (sum(vols) / len(vols) or 1)

    choppy = er < CHOP_ER
    direction = 0
    score = 0.0
    if not choppy:
        # momentum (0-35)
        mom = min(abs(pchg) / 3.0, 1.0) * 35
        # trend alignment (0-20)
        trend_up, trend_dn = e9 > e21 and price > e9, e9 < e21 and price < e9
        trend = 20 if (trend_up or trend_dn) else 0
        direction = 1 if pchg > 0 else -1 if pchg < 0 else 0
        if trend_up and direction < 0 or trend_dn and direction > 0:
            trend = 0
        # OI build-up (0-20): long build-up (price up + OI up) / short build-up
        oi_pts = 0
        if oi_change_pct is not None and oi_change_pct > 0:
            oi_pts = min(oi_change_pct / 10.0, 1.0) * 20
        # volume (0-10)
        vol_pts = min(max(vol_ratio - 1, 0) / 2.0, 1.0) * 10
        # order-block reaction (0-15): price sitting on/just off a live OB in trade direction
        a = atrs[-1] or 1e-9
        ob_pts = 0
        for ob in live_obs:
            if direction > 0 and ob["type"] == "bull" and ob["bottom"] <= price <= ob["top"] + 1.5 * a:
                ob_pts = 15
            if direction < 0 and ob["type"] == "bear" and ob["bottom"] - 1.5 * a <= price <= ob["top"]:
                ob_pts = 15
        score = round((mom + trend + oi_pts + vol_pts + ob_pts) * min(er / 0.5, 1.0), 1)

    # today's session: % path from previous close, VWAP, OI build-up, R:R, gate
    day = _day_key(candles[-1][0])
    today = [c for c in candles if _day_key(c[0]) == day] or candles[-1:]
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
    # R:R = distance to target / distance to stop. Stop = nearest S (long) or R (short);
    # target = the opposite level, or 2 ATR when price is already beyond every swing.
    a2 = 2 * (atrs[-1] or 0)
    rr = None
    if direction > 0 and sup is not None and price > sup:
        tgt = res if res is not None else price + a2
        rr = (tgt - price) / (price - sup)
    elif direction < 0 and res is not None and res > price:
        tgt = sup if sup is not None else price - a2
        rr = (price - tgt) / (res - price)
    side_ok = (direction > 0 and price >= vwap) or (direction < 0 and price <= vwap)
    if choppy:
        gate = "choppy · no signal"
    elif score >= SIGNAL_CUT and side_ok:
        gate = "signal"
    else:
        gate = ("above" if price >= vwap else "below") + " cut · no signal"

    return {
        "price": round(price, 2),
        "path": path,
        "path_t": [_ts(c[0]) for c in today],
        "vwap": round(vwap, 2),
        "vs_vwap_pct": round((price - vwap) / vwap * 100, 2) if vwap else 0,
        "buildup": buildup,
        "rr": None if rr is None else round(rr, 2),
        "gate": gate,
        "pChange": round(pchg, 2),
        "score": score,
        "direction": direction,
        "choppy": choppy,
        "er": round(er, 3),
        "vol_ratio": round(vol_ratio, 2),
        "oi_change_pct": None if oi_change_pct is None else round(oi_change_pct, 2),
        "support": None if sup is None else round(sup, 2),
        "resistance": None if res is None else round(res, 2),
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


def sample_candles(symbol, n=LOOKBACK_DAYS * 25):
    rnd = random.Random(symbol)
    sec = random.Random("sector:" + SECTOR_OF.get(symbol, "Others"))
    sec_drift = sec.uniform(-0.0009, 0.0009)
    sec_shock = [sec.gauss(0, 1) for _ in range(n)]   # shared moves inside a sector
    price = rnd.uniform(150, 4500)
    drift = sec_drift + rnd.uniform(-0.0007, 0.0007)
    vol = rnd.uniform(0.002, 0.006)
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
        t += timedelta(minutes=15)
        if t.hour * 60 + t.minute > 15 * 60 + 15:  # last bar starts 15:15
            t = (t + timedelta(days=1)).replace(hour=9, minute=15)
            while t.weekday() >= 5:
                t += timedelta(days=1)
    prev_close = out[-26][4]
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


def _bucket(ts, minutes=15):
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
      bootstrap(): one time - universe, 15m history, previous-day futures OI
      refresh():   every few seconds - ONE /quote call for all stocks + futures,
                   folds LTP / volume / OI into the current 15m candle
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
            if live and b > last[0]:                     # a new 15m candle starts
                c.append([b, ltp, ltp, ltp, ltp, 0])
                v["vol0"] = cum
                if len(c) > LOOKBACK_DAYS * 25 + 5:
                    del c[0]
            else:                                         # update the running candle
                if v["vol0"] is None and cum is not None and _day_key(last[0]) == _day_key(now_ts):
                    v["vol0"] = cum - last[5]
                last[2], last[3], last[4] = max(last[2], ltp), min(last[3], ltp), ltp
            if cum is not None and v["vol0"] is not None:
                c[-1][5] = max(0, cum - v["vol0"])

    def ticks(self):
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


def build(rows):
    stocks = {}
    for row in rows:
        sym, candles, prev_close, oi_chg = row[:4]
        fno = row[4] if len(row) > 4 else True
        r = score_stock(candles, prev_close, oi_chg)
        r["sector"] = SECTOR_OF.get(sym, "Others")
        r["fno"] = fno
        # compact: [unix_seconds, o, h, l, c, v]
        r["candles"] = [[_ts(c[0]), round(c[1], 2), round(c[2], 2), round(c[3], 2), round(c[4], 2), int(c[5])]
                        for c in candles[-CANDLES_OUT:]]
        for ob in r["order_blocks"]:
            ob["time"] = _ts(ob["time"])
        stocks[sym] = r

    ranked = sorted(stocks.items(), key=lambda kv: kv[1]["score"], reverse=True)
    # the Liquidity Board is F&O only (it leans on futures OI); every stock still
    # shows in the flow, funnel and sectors
    bull = [s for s, r in ranked if r["fno"] and r["direction"] > 0 and r["score"] > 0][:BOARD_SIZE]
    bear = [s for s, r in ranked if r["fno"] and r["direction"] < 0 and r["score"] > 0][:BOARD_SIZE]

    for i, s in enumerate(bull):
        stocks[s]["rank"] = i + 1
    for i, s in enumerate(bear):
        stocks[s]["rank"] = i + 1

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
        sector_rows.append({
            "name": name,
            "avg": round(sum(chg) / len(chg), 2),
            "count": len(members),
            "adv": sum(1 for c in chg if c > 0),
            "dec": sum(1 for c in chg if c < 0),
            "path": path,
            "stocks": members,          # sorted best -> worst
        })
    sector_rows.sort(key=lambda x: x["avg"], reverse=True)

    return {
        "fno_count": sum(1 for r in stocks.values() if r["fno"]),
        "bull_count": sum(1 for r in stocks.values() if r["pChange"] > 0),
        "bear_count": sum(1 for r in stocks.values() if r["pChange"] < 0),
        "choppy_count": sum(1 for r in stocks.values() if r["choppy"]),
        "board": {"bullish": bull, "bearish": bear},
        "sectors": sector_rows,
        "market_path": mkt,
        "session_t": session_t,
        "stocks": stocks,
    }


def write_payload(rows, source, out):
    payload = build(rows)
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
    tmp = out.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, separators=(",", ":")))
    os.replace(tmp, out)            # atomic: the page never reads a half-written file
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
            "sectors": [{"name": x["name"], "count": x["count"], "adv": x["adv"], "dec": x["dec"],
                         "avg": round(x["avg"] * sc, 2), "path": scaled(x["path"]),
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
        # candles, liquidity and (except for board stocks) order blocks live in
        # /ob/detail/<SYM> and are fetched only when someone opens that stock
        slim["stocks"] = {k: {kk: vv for kk, vv in v.items()
                              if kk not in ("candles", "liquidity") and (kk != "order_blocks" or v.get("rank"))}
                          for k, v in payload["stocks"].items()}
        raw = json.dumps(slim, separators=(",", ":")).encode()
        return base64.b64encode(gzip.compress(raw, 6)).decode()

    def push(self, payload, force_candles=False):
        tok = self._auth()
        r = self.r.put(f"{self.db}/ob/summary.json", params={"auth": tok},
                       data=json.dumps(self.pack(payload)), timeout=30)
        r.raise_for_status()
        r = self.r.put(f"{self.db}/preview.json", params={"auth": tok},
                       data=json.dumps(self.pack(self.preview(payload))), timeout=30)
        r.raise_for_status()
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
    p = write_payload(feed.rows(), "kite", out)
    if fb:
        fb.seed_allowed((os.environ.get("FAMILY_EMAILS", "") + "," + os.environ.get("ADMIN_EMAILS", "")).split(","))
        fb.push(p, force_candles=True)
        print("Website live view connected via Firebase (approved members only).", flush=True)
    else:
        print("Firebase not configured - live data only on this machine.", flush=True)
    print(f"LIVE: {n} stocks. Prices every {tick:g}s, full board every {every}s. Ctrl+C to stop.", flush=True)
    next_full = time.time() + every
    while True:
        now = datetime.now(IST)
        if now.weekday() >= 5 or now.hour * 60 + now.minute > 15 * 60 + 35:
            feed.refresh(); p = write_payload(feed.rows(), "kite", out)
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
            if t0 >= next_full:
                p = write_payload(feed.rows(), "kite", out)
                if fb:
                    fb.push(p)
                next_full = t0 + every
                b = p["board"]
                print(f"{now:%H:%M:%S}  ▲{p['bull_count']} ▼{p['bear_count']}  "
                      f"top bull {', '.join(b['bullish'][:3])} | top bear {', '.join(b['bearish'][:3])}", flush=True)
            elif fb:
                fb.push_ticks(feed.ticks())
        except KeyboardInterrupt:
            raise
        except Exception as e:      # network blip / rate limit: keep going
            print(f"{now:%H:%M:%S}  update failed ({e}) - retrying", flush=True)
        time.sleep(max(1.0, tick - (time.time() - t0)))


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
