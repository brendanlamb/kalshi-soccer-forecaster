import pytest

from src.data.db import connect
from src.score.score import bootstrap_ci, brier, calibration, score_window


def test_brier_known_values():
    assert brier({"home": 1.0, "draw": 0.0, "away": 0.0}, "home") == 0
    assert brier({"home": 1.0, "draw": 0.0, "away": 0.0}, "away") == 2
    assert brier({"home": 0.5, "draw": 0.3, "away": 0.2}, "draw") == pytest.approx(0.25 + 0.49 + 0.04)
    third = {"home": 1 / 3, "draw": 1 / 3, "away": 1 / 3}
    assert brier(third, "home") == pytest.approx(2 / 3)


def test_bootstrap_ci_is_deterministic_and_brackets_the_mean():
    diffs = [-0.05, -0.02, 0.01, -0.03, -0.04, 0.02, -0.06, -0.01] * 10
    lo, hi = bootstrap_ci(diffs, 2000, seed=1)
    assert (lo, hi) == bootstrap_ci(diffs, 2000, seed=1)
    assert lo < sum(diffs) / len(diffs) < hi < 0      # consistently better -> CI excludes zero


def test_bootstrap_ci_includes_zero_for_noise_and_handles_edge_cases():
    lo, hi = bootstrap_ci([0.1, -0.1] * 20, 2000, seed=1)
    assert lo < 0 < hi
    assert bootstrap_ci([], 100, seed=1) is None
    assert bootstrap_ci([0.3], 100, seed=1) == (0.3, 0.3)


def test_calibration_buckets():
    rows = calibration([(0.55, 1), (0.58, 0), (0.05, 0), (1.0, 1)])
    by = {r["bucket"]: r for r in rows}
    assert by["0.5-0.6"]["n"] == 2 and by["0.5-0.6"]["hit_rate"] == 0.5
    assert by["0.9-1.0"]["n"] == 1      # p = 1.0 lands in the top bucket


def _estimate(conn, ticker, home, away, kickoff, p, k, b, status="ok", league="EPL"):
    conn.execute(
        "INSERT INTO estimates (window_id, event_ticker, league, home, away, kickoff_utc, estimated_at,"
        " snapshot_at, model, effort, prompt_version, prompt_sha256, inputs_json, status, p_home, p_draw,"
        " p_away, k_home, k_draw, k_away, baseline_version, b_home, b_draw, b_away)"
        " VALUES ('w1',?,?,?,?,?,'t','t','m','high','v1','x','{}',?,?,?,?,?,?,?,'b',?,?,?)",
        (ticker, league, home, away, kickoff, status, *p, *k, *b))


def test_score_window_scores_all_settled_estimates_and_pnl():
    conn = connect(":memory:")
    conn.execute("INSERT INTO results VALUES ('EPL','2026-11-21','A','B',NULL,2,0,NULL,NULL,NULL,NULL,'t')")
    conn.execute("INSERT INTO results VALUES ('EPL','2026-11-22','C','D',NULL,1,1,NULL,NULL,NULL,NULL,'t')")
    conn.execute("INSERT INTO closing_odds VALUES ('EPL','2026-11-21','A','B',2,3,4,0.5,0.3,0.2,'t')")
    _estimate(conn, "E1", "A", "B", "2026-11-21T15:00:00+00:00", (0.6, 0.2, 0.2), (0.5, 0.3, 0.2), (0.4, 0.3, 0.3))
    _estimate(conn, "E2", "C", "D", "2026-11-22T23:30:00+00:00", (0.5, 0.3, 0.2), (0.4, 0.4, 0.2), (0.4, 0.3, 0.3))
    _estimate(conn, "E3", "E", "F", "2026-11-28T15:00:00+00:00", (0.5, 0.3, 0.2), (0.4, 0.4, 0.2), (0.4, 0.3, 0.3))
    _estimate(conn, "E4", "A", "B", "2026-11-21T15:00:00+00:00", (None, None, None), (0.5, 0.3, 0.2), (0.4, 0.3, 0.3), "rejected")
    for day, ticker, outcome in (("2026-11-21", "E1", "home"), ("2026-11-22", "E2", "home"), ("2026-11-28", "E3", "home")):
        conn.execute("INSERT INTO paper_trades (window_id, trade_date, traded_at, ticker, event_ticker, outcome,"
                     " side, price, fee, edge, depth, prompt_version) VALUES ('w1',?,'t','x',?,?,'yes',0.5,0.02,0.1,10,'v1')",
                     (day, ticker, outcome))
    s = score_window(conn, "w1", samples=200, seed=1)
    pooled = s["pooled"]
    assert pooled["matches"] == 2                                  # unsettled and rejected are excluded
    assert pooled["brier_model"] == pytest.approx((0.24 + 0.78) / 2)
    assert pooled["brier_kalshi"] == pytest.approx((0.38 + 0.56) / 2)
    assert pooled["model_minus_kalshi"] == pytest.approx(0.04)
    assert pooled["closing_matches"] == 1 and pooled["brier_closing"] == pytest.approx(0.38)
    assert s["by_league"]["EPL"]["matches"] == 2
    assert s["paper"] == {"settled_trades": 2, "pnl_after_fees": pytest.approx(0.48 - 0.52)}
    assert sum(r["n"] for r in s["calibration"]) == 6


def test_score_window_empty():
    assert score_window(connect(":memory:"), "w1")["pooled"] == {"matches": 0}
