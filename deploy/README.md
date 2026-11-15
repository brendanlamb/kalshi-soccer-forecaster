# Scheduling on the Linux box (systemd user timers)

Assumes the repo is at `~/kalshi-soccer-forecaster` with a `.venv` and a `.env` holding `ANTHROPIC_API_KEY`.

```bash
mkdir -p ~/.config/systemd/user && cp deploy/*.service deploy/*.timer ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now kalshi-daily.timer kalshi-settle.timer kalshi-report.timer
sudo loginctl enable-linger "$USER"     # keeps the timers running when you are logged out
```

| Job | When (UTC) | What |
|---|---|---|
| `kalshi-settle` | daily 07:30 | refresh results, score the window |
| `kalshi-daily` | daily 08:00 | snapshot Kalshi, estimate matches kicking off within 36h, at most one paper trade |
| `kalshi-report` | Tuesday 09:00 | write `var/reports/<date>-<window>.md` |

Check on it:

```bash
systemctl --user list-timers 'kalshi-*'
journalctl --user -u kalshi-daily -n 50
sqlite3 var/forecaster.sqlite "SELECT job, run_date, status FROM run_log ORDER BY id DESC LIMIT 14"
```

Failures and missed days: a failed run exits non-zero (systemd marks the unit failed, the traceback is in the
journal) and is written to the `run_log` table as `failed`. A day with no run at all is written as `missed`
by the next run. Nothing is emailed; alerts are the journal and `run_log`.
