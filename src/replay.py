"""Replay stored backtest estimates against Kalshi's own prices at the time they would have been made.

For each backtested match: find the Kalshi event, work out when the daily run would first have
estimated it (run_hour_utc on the first day inside estimate_horizon_hours), read each outcome's
best bid/ask from Kalshi's hourly price history at that moment, then
  - score model vs Kalshi-implied (the gate statistic, with bootstrap CI), and
  - simulate the one-paper-trade-a-day rule with fees.
Makes no Claude calls and needs no API key.

    python -m src.replay --league EPL --run bt1 --prompt v1 v2
"""
import argparse
import statistics
import time
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone

from .config import ROOT, load_config
from .data.db import connect, utcnow
from .decide.decide import candidates, fee_per_contract
from .kalshi.client import KalshiClient
from .kalshi.markets import Skip, build_event, group_events, implied_probs, kickoff_utc
from .score.score import OUTCOMES, bootstrap_ci, brier

QUOTE_LOOKBACK_HOURS = 6
UNKNOWN_DEPTH = 1e9   # price history has no order-book depth; the depth >= 1 check cannot be replayed

SCHEMA = """
CREATE TABLE IF NOT EXISTS replay_quotes (
    league TEXT NOT NULL, match_date TEXT NOT NULL, home TEXT NOT NULL, away TEXT NOT NULL,
    quote_at TEXT NOT NULL, event_ticker TEXT, status TEXT NOT NULL, reason TEXT,
    bid_home REAL, ask_home REAL, bid_draw REAL, ask_draw REAL, bid_away REAL, ask_away REAL,
    fetched_at TEXT NOT NULL,
    PRIMARY KEY (league, match_date, home, away, quote_at)
);
"""


def estimate_time(kickoff, run_hour, horizon_hours):
    """When the daily run first estimates a match: the first run_hour with kickoff inside the horizon."""
    start = kickoff - timedelta(hours=horizon_hours)
    t = start.replace(hour=run_hour, minute=0, second=0, microsecond=0)
    if t < start:
        t += timedelta(days=1)
    return t if t < kickoff else None


def _px(side, key="close"):
    if not side:
        return None
    v = side.get(f"{key}_dollars", side.get(key))
    return float(v) if v not in (None, "") else None


def quote_at(candles, t):
    """(bid, ask) from the last hourly candle ending at or before t, within the lookback; else None."""
    ts = int(t.timestamp())
    usable = [c for c in candles if c["end_period_ts"] <= ts
              and _px(c.get("yes_bid")) is not None and _px(c.get("yes_ask")) is not None]
    if not usable:
        return None
    c = max(usable, key=lambda c: c["end_period_ts"])
    if ts - c["end_period_ts"] > QUOTE_LOOKBACK_HOURS * 3600:
        return None
    return _px(c["yes_bid"]), _px(c["yes_ask"])


def index_events(markets, offset_minutes):
    """{(home, away): [event, ...]} for every settled match whose markets map cleanly."""
    idx = defaultdict(list)
    for ticker, mkts in group_events(markets).items():
        try:
            ev = build_event(ticker, mkts)
        except Skip:
            continue
        ev["kickoff"] = datetime.fromisoformat(kickoff_utc(mkts[0], offset_minutes))
        ev["archived"] = mkts[0]["_archived"]
        ev["volume"] = sum(float(m.get("volume_fp") or m.get("volume") or 0) for m in mkts)
        idx[(ev["home"], ev["away"])].append(ev)
    return idx


def find_event(idx, home, away, match_date):
    d = date.fromisoformat(match_date)
    hits = [e for e in idx.get((home, away), []) if abs((e["kickoff"].date() - d).days) <= 1]
    return hits[0] if len(hits) == 1 else None


