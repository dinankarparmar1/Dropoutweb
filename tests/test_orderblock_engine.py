import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import orderblock_engine as ob  # noqa: E402


def bar(t, o, h, l, c, v=1000):
    return [t, o, h, l, c, v]


def flat(n, price=100.0, start=0):
    return [bar(start + i, price, price + 0.2, price - 0.2, price) for i in range(n)]


def test_bullish_order_block_detected_and_live():
    candles = flat(20)
    candles.append(bar(20, 100.0, 100.3, 99.0, 99.2))          # bearish candle = OB
    candles += [bar(21, 99.3, 101.5, 99.3, 101.4),              # impulsive up-move
                bar(22, 101.4, 103.0, 101.3, 102.9),
                bar(23, 102.9, 104.0, 102.8, 103.8)]
    candles += flat(5, 103.5, 24)
    obs = ob.find_order_blocks(candles, ob.atr(candles))
    bulls = [o for o in obs if o["type"] == "bull"]
    assert bulls and bulls[0]["bottom"] == 99.0 and bulls[0]["top"] == 100.3
    assert bulls[0]["mitigated"] is False


def test_order_block_mitigated_on_close_below():
    candles = flat(20)
    candles.append(bar(20, 100.0, 100.3, 99.0, 99.2))
    candles += [bar(21, 99.3, 101.5, 99.3, 101.4),
                bar(22, 101.4, 103.0, 101.3, 102.9),
                bar(23, 102.9, 104.0, 102.8, 103.8)]
    candles += [bar(24, 103.0, 103.0, 97.5, 98.0)]               # closes below zone
    bulls = [o for o in ob.find_order_blocks(candles, ob.atr(candles)) if o["type"] == "bull"]
    assert bulls[0]["mitigated"] is True


def test_choppy_stock_scores_zero():
    candles = [bar(i, 100, 100.5, 99.5, 100.4 if i % 2 else 99.6) for i in range(60)]
    r = ob.score_stock(candles, prev_close=100.0, oi_change_pct=5)
    assert r["choppy"] is True and r["score"] == 0


def test_trending_stock_scores_positive_and_bullish():
    candles = [bar(i, 100 + i * 0.3, 100.4 + i * 0.3, 99.9 + i * 0.3, 100.3 + i * 0.3) for i in range(60)]
    r = ob.score_stock(candles, prev_close=110.0, oi_change_pct=8)
    assert r["direction"] == 1 and r["score"] > 40


def test_liquidity_pools_cluster_equal_highs():
    highs = [(1, 105.0), (5, 105.1), (9, 108.0)]
    pools = ob.liquidity_pools(100.0, highs, [])
    assert pools == [{"type": "buy_side", "price": 105.05}]


def test_sample_build_shape():
    rows = list(ob.load_sample(False))[:15]
    out = ob.build(rows)
    assert set(out) >= {"board", "sectors", "stocks", "bull_count", "bear_count"}
    assert len(out["board"]["bullish"]) <= ob.BOARD_SIZE
    any_stock = next(iter(out["stocks"].values()))
    assert len(any_stock["candles"][0]) == 6 and isinstance(any_stock["candles"][0][0], int)


class _Resp:
    def __init__(self, text=None, js=None, status=200):
        self.text, self._js, self.status_code = text, js, status

    def json(self):
        return self._js

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


