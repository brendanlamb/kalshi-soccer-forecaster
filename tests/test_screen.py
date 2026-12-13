from datetime import datetime, timezone

import pytest

from src import screen
from src.data.teams import canonical

CFG = {"kalshi": {"max_spread": 0.05}, "score": {"bootstrap_samples": 200, "seed": 1}}


def _row(d, h, a, hg, ag, closing=(0.5, 0.3, 0.2), ko="2026-11-21T15:00:00+00:00"):
    return {"match_date": d, "home": h, "away": a, "home_goals": hg, "away_goals": ag, "kickoff_utc": ko,
            "c_home": closing[0], "c_draw": closing[1], "c_away": closing[2]}


def _q(home, draw, away, status="ok", reason=None):
    q = {"status": status, "reason": reason}
    for o, (b, a) in zip(("home", "draw", "away"), (home, draw, away)):
        q[f"bid_{o}"], q[f"ask_{o}"] = b, a
    return q


def test_evaluate_kalshi_minus_closing_and_skips():
    rows = [_row("2026-11-21", "A", "B", 2, 0), _row("2026-11-22", "C", "D", 0, 0),
            _row("2026-11-23", "E", "F", 1, 0), _row("2026-11-24", "G", "H", 0, 1)]
    quotes = {
        ("2026-11-21", "A", "B"): _q((0.49, 0.51), (0.29, 0.31), (0.19, 0.21)),   # same as closing
        ("2026-11-22", "C", "D"): _q((0.39, 0.41), (0.29, 0.31), (0.29, 0.31)),   # differs, draw happened
        ("2026-11-23", "E", "F"): _q((0.40, 0.50), (0.29, 0.31), (0.19, 0.21)),   # spread 0.10 > cap
        ("2026-11-24", "G", "H"): _q((None, None), (None, None), (None, None), "skip", "no matching Kalshi event"),
    }
    ev = {"kickoff": datetime(2026, 11, 21, 16, 0, tzinfo=timezone.utc), "volume": 1000.0}
    rep = screen.evaluate(rows, quotes, {("2026-11-21", "A", "B"): ev}, CFG)
    assert rep["matches"] == 4 and rep["scored"] == 2
    assert rep["skipped"] == {"spread over cap": 1, "no matching Kalshi event": 1}
    assert rep["kickoff_mismatch"] == 1                       # Kalshi 16:00 vs results 15:00
    # match 1: identical -> 0. match 2 (draw): Kalshi (.4,.3,.3) -> .16+.49+.09=.74; closing .25+.49+.04=.78
    assert rep["diff"] == pytest.approx((0 + (0.74 - 0.78)) / 2)
    assert rep["median_spread"] == pytest.approx(0.02)
    assert rep["median_volume"] == 1000.0


def test_verdict():
    assert screen.verdict({"scored": 0}) == "no data"
    assert screen.verdict({"scored": 9, "ci": (0.001, 0.02)}).startswith("Kalshi LESS sharp")
    assert screen.verdict({"scored": 9, "ci": (-0.02, -0.001)}) == "Kalshi sharper than closing"
    assert screen.verdict({"scored": 9, "ci": (-0.01, 0.01)}) == "no detectable gap"


@pytest.mark.parametrize("kalshi,results_file", [
    ("West Bromwich", "West Brom"), ("Wolverhampton", "Wolves"), ("Hellas Verona", "Verona"),
    ("Stabia", "Juve Stabia"), ("Kiel", "Holstein Kiel"), ("St. Pauli", "St Pauli"), ("Gijon", "Sp Gijon"),
    ("Celta Fortuna", "Celta B"), ("Saint-Etienne", "St Etienne"), ("Stade Lavallois", "Laval"),
    ("Coventry City", "Coventry"), ("Hull", "Hull"), ("Birmingham City", "Birmingham"),
])
def test_second_division_names_meet(kalshi, results_file):
    assert canonical(kalshi) == canonical(results_file)
