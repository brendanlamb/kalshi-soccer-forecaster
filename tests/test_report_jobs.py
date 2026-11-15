from datetime import date

import pytest

from src.config import load_config
from src.data.db import connect
from src.jobs import run_job
from src.report.weekly import render
from tests.test_score import _estimate


def _status(conn):
    return [(r["run_date"], r["status"]) for r in conn.execute("SELECT * FROM run_log ORDER BY id")]


def test_run_job_records_ok_missed_and_failed():
    conn = connect(":memory:")
    assert run_job(conn, "daily", lambda: "fine", today=date(2026, 11, 20)) == "fine"
    run_job(conn, "daily", lambda: "fine", today=date(2026, 11, 23))        # 21st and 22nd had no run
    assert _status(conn) == [("2026-11-20", "ok"), ("2026-11-21", "missed"), ("2026-11-22", "missed"),
                             ("2026-11-23", "ok")]
    with pytest.raises(SystemExit) as e:
        run_job(conn, "daily", lambda: 1 / 0, today=date(2026, 11, 24))
    assert e.value.code == 1
    row = conn.execute("SELECT * FROM run_log ORDER BY id DESC").fetchone()
    assert row["status"] == "failed" and "ZeroDivisionError" in row["detail"]


def test_weekly_report_renders_from_scored_data():
    conn = connect(":memory:")
    conn.execute("INSERT INTO results VALUES ('EPL','2026-11-21','A','B',NULL,0,2,NULL,NULL,NULL,NULL,'t')")
    conn.execute("INSERT INTO results VALUES ('EPL','2026-11-22','C','D',NULL,1,1,NULL,NULL,NULL,NULL,'t')")
    _estimate(conn, "E1", "A", "B", "2026-11-21T15:00:00+00:00", (0.7, 0.2, 0.1), (0.5, 0.3, 0.2), (0.4, 0.3, 0.3))
    _estimate(conn, "E2", "C", "D", "2026-11-22T15:00:00+00:00", (0.3, 0.5, 0.2), (0.4, 0.4, 0.2), (0.4, 0.3, 0.3))
    conn.execute("UPDATE estimates SET confidence_note = 'thin data', key_factors_json = ?", ('["home form"]',))
    md = render(conn, load_config(), today="2026-11-23")
    assert "Settled and scored: 2 matches" in md
    assert "| Pooled | 2 |" in md and "| EPL | 2 |" in md
    assert "**A 0-2 B**" in md and "home form" in md        # the miss is listed with the model's reasoning
    assert "**C 1-1 D**" not in md                          # the model beat the market there
    assert "market favourite (home) did not win" in md


def test_weekly_report_with_no_data():
    md = render(connect(":memory:"), load_config(), today="2026-11-23")
    assert "Settled and scored: 0 matches" in md and "None yet." in md