def test_kite_source_end_to_end(monkeypatch):
    """Fake Kite API: instruments CSV, quotes and '+0530' candle timestamps."""
    nse_csv = ("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
               "779521,3045,SBIN,STATE BANK OF INDIA,0,,0,0.05,1,EQ,NSE,NSE\n"
               "256265,1001,NIFTY 50,NIFTY 50,0,,0,0,0,EQ,INDICES,NSE\n")
    nfo_csv = ("instrument_token,exchange_token,tradingsymbol,name,last_price,expiry,strike,tick_size,lot_size,instrument_type,segment,exchange\n"
               "111,1,SBIN26DECFUT,SBIN,0,2026-12-29,0,0.05,750,FUT,NFO-FUT,NFO\n"
               "112,2,SBIN27JANFUT,SBIN,0,2027-01-27,0,0.05,750,FUT,NFO-FUT,NFO\n"
               "113,3,NIFTY26DECFUT,NIFTY,0,2026-12-29,0,0.05,75,FUT,NFO-FUT,NFO\n")
    candles = []
    for d in range(3):
        for k in range(25):
            hh, mm = divmod(9 * 60 + 15 + 15 * k, 60)
            p = 800 + d * 5 + k * 0.4
            candles.append([f"2026-12-0{d + 3}T{hh:02d}:{mm:02d}:00+0530", p, p + 1, p - 1, p + 0.3, 1000 + k])

    def fake_get(self_session, url, params=None, timeout=None):
        if url.endswith("/instruments/NSE"):
            return _Resp(text=nse_csv)
        if url.endswith("/instruments/NFO"):
            return _Resp(text=nfo_csv)
        if url.endswith("/quote"):
            return _Resp(js={"data": {
                "NSE:SBIN": {"last_price": 840.0, "ohlc": {"close": 820.0}, "volume": 50000},
                "NFO:SBIN26DECFUT": {"oi": 110000, "oi_day_low": 100000}}})
        if "/instruments/historical/779521/" in url:
            return _Resp(js={"data": {"candles": candles}})
        if "/instruments/historical/111/day" in url:
            assert params.get("oi") == 1
            return _Resp(js={"data": {"candles": [
                ["2026-12-04T00:00:00+0530", 1, 1, 1, 1, 10, 90000],
                ["2026-12-05T00:00:00+0530", 1, 1, 1, 1, 10, 100000]]}})
        return _Resp(status=404)

    import requests
    monkeypatch.setattr(requests.Session, "get", fake_get)
    monkeypatch.setattr(ob.time, "sleep", lambda s: None)
    monkeypatch.setenv("KITE_API_KEY", "k")
    monkeypatch.setenv("KITE_ACCESS_TOKEN", "t")

    import datetime as _dt
    real_dt = ob.datetime

    class _FixedDT(real_dt):
        @classmethod
        def now(cls, tz=None):
            return real_dt(2026, 12, 7, 18, 0, tzinfo=tz)   # after close, Monday
    monkeypatch.setattr(ob, "datetime", _FixedDT)
    monkeypatch.setattr(ob.time, "time", lambda: real_dt(2026, 12, 7, 18, 0, tzinfo=ob.IST).timestamp())

    rows = list(ob.load_kite(False))
    assert [r[0] for r in rows] == ["SBIN"]          # index future skipped
    sym, c, prev_close, oi, fno = rows[0]
    assert fno is True
    assert prev_close == 820.0 and round(oi, 1) == 10.0   # 110000 vs yesterday's 100000
    assert isinstance(c[0][0], int) and c[-1][4] == 840.0
    out = ob.build(rows)
    s = out["stocks"]["SBIN"]
    assert s["sector"] == "Financial Services" and len(s["path"]) == 25 and s["buildup"] == "Long build-up"