def fetch_quotes(conn, client, cfg, league, series, rows, idx=None):
    """Store one replay_quotes row per match (cached). Returns the number fetched."""
    conn.executescript(SCHEMA)
    win = cfg["window"]
    if idx is None:
        idx = index_events(client.settled_markets(series), cfg["kalshi"]["kickoff_offset_minutes"])
    n = 0
    for r in rows:
        key = (league, r["match_date"], r["home"], r["away"])
        ev = find_event(idx, r["home"], r["away"], r["match_date"])
        t = estimate_time(ev["kickoff"], win["run_hour_utc"], win["estimate_horizon_hours"]) if ev else None
        stamp = t.isoformat(timespec="seconds") if t else ""
        if conn.execute("SELECT 1 FROM replay_quotes WHERE league = ? AND match_date = ? AND home = ? AND away = ?"
                        " AND quote_at = ?", (*key, stamp)).fetchone():
            continue
        quotes, status, reason = {}, "ok", None
        if not ev:
            status, reason = "skip", "no matching Kalshi event"
        elif not t:
            status, reason = "skip", "no daily run inside the horizon"
        else:
            for o in OUTCOMES:
                mk = ev["outcomes"][o]
                candles = client.candlesticks(series, mk["ticker"], int(t.timestamp()) - QUOTE_LOOKBACK_HOURS * 3600,
                                              int(t.timestamp()), ev["archived"])
                time.sleep(0.4)   # archived price history costs 50 of a ~600-token budget
                q = quote_at(candles, t)
                if q is None:
                    status, reason = "skip", f"no quote on {o} near estimate time"
                    break
                quotes[o] = q
        conn.execute("INSERT OR REPLACE INTO replay_quotes VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                     (*key, stamp, ev["event_ticker"] if ev else None, status, reason,
                      *[x for o in OUTCOMES for x in quotes.get(o, (None, None))], utcnow()))
        conn.commit()
        n += 1
        print(f"  {r['home']} v {r['away']} ({r['match_date']}): {status} {reason or ''}", flush=True)
    return n


def _outcome(r):
    return "home" if r["home_goals"] > r["away_goals"] else "draw" if r["home_goals"] == r["away_goals"] else "away"


def load(conn, cfg, league, run_id, versions):
    """One dict per backtested match with result, closing odds, estimates and the replayed quote."""
    win = cfg["window"]
    out = []
    keys = conn.execute("SELECT DISTINCT league, match_date, home, away FROM backtest_estimates"
                        " WHERE run_id = ? AND league = ?", (run_id, league)).fetchall()
    for k in keys:
        res = conn.execute("SELECT r.*, c.p_home AS c_home, c.p_draw AS c_draw, c.p_away AS c_away FROM results r"
                           " LEFT JOIN closing_odds c USING (league, match_date, home, away)"
                           " WHERE r.league = ? AND r.match_date = ? AND r.home = ? AND r.away = ?", tuple(k)).fetchone()
        if res is None:
            continue
        m = {"key": tuple(k), "outcome": _outcome(res),
             "closing": {o: res[f"c_{o}"] for o in OUTCOMES} if res["c_home"] is not None else None, "est": {}}
        for v in versions:
            e = conn.execute("SELECT * FROM backtest_estimates WHERE run_id = ? AND prompt_version = ? AND league = ?"
                             " AND match_date = ? AND home = ? AND away = ?", (run_id, v, *k)).fetchone()
            if e and e["status"] == "ok":
                m["est"][v] = {o: e[f"p_{o}"] for o in OUTCOMES}
        q = conn.execute("SELECT * FROM replay_quotes WHERE league = ? AND match_date = ? AND home = ? AND away = ?"
                         " ORDER BY fetched_at DESC", tuple(k)).fetchone()
        m["quote"] = dict(q) if q else None
        out.append(m)
    return out


def evaluate(matches, cfg, versions, fee_rate):
    """Gate statistic and paper-trade simulation per prompt version."""
    win, samples, seed = cfg["window"], cfg["score"]["bootstrap_samples"], cfg["score"]["seed"]
    skips = defaultdict(int)
    usable = []
    for m in matches:
        q = m["quote"]
        if q is None or q["status"] != "ok":
            skips[q["reason"] if q else "not fetched"] += 1
            continue
        quotes = {o: (q[f"bid_{o}"], q[f"ask_{o}"]) for o in OUTCOMES}
        try:
            m["kalshi"] = implied_probs(quotes, cfg["kalshi"]["max_spread"])
        except Skip as s:
            skips[str(s).split(" on ")[0] if str(s).startswith("spread") else str(s)] += 1
            continue
        if not all(v in m["est"] for v in versions):
            skips["estimate rejected"] += 1
            continue
        m["asks"] = {o: (q[f"ask_{o}"], UNKNOWN_DEPTH) for o in OUTCOMES}
        m["trade_date"] = q["quote_at"][:10]
        usable.append(m)
    rep = {"matches": len(matches), "scored": len(usable), "skipped": dict(skips), "versions": {}}
    if not usable:
        return rep
    kalshi_b = [brier(m["kalshi"], m["outcome"]) for m in usable]
    with_close = [(k, brier(m["closing"], m["outcome"])) for k, m in zip(kalshi_b, usable) if m["closing"]]
    rep["brier_kalshi"] = statistics.fmean(kalshi_b)
    if with_close:
        d = [k - c for k, c in with_close]
        rep["kalshi_minus_closing"] = (statistics.fmean(d), bootstrap_ci(d, samples, seed), len(d))
    for v in versions:
        mb = [brier(m["est"][v], m["outcome"]) for m in usable]
        diff = [a - b for a, b in zip(mb, kalshi_b)]
        by_day = defaultdict(list)
        for m in usable:
            ev = {"event_ticker": m["key"], "asks": m["asks"], "fee_rate": fee_rate}
            by_day[m["trade_date"]].append((ev, m))
        trades = []
        for day, items in sorted(by_day.items()):
            cands = [(e, ev, o) for (e, ev, o) in candidates([(ev, m["est"][v]) for ev, m in items], fee_rate)]
            if not cands:
                continue
            e, ev, o = max(cands, key=lambda c: c[0])
            if e < win["threshold"]:
                continue
            m = next(m for x, m in items if x is ev)
            ask = m["asks"][o][0]
            won = m["outcome"] == o
            trades.append({"day": day, "match": m["key"], "outcome": o, "ask": ask, "edge": e, "won": won,
                           "pnl": (1.0 if won else 0.0) - ask - fee_per_contract(ask, fee_rate)})
        rep["versions"][v] = {
            "brier_model": statistics.fmean(mb),
            "model_minus_kalshi": statistics.fmean(diff),
            "model_minus_kalshi_ci95": bootstrap_ci(diff, samples, seed),
            "trade_days": len(by_day),
            "trades": trades,
            "pnl": sum(t["pnl"] for t in trades),
            "wins": sum(t["won"] for t in trades),
        }
    return rep


