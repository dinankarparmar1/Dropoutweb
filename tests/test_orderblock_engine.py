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