def test_live_refresh_builds_new_candle_and_volume():
    import datetime as dt
    day = dt.datetime(2026, 12, 7, 9, 15, tzinfo=ob.IST)
    t0 = int(day.timestamp())
    candles = [[t0 - 86400 + 300 * k, 100, 101, 99, 100, 10] for k in range(45)]
    candles.append([t0, 100, 101, 99, 100.5, 400])             # today's running 09:15 candle

    class FakeKite:
        def __init__(self):
            self.q = {}

        def quotes(self, keys):
            return self.q

    k = FakeKite()
    feed = ob.KiteFeed(k)
    feed.state = {"SBIN": {"fut_symbol": "SBINFUT", "candles": candles, "prev_oi": 1000,
                           "prev_close": None, "oi": None, "vol0": None}}
    k.q = {"NSE:SBIN": {"last_price": 102.0, "volume": 1000, "ohlc": {"close": 99.0}},
           "NFO:SBINFUT": {"oi": 1100}}
    feed.refresh(now_ts=t0 + 120)                                  # 09:17 - same candle
    c = feed.state["SBIN"]["candles"]
    assert len(c) == 46 and c[-1][2] == 102.0 and c[-1][4] == 102.0 and c[-1][5] == 400
    k.q["NSE:SBIN"] = {"last_price": 103.0, "volume": 1300, "ohlc": {"close": 99.0}}
    feed.refresh(now_ts=t0 + 360)                                  # 09:21 - new 09:20 candle
    assert len(c) == 47 and c[-1][0] == t0 + 300 and c[-1][4] == 103.0 and c[-1][5] == 0
    k.q["NSE:SBIN"] = {"last_price": 101.5, "volume": 1450, "ohlc": {"close": 99.0}}
    feed.refresh(now_ts=t0 + 400)
    assert c[-1][3] == 101.5 and c[-1][5] == 150
    sym, cs, pc, oi, fno = next(feed.rows())
    assert pc == 99.0 and round(oi, 1) == 10.0


def test_firebase_pack_roundtrip_drops_candles():
    import base64, gzip, json
    rows = list(ob.load_sample(False))[:5]
    payload = ob.build(rows)
    payload["updated"] = "x"
    s = ob.FirebasePush.pack(payload)
    back = json.loads(gzip.decompress(base64.b64decode(s)))
    k = next(iter(back["stocks"]))
    assert "candles" not in back["stocks"][k] and "liquidity" not in back["stocks"][k]
    assert back["board"] == payload["board"]
    assert len(s) < len(json.dumps(payload)) / 3


def test_rules_members_read_writer_writes_admin_approves(tmp_path, monkeypatch, capsys):
    import importlib.util, json
    spec = importlib.util.spec_from_file_location("run_kite", ob.ROOT / "scripts" / "run_kite.py")
    rk = importlib.util.module_from_spec(spec); spec.loader.exec_module(rk)
    env = tmp_path / ".env.kite"
    env.write_text("FIREBASE_WRITER_EMAIL=writer@x.com\nADMIN_EMAILS=Me@gmail.com\n")
    monkeypatch.setattr(rk, "ENV", env)
    rk.print_rules()
    out = capsys.readouterr().out
    r = json.loads(out[out.index("{"):])["rules"]
    assert "root.child('allowed')" in r["ob"][".read"] and "email_verified" in r["ob"][".read"]
    assert r["ob"][".write"] == "auth != null && auth.token.email === 'writer@x.com'"
    assert "me@gmail.com" in r["allowed"][".write"] and "me@gmail.com" in r["requests"][".read"]
    assert r["requests"]["$uid"]["$other"][".validate"] is False



def test_preview_hides_names_prices_and_exact_percent():
    import json
    rows = list(ob.load_sample(False))
    payload = ob.build(rows); payload["updated"] = "x"
    fp = ob.FirebasePush("k", "https://db", "w", "p")
    pv = fp.preview(payload)
    blob = json.dumps(pv)
    for sym in list(payload["stocks"])[:50]:
        assert '"' + sym + '"' not in blob                       # no real symbol anywhere
    st = next(iter(pv["stocks"].values()))
    assert st["price"] is None and st["support"] is None and not st["order_blocks"]
    assert pv["is_preview"] and len(pv["board"]["bullish"]) == len(payload["board"]["bullish"])
    real = sorted(round(v["pChange"], 2) for v in payload["stocks"].values())
    shown = sorted(v["pChange"] for v in pv["stocks"].values())
    assert real != shown                                          # % are scaled, not exact
    assert fp.preview(payload)["board"] == pv["board"]            # stable ids within a run


