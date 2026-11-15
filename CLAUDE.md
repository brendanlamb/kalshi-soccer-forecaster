# CLAUDE.md — Kalshi Soccer Forecaster

## What this project is
A daily system that estimates probabilities for soccer match markets on Kalshi (EPL first, then additional leagues), compares them to market prices, paper-trades when the gap is large enough, and scores itself honestly. Real-money trading is disabled until the go-live criterion in `docs/SCOPE.md` is met.

Full scope, phases, and acceptance criteria: `docs/SCOPE.md`. Read it before writing code.

## Owner
Brendan. Strong in controls/automation and Python-adjacent tooling; treat him as technical. Keep explanations short. Flag problems directly, give correction options, then proceed.

## Hard rules (do not violate, do not "temporarily" relax)
1. **Phase 1 places no orders.** No order-placement code exists in Phase 1. Market data only.
2. **No production trade-scoped API key in Phase 1.** If an endpoint needs auth, use a read-only key or the Kalshi demo environment.
3. **Secrets live in `.env`** (gitignored, `chmod 600` on the private key). Never log, print, or commit keys.
4. **No look-ahead leakage.** Every estimate is timestamped and must be made before kickoff, using only data available at that time. Record the market price at estimate time, not later.
5. **The prompt and decision threshold are frozen during an evaluation window.** Changes start a new, separately scored window. Never re-score old estimates with a new prompt.
6. **Log every market considered,** including skipped ones and the reason for the skip.
7. **Verify Kalshi API details against current docs before implementing.** Start at https://docs.kalshi.com/llms.txt. Fees, endpoints, and auth change. Don't rely on memory or old tutorials.

## Stack (defaults; change only with a stated reason)
- Python 3.11+, SQLite, `requests`, `cryptography`, `anthropic` SDK
- Scheduler: cron or systemd timer on a Linux box
- Config: `config.yaml` for thresholds, model name, leagues; `.env` for secrets
- Tests: `pytest`. Scoring math and the decision rule must have unit tests.

## Repo layout (target)
```
config.yaml
.env.example
src/
  data/        # fixtures, results, xG, odds (reusable by the FPL app)
  kalshi/      # API client, market discovery, price + depth snapshots
  estimator/   # prompt template, Claude call, JSON validation
  decide/      # edge calc, threshold, paper ledger
  score/       # Brier scores, P&L, calibration buckets
  report/      # weekly review summary
  run_daily.py
tests/
docs/SCOPE.md
```

## Working style
- Build in the phase order in SCOPE.md. Finish and test a phase before starting the next.
- When a decision is marked OPEN in SCOPE.md, propose options with trade-offs and wait for Brendan's choice.
- Prefer small, surgical changes. No speculative abstractions.