def print_report(rep, threshold):
    print(f"\n{rep['matches']} backtested matches; {rep['scored']} had a usable Kalshi quote at estimate time.")
    for reason, n in sorted(rep["skipped"].items(), key=lambda x: -x[1]):
        print(f"  skipped {n}: {reason}")
    if not rep["scored"]:
        return
    print(f"  Kalshi at estimate time   Brier {rep['brier_kalshi']:.4f}")
    if "kalshi_minus_closing" in rep:
        d, (lo, hi), n = rep["kalshi_minus_closing"]
        print(f"  Kalshi minus closing odds {d:+.4f} (95% CI {lo:+.4f} to {hi:+.4f}, {n} matches);"
              " positive means Kalshi was less sharp")
    for v, s in rep["versions"].items():
        lo, hi = s["model_minus_kalshi_ci95"]
        print(f"  prompt {v}: Brier {s['brier_model']:.4f}, model minus Kalshi {s['model_minus_kalshi']:+.4f}"
              f" (95% CI {lo:+.4f} to {hi:+.4f})   <- the gate statistic")
        print(f"    paper trades at edge >= {threshold}: {len(s['trades'])} on {s['trade_days']} match days,"
              f" {s['wins']} won, P&L ${s['pnl']:+.2f} (one contract each, after fees)")
        for t in s["trades"]:
            print(f"      {t['day']} {t['match'][2]} v {t['match'][3]}: {t['outcome']} @ {t['ask']:.2f}"
                  f" edge {t['edge']:.3f} -> {'won' if t['won'] else 'lost'} {t['pnl']:+.2f}")
    print("  Order-book depth is not in Kalshi's price history, so every trade assumes a fill.")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--league", default="EPL")
    ap.add_argument("--run", required=True, help="backtest run id whose estimates to replay")
    ap.add_argument("--prompt", nargs="+", default=["v1", "v2"])
    a = ap.parse_args()
    cfg = load_config()
    lg = cfg["leagues"][a.league]
    conn = connect(str(ROOT / cfg["db_path"]))
    conn.executescript(SCHEMA)
    client = KalshiClient(cfg["kalshi"]["base_url"])
    rows = [dict(r) for r in conn.execute("SELECT DISTINCT league, match_date, home, away FROM backtest_estimates"
                                          " WHERE run_id = ? AND league = ?", (a.run, a.league))]
    if not rows:
        print(f"No backtest estimates for run {a.run!r} in {a.league}.")
        return
    print(f"Fetching Kalshi prices for {len(rows)} matches (cached after the first run)...")
    fetch_quotes(conn, client, cfg, a.league, lg["kalshi_series"], rows)
    fee_rate = cfg["kalshi"]["taker_fee_rate"] * client.fee_multiplier(lg["kalshi_series"])
    rep = evaluate(load(conn, cfg, a.league, a.run, a.prompt), cfg, a.prompt, fee_rate)
    print_report(rep, cfg["window"]["threshold"])


if __name__ == "__main__":
    main()