def test_daemon_phone_login_flow(monkeypatch, tmp_path):
    """Token dropped by kite-login.html -> exchanged -> engine started -> status pushed."""
    import importlib.util, datetime as dt
    spec = importlib.util.spec_from_file_location("server_daemon", ob.ROOT / "scripts" / "server_daemon.py")
    sd = importlib.util.module_from_spec(spec); spec.loader.exec_module(sd)

    store = {"kite/request": None}
    statuses = []

    class FakeFB:
        def get(self, p): return store.get(p)
        def put(self, p, v):
            if p == "kite/status": statuses.append(v["state"])
            elif p == "kite/request/used": store["kite/request"]["used"] = True
            else: store[p] = v

    d = object.__new__(sd.Daemon)
    d.env, d.api_key, d.secret, d.fb, d.last_status = {"LIVE_EVERY": "20"}, "k", "s", FakeFB(), None
    now = dt.datetime(2026, 12, 8, 9, 0, tzinfo=sd.IST)
    calls = {"n": 0}

    def fake_sleep(_):
        calls["n"] += 1
        if calls["n"] == 2:   # phone login happens while the daemon is waiting
            store["kite/request"] = {"token": "REQ123", "ts": now.timestamp() * 1000, "used": False}
    monkeypatch.setattr(sd.time, "sleep", fake_sleep)
    monkeypatch.setattr(sd.rk, "cached_token", lambda k: None)
    got = {}
    monkeypatch.setattr(sd.rk, "exchange", lambda k, s, r: got.setdefault("req", r) and "ACCESS")
    monkeypatch.setattr(sd.ob, "run_live", lambda out, every=20: got.setdefault("live", every))

    class FixedDT(dt.datetime):
        @classmethod
        def now(cls, tz=None): return now
    monkeypatch.setattr(sd, "datetime", FixedDT)

    d.run_day(now)
    assert got == {"req": "REQ123", "live": 20}
    assert store["kite/request"]["used"] is True
    assert statuses == ["waiting", "starting", "closed"]


# ------------------------------------------------------------- v2: zones, picks, ranks
import datetime as _dt


def _session(day, moves, start_px=100.0):
    """5-minute bars for one session from a list of close-to-close moves."""
    t0 = int(_dt.datetime(2026, 12, day, 9, 15, tzinfo=ob.IST).timestamp())
    out, px = [], start_px
    for k, m in enumerate(moves):
        o, c = px, px + m
        out.append([t0 + 300 * k, o, max(o, c) + 0.1, min(o, c) - 0.1, c, 1000])
        px = c
    return out


def _m15(day, bars):
    """15-minute bars (o, h, l, c, v) -> three 5-minute bars each (o->h, h->l, l->c)."""
    t0 = int(_dt.datetime(2026, 12, day, 9, 15, tzinfo=ob.IST).timestamp())
    out = []
    for k, (o, h, l, c, v) in enumerate(bars):
        t = t0 + 900 * k
        out += [[t, o, h, o, h, v / 3], [t + 300, h, h, l, l, v / 3], [t + 600, l, max(l, c), l, c, v / 3]]
    return out


def _quiet15(day):
    bars, px = [], 100.0
    for k in range(25):
        c = px + (0.5 if k % 2 == 0 else -0.5)
        bars.append((px, max(px, c) + 0.1, min(px, c) - 0.1, c, 1000))
        px = c
    return _m15(day, bars)


APLUS_DAY = [(100.0, 100.5, 99.9, 100.3, 1000),     # opening range
             (100.3, 100.4, 99.9, 100.1, 1000),
             (100.1, 100.2, 99.6, 99.7, 1000),       # last red candle = order block
             (99.7, 101.5, 99.7, 101.4, 1000),       # first break of the OR high, ~2 ATR displacement
             (101.4, 101.6, 100.8, 101.0, 1000),
             (101.0, 101.1, 100.1, 100.3, 1000),     # back into the zone
             (100.4, 101.4, 100.35, 100.7, 3000)]    # inverted hammer above VWAP, 3x volume


