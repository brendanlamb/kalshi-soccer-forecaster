"""Fixtures and results from football-data.org (v4). Kickoff time comes from here."""
import os

import requests

from .db import utcnow
from .teams import canonical

URL = "https://api.football-data.org/v4/competitions/{code}/matches"


def parse(payload, league):
    rows = []
    for m in payload["matches"]:
        ft = (m.get("score") or {}).get("fullTime") or {}
        rows.append({
            "source": "football-data.org",
            "match_id": str(m["id"]),
            "league": league,
            "kickoff_utc": m["utcDate"],
            "home": canonical(m["homeTeam"]["name"]),
            "away": canonical(m["awayTeam"]["name"]),
            "status": m["status"],
            "home_goals": ft.get("home"),
            "away_goals": ft.get("away"),
        })
    return rows


def refresh(conn, league, code, start_year):
    token = os.environ["FOOTBALL_DATA_ORG_TOKEN"]
    resp = requests.get(URL.format(code=code), params={"season": start_year},
                        headers={"X-Auth-Token": token}, timeout=30)
    resp.raise_for_status()
    rows = parse(resp.json(), league)
    now = utcnow()
    conn.executemany(
        "INSERT OR REPLACE INTO fixtures VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(r["source"], r["match_id"], r["league"], r["kickoff_utc"], r["home"], r["away"],
          r["status"], r["home_goals"], r["away_goals"], now) for r in rows],
    )
    conn.commit()
    return len(rows)
