import pytest

from src.data.db import connect
from src.decide.decide import decide, edge, fee_per_contract

RATE = 0.07


def ev(ticker, asks):
    return {"event_ticker": ticker, "asks": asks,
            "outcomes": {o: {"ticker": f"{ticker}-{o}"} for o in asks}}


def test_fee_rounds_up_to_the_cent():
    assert fee_per_contract(0.50, RATE) == 0.02     # 1.75c -> 2c
    assert fee_per_contract(0.10, RATE) == 0.01     # 0.63c -> 1c
    assert fee_per_contract(0.99, RATE) == 0.01     # 0.07c -> 1c


def test_edge_subtracts_ask_and_fee():
    assert edge(0.60, 0.50, RATE) == pytest.approx(0.08)


def run(conn, estimated, day="2026-11-21", threshold=0.08):
    return decide(conn, estimated, "w1", threshold, RATE, "v1", day)


def test_trades_single_highest_edge():
    conn = connect(":memory:")
    a = ev("A", {"home": (0.50, 100.0), "draw": (0.25, 100.0), "away": (0.27, 100.0)})
    b = ev("B", {"home": (0.40, 100.0), "draw": (0.30, 100.0), "away": (0.32, 100.0)})
    traded = run(conn, [(a, {"home": 0.61, "draw": 0.2, "away": 0.19}),
                        (b, {"home": 0.60, "draw": 0.2, "away": 0.2})])
    assert traded == ("B", "home")
    rows = conn.execute("SELECT * FROM paper_trades").fetchall()
    assert len(rows) == 1 and rows[0]["ticker"] == "B-home" and rows[0]["side"] == "yes"
    assert rows[0]["price"] == 0.40 and rows[0]["fee"] == 0.02 and rows[0]["edge"] == pytest.approx(0.18)
    log = {r["event_ticker"]: (r["action"], r["reason"]) for r in conn.execute("SELECT * FROM market_log")}
    assert log["B"][0] == "paper_trade"
    assert log["A"][0] == "no_trade" and "another market was higher" in log["A"][1]


def test_no_trade_below_threshold_at_the_boundary():
    conn = connect(":memory:")
    a = ev("A", {"home": (0.50, 100.0)})
    assert run(conn, [(a, {"home": 0.599})]) is None        # edge 0.079
    assert run(conn, [(a, {"home": 0.60})], day="2026-11-22") == ("A", "home")   # edge 0.08 exactly


def test_one_trade_per_day_even_across_runs():
    conn = connect(":memory:")
    a = ev("A", {"home": (0.40, 100.0)})
    b = ev("B", {"home": (0.40, 100.0)})
    assert run(conn, [(a, {"home": 0.9})]) == ("A", "home")
    assert run(conn, [(b, {"home": 0.9})]) is None
    assert conn.execute("SELECT COUNT(*) FROM paper_trades").fetchone()[0] == 1
    assert run(conn, [(b, {"home": 0.9})], day="2026-11-22") == ("B", "home")


def test_depth_below_one_contract_is_skipped_and_logged():
    conn = connect(":memory:")
    a = ev("A", {"home": (0.40, 0.5)})
    assert run(conn, [(a, {"home": 0.9})]) is None
    assert "depth" in conn.execute("SELECT reason FROM market_log").fetchone()[0]


def test_event_fee_rate_overrides_default():
    conn = connect(":memory:")
    a = ev("A", {"home": (0.50, 100.0)})
    a["fee_rate"] = 0.14                      # a series with a 2x fee multiplier: fee 4c, not 2c
    assert run(conn, [(a, {"home": 0.61})]) is None                              # edge 0.07
    assert run(conn, [(a, {"home": 0.62})], day="2026-11-22") == ("A", "home")   # edge 0.08
    assert conn.execute("SELECT fee FROM paper_trades").fetchone()[0] == 0.04