def _aplus_candles(day=9):
    return _quiet15(day - 2) + _quiet15(day - 1) + _m15(day, APLUS_DAY)


def test_aplus_v2_confirmed_trade():
    c = _aplus_candles()
    r = ob.score_stock(c, prev_close=100.0, oi_change_pct=5)
    s = r["setup"]
    assert s is not None and s["grade"] == "A+" and s["side"] == 1 and s["status"] == "confirmed"
    assert s["zone_hi"] == 100.2 and s["zone_lo"] == 99.6 and s["entry"] == 100.7
    assert s["stop"] < s["zone_lo"] < s["entry"] < s["t1"] < s["t2"]
    assert r["gate"] == "A+ setup" and r["setups"] == []
    assert len(r["aplus_today"]) == 1 and r["aplus_today"][0]["status"] == "confirmed"


def test_aplus_needs_displacement():
    weak = list(APLUS_DAY)
    weak[2] = (100.1, 100.2, 99.95, 100.0, 1000)
    weak[3] = (100.0, 100.6, 100.0, 100.55, 1000)    # breaks the OR high, but only ~0.8 ATR past the OB
    c = _quiet15(7) + _quiet15(8) + _m15(9, weak)
    assert ob.aplus_trades(c, 1) == []


def test_aplus_trade_hits_target():
    tr = ob.aplus_trades(_aplus_candles(), 1)[0]
    tgt = tr["target"]
    more = _m15(9, APLUS_DAY + [(100.7, tgt + 0.2, 100.6, tgt, 1000)])
    tr2 = ob.aplus_trades(_quiet15(7) + _quiet15(8) + more, 1)[0]
    assert tr2["status"] == "target hit" and tr2["r"] == 2.0 and tr2["r_net"] < 2.0


def test_no_aplus_means_no_zone_on_board():
    prev = _session(4, [0.3, -0.3] * 37 + [0.2])
    today = _session(7, [0.2, 0.1, -0.1, -0.4, 0.8, 0.7, 0.6, 0.5, -0.2, 0.4, 0.3], 100.2)
    r = ob.score_stock(prev + today, prev_close=100.2, oi_change_pct=5)
    assert r["setup"] is None and r["setups"] == [] and "no" in r["gate"]


def test_finished_candles_only():
    today = _session(7, [0.2, 0.3, 0.1])
    last_start = today[-1][0]
    assert len(ob.finished(today, last_start + 60)) == 2        # bar still forming -> dropped
    assert len(ob.finished(today, last_start + 300)) == 3


def test_picks_only_open_aplus_with_sector_cap():
    rows = [(s, _aplus_candles(), 100.0, 5.0) for s in ("SBIN", "PNB", "CANBK", "BANKBARODA", "TCS")]
    prev = _session(4, [0.2, -0.2] * 37 + [0.1])
    rows.append(("INFY", prev + _session(7, [0.2, 0.1, -0.1, -0.4] + [0.5] * 10, 100.1), 100.1, 5.0))
    out = ob.build(rows)
    picks = out["picks"]["bullish"]
    psu = [p for p in picks if ob.SECTOR_OF[p] == "Financial Services" or p in ("SBIN", "PNB", "CANBK", "BANKBARODA")]
    assert len(psu) <= 2 and "TCS" in picks and "INFY" not in picks
    for s in picks:
        assert out["stocks"][s]["rule"].startswith("PICK · BULLISH #")


def test_event_risk_gets_no_levels():
    prev = _session(4, [0.2, -0.2] * 37 + [0.1])
    crash = _session(7, [-1.5] * 8, 100.1)                         # ~12% fall on a 0.6% range stock
    r = ob.score_stock(prev + crash, prev_close=100.1)
    assert r["event_risk"] and r["setup"] is None


