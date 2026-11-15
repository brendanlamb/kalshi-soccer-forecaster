"""Bookmaker closing odds from football-data.co.uk season CSVs (secondary benchmark)."""
import csv
import io
from datetime import datetime

import requests

from .db import utcnow
from .teams import canonical

URL = "https://www.football-data.co.uk/mmz4281/{season}/{div}.csv"


def season_code(start_year):
    return f"{start_year % 100:02d}{(start_year + 1) % 100:02d}"


def devig(odds_home, odds_draw, odds_away):
    """Decimal odds -> probabilities with the bookmaker margin removed proportionally."""
    raw = [1 / odds_home, 1 / odds_draw, 1 / odds_away]
    total = sum(raw)
    return tuple(r / total for r in raw)


def parse(csv_text, league):
    rows = []
    for r in csv.DictReader(io.StringIO(csv_text.lstrip("﻿"))):
        if not r.get("Date") or not r.get("AvgCH"):
            continue
        odds = (float(r["AvgCH"]), float(r["AvgCD"]), float(r["AvgCA"]))
        rows.append({
            "league": league,
            "match_date": datetime.strptime(r["Date"], "%d/%m/%Y").date().isoformat(),
            "home": canonical(r["HomeTeam"]),
            "away": canonical(r["AwayTeam"]),
            "odds": odds,
            "probs": devig(*odds),
        })
    return rows


def refresh(conn, league, div, start_year):
    resp = requests.get(URL.format(season=season_code(start_year), div=div), timeout=30)
    resp.raise_for_status()
    rows = parse(resp.content.decode("utf-8-sig", errors="replace"), league)
    now = utcnow()
    conn.executemany(
        "INSERT OR REPLACE INTO closing_odds VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        [(r["league"], r["match_date"], r["home"], r["away"], *r["odds"], *r["probs"], now) for r in rows],
    )
    conn.commit()
    return len(rows)
