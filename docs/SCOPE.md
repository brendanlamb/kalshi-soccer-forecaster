# SCOPE — Kalshi Soccer Forecaster

## Goal
Find out, with evidence, whether a Claude-based estimator has an edge over Kalshi soccer match prices. Learning is a guaranteed output; profit is only allowed after the evidence says so.

## Success criterion (go-live gate), set now and not to be changed later
Real trading is enabled only when all of these are true:
- At least 6 weeks of paper trading **and** at least 150 settled, scored **matches**
- Model Brier score **beats** the Kalshi-implied Brier score over the same matches, with a 95% confidence interval on the paired difference that **excludes zero**
- Paper P&L after fees is positive
- Brendan explicitly approves

**Unit of evidence = one match.** Home/draw/away contracts on the same match are one correlated event and count once (one multi-class Brier score per match). Never count contracts to reach 150.

If the gate isn't met: change league or features and start a new window. **Never lower the gate.**

**Retry cap (added 2026-11-15; tightens the gate, never loosens it).** Each extra window is another chance to pass by luck, so:
- The first window may pass the gate on its own.
- Any window started after a failed window must be followed by a **second, consecutive, non-overlapping window** that also meets the full gate, with prompt and threshold unchanged between the two, before go-live.
- Maximum **4 windows** in total. After 4 failures the project's conclusion is "no demonstrated edge" and Phase 2 stays closed.
- Every window, passed or failed, stays in the report. No window is deleted or re-scored.

---

## Phase 1 — Paper-trading lab (in scope now)

### 1. Data pipeline (`src/data`)
- Fixtures, results, team-level shot data (xG when a source exists), and available lineup/injury info for every configured league
- **Build order: EPL end-to-end first** (sections 1–5 working), then add the other leagues. League list lives in `config.yaml`; adding a league must not require code changes beyond a source adapter.
- Historical bookmaker closing odds as a secondary benchmark
- Store everything in SQLite with fetch timestamps
- Write the module to be reusable by the separate FPL app

**DECIDED D1 — data sources (Brendan, 2026-11-15; revised same day).**
- Fixtures, home/away and kickoff: taken from Kalshi itself. Home/away order comes from the market rules text; kickoff = Kalshi expected-expiration time minus 180 minutes. Both matched 70 of 70 played EPL matches. Behaviour on rescheduled matches is not yet observed.
- Results, shots and shots on target: football-data.co.uk season CSVs.
- Closing odds: the same CSVs, market-average closing odds (`AvgCH/AvgCD/AvgCA`) with the margin removed. Pinnacle closing columns are not in the 2026/27 files.
- xG: **none for now.** Understat has been offline since about 2 Nov 2026 with no return date; shots and shots on target stand in. Whether to buy a licensed xG feed (e.g. Sportmonks) is decided **before the first window is frozen**, because changing features afterwards costs a window.
- Dropped: football-data.org (flagged by Brendan's antivirus; no longer needed).
- Known absences (injuries/suspensions): no source yet. The estimator input says so explicitly.

**DECIDED D2 — league list (Brendan, 2026-11-15).** EPL, La Liga, Bundesliga, Serie A, Ligue 1 (~48 matches/week). A league qualifies only if (a) Kalshi lists its match markets with usable order-book depth, and (b) the D1 sources provide xG and results for it.
- Rejected for now: Championship (no xG source), MLS (off-season, no xG source), Champions League (no xG or closing-odds source). All three are listed on Kalshi and can be reconsidered in a later window if an xG source is added.

### 2. Kalshi market data (`src/kalshi`)
- Discover open match markets for each configured league: ticker, league, outcome, close time
- Snapshot at estimate time: best bid/ask, last price, order-book depth
- **Kalshi-implied probability (defined 2026-11-15):** for each outcome, the midpoint of best yes-bid and best yes-ask at estimate time; the three midpoints are then divided by their sum so they total 1. Last price is recorded but never used for scoring.
- **Spread cap:** if any of the three outcomes has no two-sided quote, or a bid/ask spread above `max_spread` (default 0.05, in config, frozen per window), the match is not estimated, not scored and not counted toward 150. It is logged with the skip reason.
- Confirm from current docs which endpoints are public vs. authenticated

### 3. Estimator (`src/estimator`)
- One Claude API call per match with structured input: form, shots / shots on target (xG when a source exists), table position, home/away, known absences
- Output strict JSON: `{"p_home": , "p_draw": , "p_away": , "confidence_note": "", "key_factors": []}`
- Validate: probabilities sum to 1 ± 0.01, each between 0.01 and 0.99. Reject and log on failure; don't silently fix.
- Model name and prompt version come from config and are stored with every estimate
- Each prompt version has a fixed input spec (`INPUT_SPEC` in `src/estimator/estimator.py`). v1: season form and shots. v2: adds each team's previous-season finish and promotion status (football-data.co.uk, previous season's top and second divisions)
- Token counts are stored with every estimate so cost per match is measured, not guessed
- **Prompt development happens before a window is frozen**, on a backtest of the current season's played matches scored against bookmaker closing odds (`python -m src.backtest`). The backtest never counts toward the gate; the frozen live window is the out-of-sample test