def test_rank_delta_between_builds():
    ob._PREV_RANKS = {}
    rows = list(ob.load_sample(False))
    a = ob.build(rows)
    assert all(a["stocks"][s]["rank_delta"] is None for s in a["board"]["bullish"])
    b = ob.build(rows)
    assert all(b["stocks"][s]["rank_delta"] == 0 for s in b["board"]["bullish"])
    assert sum(b["depth"]["up"]) == b["bull_count"] and b["leading"]["avg"] >= b["lagging"]["avg"]


def test_feed_bars_gives_forming_candle():
    feed = ob.KiteFeed(None)
    feed.state = {"M&M": {"candles": [[100, 1, 2, 0.5, 1.5, 10], [400, 1.5, 3, 1.4, 2.2, 7]]}}
    assert feed.bars() == {"M&M": [400, 1.5, 3, 1.4, 2.2, 7]}
def test_ticks_snapshot_and_preview_ticks_are_anonymous():
    import json
    feed = ob.KiteFeed(k=None) if False else ob.KiteFeed(None)
    feed.state = {"SBIN": {"candles": [[0, 1, 1, 1, 102.0, 0]], "prev_close": 100.0, "oi": 110, "prev_oi": 100},
                  "INFY": {"candles": [[0, 1, 1, 1, 95.0, 0]], "prev_close": 100.0, "oi": None, "prev_oi": None}}
    t = feed.ticks()
    assert t == {"SBIN": [102.0, 2.0, 10.0], "INFY": [95.0, -5.0, None]}

    sent = {}

    class S:
        def put(self, url, params=None, data=None, timeout=None):
            sent[url.rsplit("/", 1)[-1]] = json.loads(data)
            class R:
                def raise_for_status(self): pass
            return R()
    fp = ob.FirebasePush("k", "https://db", "w", "p")
    fp.r = S(); fp._auth = lambda: "tok"
    fp._ids, fp._scale = {"SBIN": "X001", "INFY": "X002"}, 1.1
    fp.push_ticks(t)
    assert sent["ticks.json"]["t"]["SBIN"] == [102.0, 2.0, 10.0]
    pv = sent["preview_ticks.json"]["t"]
    assert pv == {"X001": 2.2, "X002": -5.5} and "SBIN" not in json.dumps(pv)


# ------------------------------------------------------------- A+ (15m inverted hammer at the zone)
def test_inverted_hammer_shapes():
    assert ob.inverted_hammer(100, 103, 99.9, 100.8, 1)        # bull: long upper wick, tiny lower wick
    assert not ob.inverted_hammer(100, 101, 97, 100.8, 1)      # that is a hammer, not inverted
    assert ob.inverted_hammer(100.8, 100.9, 97.8, 100, -1)     # bear mirror: long lower wick
    assert not ob.inverted_hammer(100, 100.2, 99.8, 100.01, 1) # doji-like body is too small


def test_to_tf_groups_three_bars_and_drops_forming():
    t0 = int(_dt.datetime(2026, 12, 7, 9, 15, tzinfo=ob.IST).timestamp())
    five = [[t0 + 300 * k, 100 + k, 101 + k, 99 + k, 100.5 + k, 10] for k in range(7)]
    bars = ob.to_tf(five, 15, now_ts=t0 + 300 * 7)
    assert len(bars) == 2                                       # 09:15 and 09:30 done, 09:45 still forming
    assert bars[0][1] == 100 and bars[0][2] == 103 and bars[0][3] == 99 and bars[0][4] == 102.5 and bars[0][5] == 30


def test_scorecard_entries_from_payload():
    c = _aplus_candles()
    r = ob.score_stock(c, prev_close=100.0, oi_change_pct=5)
    r["sector"] = "IT"
    e = ob.FirebasePush.scorecard_entries({"stocks": {"TCS": r}})
    assert len(e) == 1
    (k, v), = e.items()
    assert k.startswith("TCS_L_") and v["side"] == "LONG" and v["status"] == "confirmed" and v["entry"] == 100.7
