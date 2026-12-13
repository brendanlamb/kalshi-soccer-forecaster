from datetime import datetime, timezone

import pytest

from src import replay
from src.config import load_config
from src.data.db import connect

UTC = timezone.utc


def test_estimate_time_matches_the_daily_run():
    k = datetime(2026, 11, 21, 15, 0, tzinfo=UTC)          # Saturday 15:00
    assert replay.estimate_time(k, 8, 36) == datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    k = datetime(2026, 11, 21, 20, 0, tzinfo=UTC)          # 36h before is 08:00 Friday exactly
    assert replay.estimate_time(k, 8, 36) == datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    k = datetime(2026, 11, 21, 7, 0, tzinfo=UTC)           # early kickoff: Friday 08:00 is 23h before
    assert replay.estimate_time(k, 8, 36) == datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    assert replay.estimate_time(datetime(2026, 11, 21, 7, 0, tzinfo=UTC), 8, 12) is None


def _c(end, bid, ask, live=True):
    side = (lambda v: {"close_dollars": v}) if live else (lambda v: {"close": v})
    return {"end_period_ts": end, "yes_bid": side(bid), "yes_ask": side(ask)}


def test_quote_at_takes_last_candle_at_or_before_t_in_both_formats():
    t = datetime(2026, 11, 20, 8, 0, tzinfo=UTC)
    ts = int(t.timestamp())
    candles = [_c(ts - 7200, "0.40", "0.42"), _c(ts, "0.41", "0.43", live=False), _c(ts + 3600, "0.50", "0.52")]
    assert replay.quote_at(candles, t) == (0.41, 0.43)
    assert replay.quote_at([_c(ts - 3600, None, "0.43")], t) is None             # one-sided: unusable
    assert replay.quote_at([_c(ts - 7 * 3600, "0.40", "0.42")], t) is None       # too old


def _mk(ticker, sub, rules_home, rules_away, exp):
    return {"ticker": ticker, "event_ticker": ticker.rsplit("-", 1)[0], "yes_sub_title": sub,
            "rules_primary": f"If X wins the {rules_home} vs {rules_away} professional EPL soccer game",
            "expected_expiration_time": exp, "_archived": True}


def test_index_and_find_event():
    ms = [_mk("E-ARS", "Arsenal", "Arsenal", "Chelsea", "2026-11-21T18:00:00Z"),
          _mk("E-TIE", "Tie", "Arsenal", "Chelsea", "2026-11-21T18:00:00Z"),
          _mk("E-CFC", "Chelsea", "Arsenal", "Chelsea", "2026-11-21T18:00:00Z")]
    idx = replay.index_events(ms, 180)
    ev = replay.find_event(idx, "Arsenal", "Chelsea", "2026-11-21")
    assert ev["kickoff"] == datetime(2026, 11, 21, 15, 0, tzinfo=UTC) and ev["archived"]
    assert replay.find_event(idx, "Chelsea", "Arsenal", "2026-11-21") is None
    assert replay.find_event(idx, "Arsenal", "Chelsea", "2026-12-21") is None


def _match(day, outcome, est, quote):
    q = {"status": "ok", "reason": None, "quote_at": f"{day}T08:00:00+00:00"}
    for o, (b, a) in quote.items():
        q[f"bid_{o}"], q[f"ask_{o}"] = b, a
    return {"key": ("EPL", day, f"H{day}{outcome}", "A"), "outcome": outcome, "closing": None,
            "est": {"v1": est}, "quote": q}


def test_evaluate_gate_statistic_and_one_trade_per_day():
    cfg = load_config()
    cfg["score"]["bootstrap_samples"] = 200
    fair = {"home": (0.49, 0.51), "draw": (0.24, 0.26), "away": (0.24, 0.26)}
    ms = [
        _match("2026-11-20", "home", {"home": 0.70, "draw": 0.15, "away": 0.15}, fair),   # edge .17, wins
        _match("2026-11-20", "away", {"home": 0.65, "draw": 0.20, "away": 0.15}, fair),   # edge .12, same day
        _match("2026-11-27", "draw", {"home": 0.50, "draw": 0.25, "away": 0.25}, fair),   # no edge
        _match("2026-12-04", "home", {"home": 0.5, "draw": 0.25, "away": 0.25},
               {"home": (0.40, 0.48), "draw": (0.24, 0.26), "away": (0.24, 0.26)}),       # spread too wide
    ]
    rep = replay.evaluate(ms, cfg, ["v1"], 0.07)
    assert rep["scored"] == 3 and rep["skipped"] == {"spread 0.08": 1}
    v = rep["versions"]["v1"]
    assert len(v["trades"]) == 1 and v["trades"][0]["outcome"] == "home" and v["trades"][0]["won"]
    assert v["pnl"] == pytest.approx(1 - 0.51 - 0.02)
    assert v["trade_days"] == 2
    # Kalshi mids .50/.25/.25: Brier .375 when home wins, .875 for a draw or an away win
    assert rep["brier_kalshi"] == pytest.approx((0.375 + 0.875 + 0.875) / 3)