### 3b. Baseline model (`src/estimator/baseline.py`, added 2026-11-15)
- A simple independent-Poisson model: team attack/defence strengths from shots on target for and against (xG when a source exists), plus a home-advantage term, giving `p_home / p_draw / p_away`
- Uses only the same stored inputs the Claude estimator sees; no market prices
- Runs on every match Claude estimates, at the same timestamp; parameters frozen per window and versioned like the prompt
- Scored exactly like Claude (section 5). It never trades and is **not** part of the go-live gate; its job is to show whether Claude adds anything over arithmetic

### 4. Decision rule (`src/decide`)
- `edge = p_model − ask_price − fee_per_contract` (fee per current Kalshi fee schedule; fetch from docs, don't hardcode from memory)
- Paper-trade only if `edge ≥ threshold` (default 0.08, configurable but frozen per window)
- Max 1 paper trade per day: the single highest-edge market that day
- Skip if order-book depth at the ask is below 1 contract
- Ledger records: timestamp, ticker, side, price, edge, depth, prompt version

### 5. Scoring (`src/score`)
- After settlement: multi-class Brier score for the model vs. Kalshi-implied probabilities, the baseline model (3b), and bookmaker closing odds when available
- Score **all** estimated matches, not just traded ones
- Gate statistic: per-match paired difference (model Brier − Kalshi Brier), with a bootstrap 95% CI resampled by match
- Report everything pooled **and** per league. Pooled result drives the gate; per-league shows where any edge lives
- Paper P&L after fees
- Calibration buckets (e.g., predicted 0.5–0.6 → actual hit rate)

### 6. Weekly review (`src/report`)
- Markdown summary: Brier comparison, P&L, calibration table, worst misses with model reasoning
- Pattern notes by category (league, favorites vs. underdogs, draws, home/away)
- Output goes to Brendan; the summary does **not** auto-feed into the prompt during a frozen window

### 7. Scheduling
- Daily run: refresh data → discover markets → estimate (only matches before kickoff) → decide → log
- Daily settle job: score resolved markets
- Alert (email or log) on any failure; a missed day is logged, not silently skipped

### Phase 1 acceptance
- Runs unattended for 7 consecutive days without manual fixes
- The evaluation window starts when the prompt and threshold are frozen. Adding a league mid-window does not restart it, provided prompt and threshold are unchanged; the league's start date is logged
- Every estimate is reproducible from stored inputs + prompt version
- Unit tests pass for edge calc, normalization, spread cap, baseline model, Brier score, bootstrap CI, and the 1-trade/day rule
- Weekly report generates correctly from real data

---

## Phase 2 — Live trading (out of scope until gate passes)
Recorded so Phase 1 design doesn't block it:
- Develop and test order code against the **Kalshi demo environment** first
- Hard limits enforced in code **and** checked before every order: 1 order/day, $1 max cost
- Kill switch: halt after N consecutive losing days or if drawdown exceeds X (values TBD)
- Trade-scoped key stored separately and isolated, with least privilege

## Phase 3 — Expansion (later)
- Point the same pipeline at thinner markets (NWSL, lower divisions, totals/props)
- Feedback loop: past-error summaries fed into the prompt, scored as a new window

## Out of scope
- Any UI beyond the markdown report
- Multiple trades per day, position sizing, hedging
- Non-soccer markets
- Real-money orders in Phase 1

## Known risks
| Risk | Mitigation |
|---|---|
| No real edge in top leagues (likely) | Gate prevents losses; per-league scoring shows where to focus |
| Pooled result hides a one-league edge or drag | Per-league breakdown in every report |
| Small sample: 150 matches is a minimum, not proof | CI must exclude zero; keep scoring past 150 |
| Look-ahead leakage inflates results | Timestamps + pre-kickoff check + stored inputs |
| Overfitting via prompt tweaks | Frozen windows; each change is a new window |
| Thin liquidity on paper fills | Depth check; record depth at estimate time |
| API or fee changes | Verify against docs.kalshi.com; config, not constants |
| Key compromise | No trade key in Phase 1; `.env` hygiene |
