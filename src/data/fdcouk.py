"""Results, shot counts and bookmaker closing odds from football-data.co.uk season CSVs."""
import csv
import io
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

import requests

from .db import utcnow
from .teams import canonical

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


def parse(csv_text, league):
    """One dict per played match. 'odds'/'probs' are None when closing odds are missing."""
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
            "home": canonical(r["HomeTeam"]), "away": canonical(r["AwayTeam"]),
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
