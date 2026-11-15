import pytest

from src.data import closing_odds, fixtures
from src.data.teams import UnknownTeam, canonical


def test_devig_sums_to_one_and_keeps_order():
    p = closing_odds.devig(1.97, 3.95, 3.31)
    assert sum(p) == pytest.approx(1.0)
    assert p[0] > p[2] > p[1]


def test_season_code():
    assert closing_odds.season_code(2026) == "2627"
    assert closing_odds.season_code(1999) == "9900"


def test_parse_closing_odds_csv():
    text = ("﻿Div,Date,Time,HomeTeam,AwayTeam,AvgCH,AvgCD,AvgCA\n"
            "E0,08/11/2026,16:30,Man United,Aston Villa,1.97,3.95,3.31\n"
            "E0,09/11/2026,16:30,Nott'm Forest,Hull,,,\n")
    rows = closing_odds.parse(text, "EPL")
    assert len(rows) == 1  # row without closing odds is dropped
    assert rows[0]["match_date"] == "2026-11-08"
    assert rows[0]["home"] == "Manchester United"


def test_parse_fixtures():
    payload = {"matches": [{
        "id": 1, "utcDate": "2026-11-29T16:30:00Z", "status": "TIMED",
        "homeTeam": {"name": "Arsenal FC"}, "awayTeam": {"name": "Manchester City FC"},
        "score": {"fullTime": {"home": None, "away": None}},
    }]}
    row = fixtures.parse(payload, "EPL")[0]
    assert (row["home"], row["away"], row["home_goals"]) == ("Arsenal", "Manchester City", None)


def test_unknown_team_raises():
    assert canonical("Brighton & Hove Albion FC") == "Brighton"
    with pytest.raises(UnknownTeam):
        canonical("Real Madrid")
