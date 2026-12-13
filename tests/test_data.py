import pytest

from src.data import fdcouk
from src.data.db import connect
from src.data.teams import UnknownTeam, canonical
from src.estimator import baseline, features

CSV = ("﻿Div,Date,Time,HomeTeam,AwayTeam,FTHG,FTAG,FTR,HS,AS,HST,AST,AvgCH,AvgCD,AvgCA\n"
       "E0,08/11/2026,16:30,Man United,Aston Villa,4,4,D,15,12,7,6,1.97,3.95,3.31\n"
       "E0,15/08/2026,15:00,Arsenal,Hull,2,0,H,20,5,9,1,,,\n"
       "E0,21/11/2026,15:00,Nott'm Forest,Leeds,,,,,,,,,,\n")


def test_devig_sums_to_one_and_keeps_order():
    p = fdcouk.devig(1.97, 3.95, 3.31)
    assert sum(p) == pytest.approx(1.0)
    assert p[0] > p[2] > p[1]


def test_season_code():
    assert fdcouk.season_code(2026) == "2627"
    assert fdcouk.season_code(1999) == "9900"


def test_parse_results_csv():
    rows = fdcouk.parse(CSV, "EPL")
    assert len(rows) == 2  # the unplayed row is dropped
    assert rows[0]["home"] == "Manchester United" and rows[0]["home_sot"] == 7
    assert rows[0]["kickoff_utc"] == "2026-11-08T16:30:00+00:00"   # winter: UK = UTC
    assert rows[1]["kickoff_utc"] == "2026-08-15T14:00:00+00:00"   # summer: UK = UTC+1
    assert rows[1]["odds"] is None


def test_store_keeps_results_without_odds():
    conn = connect(":memory:")
    fdcouk.store(conn, fdcouk.parse(CSV, "EPL"))
    assert conn.execute("SELECT COUNT(*) FROM results").fetchone()[0] == 2
    assert conn.execute("SELECT COUNT(*) FROM closing_odds").fetchone()[0] == 1


def test_unknown_team_raises():
    assert canonical("Brighton & Hove Albion FC") == "Brighton"
    with pytest.raises(UnknownTeam):
        canonical("Atlantis Rovers")


def _event(kickoff):
    return {"league": "EPL", "home": "Manchester United", "away": "Arsenal", "kickoff_utc": kickoff}


def test_features_exclude_match_day_and_later():
    conn = connect(":memory:")
    fdcouk.store(conn, fdcouk.parse(CSV, "EPL"))
    f = features.build(conn, _event("2026-11-08T20:00:00+00:00"))
    assert f["league_matches_played"] == 1          # only the August match is strictly earlier
    assert f["home"]["season_averages"] is None     # Man United's 8 Nov match must not leak in
    assert f["away"]["last_matches"][0]["opponent"] == "Hull City"
    assert "price" not in str(f).lower() and "odds" not in str(f).lower()


def test_table_points_and_order():
    rows = [{"home": "A", "away": "B", "home_goals": 2, "away_goals": 0},
            {"home": "B", "away": "C", "home_goals": 1, "away_goals": 1}]
    t = features.table(rows)
    assert t["A"] == {"position": 1, "played": 1, "points": 3, "goal_difference": 2}
    assert t["C"]["position"] == 2 and t["B"]["position"] == 3


def test_baseline_probs_sum_to_one_and_favour_stronger_side():
    p = baseline.outcome_probs(2.0, 0.8)
    assert sum(p.values()) == pytest.approx(1.0)
    assert p["home"] > p["draw"] > p["away"]
    assert baseline.outcome_probs(1.3, 1.3)["home"] == pytest.approx(baseline.outcome_probs(1.3, 1.3)["away"])


def test_baseline_uses_shots_on_target_strength():
    rows = []
    for i in range(12):   # Strong always out-shoots, Weak is always out-shot, scores are level
        rows.append({"home": "Strong", "away": f"X{i}", "home_goals": 1, "away_goals": 1, "home_sot": 9, "away_sot": 2})
        rows.append({"home": f"Y{i}", "away": "Weak", "home_goals": 1, "away_goals": 1, "home_sot": 9, "away_sot": 2})
    p = baseline.predict(rows, "Strong", "Weak")
    q = baseline.predict(rows, "Weak", "Strong")
    assert p["home"] > 0.5 > q["home"]


def test_baseline_falls_back_with_little_data():
    assert baseline.predict([], "A", "B") == baseline.outcome_probs(1.5, 1.2)


def test_fc_suffix_is_only_stripped_when_the_full_name_is_unknown():
    assert canonical("Paris FC") == "Paris FC"
    assert canonical("Arsenal FC") == "Arsenal"
    assert canonical("Paris SG") == "PSG"
