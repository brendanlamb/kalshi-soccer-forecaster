"""Scoring: Brier scores, paired difference with bootstrap CI, paper P&L, calibration."""
import random
from collections import defaultdict
from datetime import date, timedelta

OUTCOMES = ("home", "draw", "away")


def brier(probs, outcome):
    """Multi-class Brier score for one match: 0 is perfect, 2 is the worst possible."""
    return sum((probs[o] - (1.0 if o == outcome else 0.0)) ** 2 for o in OUTCOMES)


def bootstrap_ci(diffs, samples, seed, level=0.95):
    """Percentile CI for the mean of per-match differences, resampling matches."""
    if not diffs:
        return None
    rng = random.Random(seed)
    n = len(diffs)
    means = sorted(sum(rng.choices(diffs, k=n)) / n for _ in range(samples))
    lo = means[int((1 - level) / 2 * samples)]
    hi = means[min(samples - 1, int((1 + level) / 2 * samples))]
    return lo, hi


def calibration(pairs, width=0.1):
    """pairs: [(predicted probability, hit 0/1)] -> rows per bucket."""
    buckets = defaultdict(list)
    for p, hit in pairs:
        buckets[min(int(p / width), int(1 / width) - 1)].append((p, hit))
    return [{"bucket": f"{i * width:.1f}-{(i + 1) * width:.1f}", "n": len(v),
             "mean_predicted": sum(p for p, _ in v) / len(v), "hit_rate": sum(h for _, h in v) / len(v)}
            for i, v in sorted(buckets.items())]


def _result_for(conn, est):
    """The played result for an estimate, matched on teams and kickoff date (+/- 1 day)."""
    d = date.fromisoformat(est["kickoff_utc"][:10])
    days = [(d + timedelta(days=k)).isoformat() for k in (-1, 0, 1)]
    return conn.execute(
        "SELECT r.*, c.p_home AS c_home, c.p_draw AS c_draw, c.p_away AS c_away FROM results r"
        " LEFT JOIN closing_odds c USING (league, match_date, home, away)"
        " WHERE r.league = ? AND r.home = ? AND r.away = ? AND r.match_date IN (?,?,?)",
        (est["league"], est["home"], est["away"], *days),
    ).fetchone()


def _outcome(row):
    hg, ag = row["home_goals"], row["away_goals"]
    return "home" if hg > ag else "draw" if hg == ag else "away"


def _summary(matches, samples, seed):
    n = len(matches)
    if n == 0:
        return {"matches": 0}
    mean = lambda k: sum(m[k] for m in matches) / n
    diffs = [m["model"] - m["kalshi"] for m in matches]
    with_close = [m for m in matches if m["closing"] is not None]
    return {
        "matches": n,
        "brier_model": mean("model"), "brier_kalshi": mean("kalshi"), "brier_baseline": mean("baseline"),
        "brier_closing": sum(m["closing"] for m in with_close) / len(with_close) if with_close else None,
        "closing_matches": len(with_close),
        "model_minus_kalshi": sum(diffs) / n,
        "model_minus_kalshi_ci95": bootstrap_ci(diffs, samples, seed),
    }


def scored_matches(conn, window_id):
    """One dict per settled, successfully estimated match (traded or not)."""
    matches = []
    for est in conn.execute("SELECT * FROM estimates WHERE window_id = ? AND status = 'ok'", (window_id,)):
        res = _result_for(conn, est)
        if res is None:
            continue
        outcome = _outcome(res)
        model = {o: est[f"p_{o}"] for o in OUTCOMES}
        kalshi = {o: est[f"k_{o}"] for o in OUTCOMES}
        closing = {o: res[f"c_{o}"] for o in OUTCOMES} if res["c_home"] is not None else None
        matches.append({
            "league": est["league"], "event_ticker": est["event_ticker"],
            "home": est["home"], "away": est["away"], "kickoff_utc": est["kickoff_utc"],
            "score": f"{res['home_goals']}-{res['away_goals']}", "outcome": outcome,
            "p_model": model, "p_kalshi": kalshi,
            "confidence_note": est["confidence_note"], "key_factors_json": est["key_factors_json"],
            "model": brier(model, outcome), "kalshi": brier(kalshi, outcome),
            "baseline": brier({o: est[f"b_{o}"] for o in OUTCOMES}, outcome),
            "closing": brier(closing, outcome) if closing else None,
        })
    return matches


def score_window(conn, window_id, samples=10000, seed=0):
    """Score every settled, successfully estimated match in a window (traded or not)."""
    matches = scored_matches(conn, window_id)
    outcome_by_event = {m["event_ticker"]: m["outcome"] for m in matches}
    pairs = [(m["p_model"][o], 1 if o == m["outcome"] else 0) for m in matches for o in OUTCOMES]
    trades = []
    for t in conn.execute("SELECT * FROM paper_trades WHERE window_id = ?", (window_id,)):
        if t["event_ticker"] in outcome_by_event:
            won = outcome_by_event[t["event_ticker"]] == t["outcome"]
            trades.append((1.0 if won else 0.0) - t["price"] - t["fee"])
    by_league = defaultdict(list)
    for m in matches:
        by_league[m["league"]].append(m)
    return {
        "window_id": window_id,
        "pooled": _summary(matches, samples, seed),
        "by_league": {lg: _summary(ms, samples, seed) for lg, ms in sorted(by_league.items())},
        "paper": {"settled_trades": len(trades), "pnl_after_fees": sum(trades)},
        "calibration": calibration(pairs),
    }
