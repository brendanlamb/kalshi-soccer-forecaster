"""Run a scheduled job with a record of the outcome: ok, failed, or missed (a day with no run)."""
import sys
import traceback
from datetime import date, datetime, timedelta, timezone

from .data.db import utcnow


def record_missed_days(conn, job, today):
    """Insert a 'missed' row for every day between the last recorded run and today."""
    last = conn.execute("SELECT MAX(run_date) FROM run_log WHERE job = ?", (job,)).fetchone()[0]
    if not last:
        return []
    missed, d = [], date.fromisoformat(last) + timedelta(days=1)
    while d < today:
        conn.execute("INSERT INTO run_log (job, run_date, started_at, status, detail) VALUES (?,?,?,?,?)",
                     (job, d.isoformat(), utcnow(), "missed", "no run recorded for this day"))
        missed.append(d.isoformat())
        d += timedelta(days=1)
    conn.commit()
    return missed


def run_job(conn, job, fn, today=None):
    """Run fn(); log the result; exit non-zero on failure so the scheduler flags it."""
    today = today or datetime.now(timezone.utc).date()
    started = utcnow()
    missed = record_missed_days(conn, job, today)
    if missed:
        print(f"ALERT {job}: missed {len(missed)} day(s): {', '.join(missed)}", file=sys.stderr)
    try:
        result = fn()
    except Exception:
        conn.rollback()
        detail = traceback.format_exc()
        conn.execute("INSERT INTO run_log (job, run_date, started_at, status, detail) VALUES (?,?,?,?,?)",
                     (job, today.isoformat(), started, "failed", detail))
        conn.commit()
        print(f"ALERT {job} failed:\n{detail}", file=sys.stderr)
        sys.exit(1)
    conn.execute("INSERT INTO run_log (job, run_date, started_at, status, detail) VALUES (?,?,?,?,?)",
                 (job, today.isoformat(), started, "ok", str(result)[:2000]))
    conn.commit()
    return result
