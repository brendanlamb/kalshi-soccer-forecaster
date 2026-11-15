import pytest

from src.data.db import connect
from src.kalshi.markets import Skip, build_event, implied_probs, snapshot_league


def mk(suffix, sub, bid, ask, event="KXEPLGAME-26NOV29ARSMCI"):
    return {
        "ticker": f"{event}-{suffix}", "event_ticker": event, "yes_sub_title": sub,
        "rules_primary": "If X wins of the Arsenal vs Manchester City professional EPL soccer game",
        "yes_bid_dollars": bid, "yes_ask_dollars": ask, "yes_bid_size_fp": "10.00",
        "yes_ask_size_fp": "50.00", "last_price_dollars": "0.0000",
        "close_time": "2026-12-01T16:30:00Z", "expected_expiration_time": "2026-11-29T19:30:00Z",
    }


GOOD = [mk("ARS", "Arsenal", "0.45", "0.47"), mk("TIE", "Tie", "0.25", "0.27"),
        mk("MCI", "Manchester City", "0.29", "0.31")]


def test_implied_probs_normalise_overround():
    p = implied_probs({"home": (0.45, 0.47), "draw": (0.25, 0.27), "away": (0.29, 0.31)}, 0.05)
    assert sum(p.values()) == pytest.approx(1.0)
    assert p["home"] == pytest.approx(0.46 / 1.02)


def test_spread_cap_boundary():
    q = {"home": (0.40, 0.45), "draw": (0.25, 0.27), "away": (0.29, 0.31)}
    implied_probs(q, 0.05)  # exactly at the cap is allowed
    q["home"] = (0.40, 0.46)
    with pytest.raises(Skip, match="spread"):
        implied_probs(q, 0.05)


@pytest.mark.parametrize("quote", [(0.0, 0.10), (None, 0.10), (0.95, 1.0), (0.30, 0.30)])
def test_one_sided_quote_is_skipped(quote):
    with pytest.raises(Skip, match="two-sided"):
        implied_probs({"home": quote, "draw": (0.25, 0.27), "away": (0.29, 0.31)}, 0.05)


def test_build_event_maps_outcomes():
    ev = build_event("E", GOOD)
    assert (ev["home"], ev["away"]) == ("Arsenal", "Manchester City")
    assert ev["outcomes"]["draw"]["ticker"].endswith("-TIE")
    assert ev["outcomes"]["away"]["ticker"].endswith("-MCI")


def test_build_event_rejects_wrong_market_count():
    with pytest.raises(Skip, match="expected 3"):
        build_event("E", GOOD[:2])


class FakeClient:
    def __init__(self, markets):
        self.markets = markets

    def open_markets(self, series_ticker):
        return self.markets

    def fee_multiplier(self, series_ticker):
        return 1.0


def test_snapshot_logs_every_event_including_skips():
    wide = [mk("SUN", "Sunderland", "0.30", "0.45", "EV2"), mk("TIE", "Tie", "0.25", "0.27", "EV2"),
            mk("TOT", "Tottenham", "0.29", "0.31", "EV2")]
    for m in wide:
        m["rules_primary"] = "of the Sunderland vs Tottenham professional EPL soccer game"
    conn = connect(":memory:")
    usable = snapshot_league(conn, FakeClient(GOOD + wide), "EPL", "KXEPLGAME", 0.05)
    assert [e["event_ticker"] for e in usable] == ["KXEPLGAME-26NOV29ARSMCI"]
    log = {r["event_ticker"]: (r["action"], r["reason"]) for r in conn.execute("SELECT * FROM market_log")}
    assert log["KXEPLGAME-26NOV29ARSMCI"][0] == "snapshot"
    assert log["EV2"][0] == "skip" and "spread" in log["EV2"][1]
    # quotes are stored even for the skipped event
    assert conn.execute("SELECT COUNT(*) FROM kalshi_snapshots").fetchone()[0] == 6


def test_build_event_reads_teams_from_win_market_rules():
    ms = [dict(m, rules_primary="If Manchester City wins the Arsenal vs Manchester City professional EPL soccer game")
          for m in GOOD]
    ev = build_event("E", ms)
    assert (ev["home"], ev["away"]) == ("Arsenal", "Manchester City")
