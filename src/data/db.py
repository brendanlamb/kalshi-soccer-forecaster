"""SQLite store. Every row carries the UTC time it was fetched."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS fixtures (
    source TEXT NOT NULL, match_id TEXT NOT NULL, league TEXT NOT NULL,
    kickoff_utc TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
    status TEXT NOT NULL, home_goals INTEGER, away_goals INTEGER,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (source, match_id)
);
CREATE TABLE IF NOT EXISTS closing_odds (
    league TEXT NOT NULL, match_date TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
    odds_home REAL NOT NULL, odds_draw REAL NOT NULL, odds_away REAL NOT NULL,
    p_home REAL NOT NULL, p_draw REAL NOT NULL, p_away REAL NOT NULL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (league, match_date, home, away)
);
CREATE TABLE IF NOT EXISTS kalshi_markets (
    ticker TEXT PRIMARY KEY, event_ticker TEXT NOT NULL, league TEXT NOT NULL,
    home TEXT NOT NULL, away TEXT NOT NULL, outcome TEXT NOT NULL,
    close_time TEXT, expected_expiration_time TEXT, fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kalshi_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL, event_ticker TEXT NOT NULL, snapshot_at TEXT NOT NULL,
    yes_bid REAL, yes_ask REAL, yes_bid_size REAL, yes_ask_size REAL, last_price REAL
);
CREATE INDEX IF NOT EXISTS ix_snap_event ON kalshi_snapshots (event_ticker, snapshot_at);
CREATE TABLE IF NOT EXISTS market_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    logged_at TEXT NOT NULL, event_ticker TEXT NOT NULL, action TEXT NOT NULL, reason TEXT
);
"""


def utcnow():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def connect(path):
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def log_market(conn, event_ticker, action, reason=None):
    """Hard rule 6: every market considered is logged, skips included."""
    conn.execute(
        "INSERT INTO market_log (logged_at, event_ticker, action, reason) VALUES (?,?,?,?)",
        (utcnow(), event_ticker, action, reason),
    )
