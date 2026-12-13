"""SQLite store. Every row carries the UTC time it was fetched."""
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS results (
    league TEXT NOT NULL, match_date TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
    kickoff_utc TEXT, home_goals INTEGER NOT NULL, away_goals INTEGER NOT NULL,
    home_shots INTEGER, away_shots INTEGER, home_sot INTEGER, away_sot INTEGER,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (league, match_date, home, away)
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
    kickoff_utc TEXT, close_time TEXT, expected_expiration_time TEXT, fetched_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kalshi_snapshots (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    ticker TEXT NOT NULL, event_ticker TEXT NOT NULL, snapshot_at TEXT NOT NULL,
    yes_bid REAL, yes_ask REAL, yes_bid_size REAL, yes_ask_size REAL, last_price REAL
);
CREATE INDEX IF NOT EXISTS ix_snap_event ON kalshi_snapshots (event_ticker, snapshot_at);
CREATE TABLE IF NOT EXISTS estimates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    window_id TEXT NOT NULL, event_ticker TEXT NOT NULL, league TEXT NOT NULL,
    home TEXT NOT NULL, away TEXT NOT NULL, kickoff_utc TEXT NOT NULL,
    estimated_at TEXT NOT NULL, snapshot_at TEXT NOT NULL,
    model TEXT NOT NULL, effort TEXT NOT NULL, prompt_version TEXT NOT NULL, prompt_sha256 TEXT NOT NULL,
    inputs_json TEXT NOT NULL, raw_response TEXT,
    status TEXT NOT NULL, reject_reason TEXT,
    p_home REAL, p_draw REAL, p_away REAL, confidence_note TEXT, key_factors_json TEXT,
    k_home REAL NOT NULL, k_draw REAL NOT NULL, k_away REAL NOT NULL,
    baseline_version TEXT NOT NULL, b_home REAL NOT NULL, b_draw REAL NOT NULL, b_away REAL NOT NULL,
    input_tokens INTEGER, output_tokens INTEGER,
    UNIQUE (window_id, event_ticker)
);
CREATE TABLE IF NOT EXISTS season_tables (
    league TEXT NOT NULL, season INTEGER NOT NULL, division TEXT NOT NULL, team TEXT NOT NULL,
    position INTEGER NOT NULL, played INTEGER NOT NULL, points INTEGER NOT NULL,
    goal_difference INTEGER NOT NULL, fetched_at TEXT NOT NULL,
    PRIMARY KEY (league, season, division, team)
);
CREATE TABLE IF NOT EXISTS backtest_estimates (
    run_id TEXT NOT NULL, prompt_version TEXT NOT NULL,
    league TEXT NOT NULL, match_date TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
    estimated_at TEXT NOT NULL, model TEXT NOT NULL, effort TEXT NOT NULL, prompt_sha256 TEXT NOT NULL,
    inputs_json TEXT NOT NULL, raw_response TEXT, status TEXT NOT NULL, reject_reason TEXT,
    p_home REAL, p_draw REAL, p_away REAL, confidence_note TEXT,
    input_tokens INTEGER, output_tokens INTEGER,
    PRIMARY KEY (run_id, prompt_version, league, match_date, home, away)
);
CREATE TABLE IF NOT EXISTS paper_trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    window_id TEXT NOT NULL, trade_date TEXT NOT NULL, traded_at TEXT NOT NULL,
    ticker TEXT NOT NULL, event_ticker TEXT NOT NULL, outcome TEXT NOT NULL, side TEXT NOT NULL,
    price REAL NOT NULL, fee REAL NOT NULL, edge REAL NOT NULL, depth REAL NOT NULL,
    prompt_version TEXT NOT NULL,
    UNIQUE (window_id, trade_date)
);
CREATE TABLE IF NOT EXISTS run_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    job TEXT NOT NULL, run_date TEXT NOT NULL, started_at TEXT NOT NULL,
    status TEXT NOT NULL, detail TEXT
);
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
    _migrate(conn)
    return conn


def _migrate(conn):
    """Add columns introduced after a database was created. Existing rows keep NULL."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(estimates)")}
    for col in ("input_tokens", "output_tokens"):
        if col not in have:
            conn.execute(f"ALTER TABLE estimates ADD COLUMN {col} INTEGER")
    conn.commit()


def log_market(conn, event_ticker, action, reason=None):
    """Hard rule 6: every market considered is logged, skips included."""
    conn.execute(
        "INSERT INTO market_log (logged_at, event_ticker, action, reason) VALUES (?,?,?,?)",
        (utcnow(), event_ticker, action, reason),
    )
