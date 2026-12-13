"""Results, shot counts and bookmaker closing odds from football-data.co.uk season CSVs."""
import csv
import io
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

from .db import utcnow
from .teams import canonical, canonical_or_raw

URL = "https://www.football-data.co.uk/mmz4281/{season}/{div}.csv"
UK = ZoneInfo("Europe/London")  # the CSV Time column is UK local time


def season_code(start_year):
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def devig(odds_home, odds_draw, odds_away):
    """Decimal odds -> probabilities with the bookmaker margin removed proportionally."""
    raw = [1 / odds_home, 1 / odds_draw, 1 / odds_away]
    total = sum(raw)
    return tuple(r / total for r in raw)


def _int(v):
    return int(v) if v not in (None, "") else None


def parse(csv_text, league, strict=True):
    """One dict per played match. 'odds'/'probs' are None when closing odds are missing.

    strict=False keeps unknown team names as spelled (other divisions, past seasons).
    """
    name = canonical if strict else canonical_or_raw
    rows = []
    for r in csv.DictReader(io.StringIO(csv_text.lstrip("﻿"))):
        if not r.get("Date") or r.get("FTHG") in (None, ""):
            continue
        day = datetime.strptime(r["Date"], "%d/%m/%Y")
        kickoff = None
        if r.get("Time"):
            hh, mm = r["Time"].split(":")
            kickoff = (day.replace(hour=int(hh), minute=int(mm), tzinfo=UK)
                       .astimezone(timezone.utc).isoformat(timespec="seconds"))
        odds = probs = None
        if r.get("AvgCH") and r.get("AvgCD") and r.get("AvgCA"):
            odds = (float(r["AvgCH"]), float(r["AvgCD"]), float(r["AvgCA"]))
            probs = devig(*odds)
        rows.append({
            "league": league, "match_date": day.date().isoformat(), "kickoff_utc": kickoff,
            "home": name(r["HomeTeam"]), "away": name(r["AwayTeam"]),
            "home_goals": int(r["FTHG"]), "away_goals": int(r["FTAG"]),
            "home_shots": _int(r.get("HS")), "away_shots": _int(r.get("AS")),
            "home_sot": _int(r.get("HST")), "away_sot": _int(r.get("AST")),
            "odds": odds, "probs": probs,
        })
    return rows


def store(conn, rows):
    now = utcnow()
    conn.executemany(
        "INSERT OR REPLACE INTO results VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        [(r["league"], r["match_date"], r["home"], r["away"], r["kickoff_utc"], r["home_goals"],
          r["away_goals"], r["home_shots"], r["away_shots"], r["home_sot"], r["away_sot"], now)
         for r in rows],
    )
    conn.executemany(
        "INSERT OR REPLACE INTO closing_odds VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(r["league"], r["match_date"], r["home"], r["away"], *r["odds"], *r["probs"], now)
         for r in rows if r["odds"]],
    )
    conn.commit()
    return len(rows)


def refresh(conn, league, div, start_year):
    resp = requests.get(URL.format(season=season_code(start_year), div=div), timeout=30)
    resp.raise_for_status()
    return store(conn, parse(resp.content.decode("utf-8-sig", errors="replace"), league))


def final_table(rows):
    """Season table from played matches: {team: {position, played, points, goal_difference}}."""
    pts, gd, gf, played = {}, {}, {}, {}
    for r in rows:
        for team, f, a in ((r["home"], r["home_goals"], r["away_goals"]),
                           (r["away"], r["away_goals"], r["home_goals"])):
            played[team] = played.get(team, 0) + 1
            pts[team] = pts.get(team, 0) + (3 if f > a else 1 if f == a else 0)
            gd[team] = gd.get(team, 0) + f - a
            gf[team] = gf.get(team, 0) + f
    order = sorted(played, key=lambda t: (-pts[t], -gd[t], -gf[t], t))
    return {t: {"position": i + 1, "played": played[t], "points": pts[t], "goal_difference": gd[t]}
            for i, t in enumerate(order)}


def refresh_previous_season(conn, league, divisions, start_year):
    """Store last season's final tables for the league's division and the one below it.

    Skipped if already stored: a finished season does not change.
    """
    prev = start_year - 1
    if conn.execute("SELECT 1 FROM season_tables WHERE league = ? AND season = ?", (league, prev)).fetchone():
        return 0
    now, n = utcnow(), 0
    for level, div in divisions:
        resp = requests.get(URL.format(season=season_code(prev), div=div), timeout=30)
        resp.raise_for_status()
        table = final_table(parse(resp.content.decode("utf-8-sig", errors="replace"), league, strict=False))
        conn.executemany(
            "INSERT OR REPLACE INTO season_tables VALUES (?,?,?,?,?,?,?,?,?)",
            [(league, prev, level, t, v["position"], v["played"], v["points"], v["goal_difference"], now)
             for t, v in table.items()],
        )
        n += len(table)
    conn.commit()
    return n
