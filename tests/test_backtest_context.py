import json
import sqlite3
from types import SimpleNamespace

import pytest

from src import backtest
from src.config import load_config
from src.data import fdcouk
from src.data.db import connect
from src.estimator import features
from src.estimator.estimator import INPUT_SPEC, estimate, load_prompt


class FakeClaude:
    """Returns home 0.5 for v1-style inputs and home 0.6 when last-season context is present."""

    def __init__(self):
        self.calls = 0
        self.messages = SimpleNamespace(create=self.create)

    def create(self, **kw):
        self.calls += 1
        inputs = json.loads(kw["messages"][0]["content"])
        h = 0.6 if "last_season" in inputs["home"] else 0.5
        text = json.dumps({"p_home": h, "p_draw": 0.25, "p_away": round(0.75 - h, 2),
                           "confidence_note": "n", "key_factors": []})
        return SimpleNamespace(content=[SimpleNamespace(type="text", text=text)], stop_reason="end_turn",
                               usage=SimpleNamespace(input_tokens=1000, output_tokens=500))


def _seed(conn):
    rows = []
    for i in range(40):   # 40 matches over 20 days, home side always wins 2-0
        day = f"2026-09-{1 + i // 2:02d}"
        rows.append((day, f"H{i % 4}", f"A{i % 4}"))
    for day, h, a in rows:
        conn.execute("INSERT INTO results VALUES ('EPL',?,?,?,?,2,0,10,5,5,2,'t')", (day, h, a, day + "T15:00:00+00:00"))
        conn.execute("INSERT INTO closing_odds VALUES ('EPL',?,?,?,2,3.5,4,0.5,0.28,0.22,'t')", (day, h, a))
    conn.executemany("INSERT INTO season_tables VALUES ('EPL',2025,?,?,?,38,?,0,'t')",
                     [("top", "H0", 3, 70), ("lower", "A0", 2, 85), ("top", "A0", 20, 20)])
    conn.commit()


def test_every_prompt_version_has_a_file():
    for v in INPUT_SPEC:
        assert load_prompt(v)[0]


def test_final_table_orders_by_points_then_goal_difference():
    rows = [{"home": "A", "away": "B", "home_goals": 3, "away_goals": 0},
            {"home": "C", "away": "D", "home_goals": 1, "away_goals": 0}]
    t = fdcouk.final_table(rows)
    assert t["A"]["position"] == 1 and t["C"]["position"] == 2 and t["B"]["points"] == 0


def test_last_season_context_and_promotion():
    conn = connect(":memory:")
    _seed(conn)
    ev = {"league": "EPL", "home": "H0", "away": "A0", "kickoff_utc": "2026-09-30T15:00:00+00:00"}
    f = features.build(conn, ev, context=True, season=2026)
    assert f["home"]["last_season"]["division"] == "same division (top flight)"
    assert f["home"]["last_season"]["position"] == 3
    # A0 appears in both tables; the top-flight row wins
    assert f["away"]["last_season"]["position"] == 20
    conn.execute("DELETE FROM season_tables WHERE team = 'A0' AND division = 'top'")
    f = features.build(conn, ev, context=True, season=2026)
    assert f["away"]["last_season"]["division"] == "one division lower (promoted)"
    assert "last_season" not in features.build(conn, ev)["home"]      # v1 inputs are unchanged
    ev["home"] = "Unknown FC"
    assert features.build(conn, ev, context=True, season=2026)["home"]["last_season"] == "not available"


def test_estimate_records_tokens():
    out = estimate(FakeClaude(), {"model": "m", "effort": "high", "max_tokens": 10, "prompt_version": "v2"},
                   {"home": {}})
    assert (out["input_tokens"], out["output_tokens"]) == (1000, 500)


def test_old_database_gets_token_columns(tmp_path):
    db = tmp_path / "old.sqlite"
    raw = sqlite3.connect(db)
    raw.execute("CREATE TABLE estimates (id INTEGER PRIMARY KEY, window_id TEXT)")
    raw.execute("INSERT INTO estimates (window_id) VALUES ('w1')")
    raw.commit(); raw.close()
    conn = connect(str(db))
    cols = {r[1] for r in conn.execute("PRAGMA table_info(estimates)")}
    assert {"input_tokens", "output_tokens"} <= cols
    assert conn.execute("SELECT window_id FROM estimates").fetchone()[0] == "w1"


def test_backtest_runs_resumes_and_scores():
    conn = connect(":memory:")
    _seed(conn)
    cfg = load_config()
    cfg["score"]["bootstrap_samples"] = 200
    rows = backtest.matches(conn, "EPL", min_prior=30)
    assert len(rows) == 10 and all(r["match_date"] >= "2026-09-16" for r in rows)
    fake = FakeClaude()
    assert backtest.run(conn, fake, cfg, "bt", "v1", rows, workers=2) == 10
    assert backtest.run(conn, fake, cfg, "bt", "v1", rows, workers=2) == 0     # resumable, no repeat calls
    backtest.run(conn, fake, cfg, "bt", "v2", rows, workers=2)
    assert fake.calls == 20
    stored = conn.execute("SELECT inputs_json FROM backtest_estimates WHERE prompt_version = 'v1' LIMIT 1").fetchone()[0]
    assert json.loads(stored)["league_matches_played"] >= 30          # only earlier matches were used
    rep = backtest.score(conn, cfg, "bt", ["v1", "v2"], rows)
    assert rep["matches_scored"] == 10
    # every home side won: v2 (home 0.6) must beat v1 (home 0.5)
    assert rep["v2_minus_v1"] < 0
    assert rep["versions"]["v1"]["cost_per_match_usd"] == pytest.approx((1000 * 4 + 500 * 20) / 1e6)
    backtest.print_report(rep)
