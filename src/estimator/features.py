"""Build the structured input for one match from stored results only.

No market prices and nothing dated on or after the match day: this is the look-ahead guard.
"""
from collections import defaultdict

FORM_MATCHES = 6


def prior_results(conn, league, kickoff_utc):
    return [dict(r) for r in conn.execute(
        "SELECT * FROM results WHERE league = ? AND match_date < ? ORDER BY match_date",
        (league, kickoff_utc[:10]),
    )]


def _team_rows(results, team):
    out = []
    for r in results:
        if team == r["home"]:
            side, opp, s, o = "H", r["away"], "home", "away"
        elif team == r["away"]:
            side, opp, s, o = "A", r["home"], "away", "home"
        else:
            continue
        out.append({
            "date": r["match_date"], "venue": side, "opponent": opp,
            "goals_for": r[f"{s}_goals"], "goals_against": r[f"{o}_goals"],
            "shots_for": r[f"{s}_shots"], "shots_against": r[f"{o}_shots"],
            "sot_for": r[f"{s}_sot"], "sot_against": r[f"{o}_sot"],
        })
    return out


def _averages(rows):
    if not rows:
        return None
    keys = ["goals_for", "goals_against", "shots_for", "shots_against", "sot_for", "sot_against"]
    out = {"matches": len(rows)}
    for k in keys:
        vals = [r[k] for r in rows if r[k] is not None]
        out[k] = round(sum(vals) / len(vals), 2) if vals else None
    return out


def table(results):
    """League table as {team: {position, played, points, goal_difference}}."""
    t = defaultdict(lambda: {"played": 0, "points": 0, "goal_difference": 0, "goals_for": 0})
    for r in results:
        hg, ag = r["home_goals"], r["away_goals"]
        for team, gf, ga in ((r["home"], hg, ag), (r["away"], ag, hg)):
            t[team]["played"] += 1
            t[team]["goal_difference"] += gf - ga
            t[team]["goals_for"] += gf
            t[team]["points"] += 3 if gf > ga else 1 if gf == ga else 0
    order = sorted(t, key=lambda k: (-t[k]["points"], -t[k]["goal_difference"], -t[k]["goals_for"], k))
    return {team: {"position": i + 1, "played": t[team]["played"], "points": t[team]["points"],
                   "goal_difference": t[team]["goal_difference"]} for i, team in enumerate(order)}


def last_season(conn, league, team, season):
    """The team's previous-season finish: top flight, or the division below if promoted."""
    rows = conn.execute("SELECT * FROM season_tables WHERE league = ? AND season = ? AND team = ?",
                        (league, season - 1, team)).fetchall()
    if not rows:
        return "not available"
    r = sorted(rows, key=lambda r: r["division"] != "top")[0]
    division = "same division (top flight)" if r["division"] == "top" else "one division lower (promoted)"
    teams = conn.execute("SELECT COUNT(*) FROM season_tables WHERE league = ? AND season = ? AND division = ?",
                         (league, season - 1, r["division"])).fetchone()[0]
    return {"division": division, "position": r["position"], "of_teams": teams, "played": r["played"],
            "points": r["points"], "goal_difference": r["goal_difference"]}


def build(conn, event, context=False, season=None):
    """context=True adds each team's previous-season finish (prompt v2 and later)."""
    results = prior_results(conn, event["league"], event["kickoff_utc"])
    tbl = table(results)
    teams = {}
    for role, team, venue in (("home", event["home"], "H"), ("away", event["away"], "A")):
        rows = _team_rows(results, team)
        teams[role] = {
            "team": team,
            "table": tbl.get(team),
            "season_averages": _averages(rows),
            "venue_averages": _averages([r for r in rows if r["venue"] == venue]),
            "last_matches": rows[-FORM_MATCHES:],
        }
        if context:
            teams[role]["last_season"] = last_season(conn, event["league"], team, season)
    return {
        "league": event["league"],
        "kickoff_utc": event["kickoff_utc"],
        "home": teams["home"],
        "away": teams["away"],
        "league_matches_played": len(results),
        "known_absences": "not available",
        "expected_goals": "not available; shots and shots on target are provided instead",
    }
