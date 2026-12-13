"""Market-sharpness screen: is Kalshi's price at estimate time worse than bookmaker closing odds?

For every played match with closing odds in the chosen leagues and seasons: find the Kalshi event,
read its bid/ask at the time the daily run would have estimated it (same rule as src.replay), and
compare the Brier score of the Kalshi-implied price with that of the de-vigged closing odds.
A league where Kalshi is reliably worse (positive difference, CI above zero) is one where a model
has room; where it is level, a model has to beat the bookmakers' close to make money.
Makes no Claude calls and needs no API key. Kalshi quotes are cached, so a rerun resumes.

    python -m src.screen                                  # all configured leagues, current season
    python -m src.screen --leagues Championship SerieB --seasons 2025 2026
"""
import argparse
import statistics
from collections import defaultdict
from datetime import datetime

import requests

from .config import ROOT, load_config
from .data import fdcouk
from .data.db import connect
from .kalshi.client import KalshiClient
from .kalshi.markets import Skip, implied_probs
from .replay import SCHEMA, fetch_quotes, find_event, index_events
from .score.score import OUTCOMES, bootstrap_ci, brier

KICKOFF_TOLERANCE_MIN = 30


def season_rows(conn, league, start_year):
    """Played matches with closing odds in one season (July to June)."""
    return [dict(r) for r in conn.execute(
        "SELECT r.league, r.match_date, r.home, r.away, r.home_goals, r.away_goals, r.kickoff_utc,"
        " c.p_home AS c_home, c.p_draw AS c_draw, c.p_away AS c_away FROM results r"
        " JOIN closing_odds c USING (league, match_date, home, away)"
        " WHERE r.league = ? AND r.match_date BETWEEN ? AND ? ORDER BY r.match_date",
        (league, f"{start_year}-07-01", f"{start_year + 1}-06-30"))]


def refresh(conn, league, div, start_year):
    """Load one season's results and closing odds. Non-strict: unmapped names keep their spelling
    and simply find no Kalshi event (reported as a skip)."""
    resp = requests.get(fdcouk.URL.format(season=fdcouk.season_code(start_year), div=div), timeout=30)
    resp.raise_for_status()
    return fdcouk.store(conn, fdcouk.parse(resp.content.decode("utf-8-sig", errors="replace"), league, strict=False))


def _outcome(r):
    return "home" if r["home_goals"] > r["away_goals"] else "draw" if r["home_goals"] == r["away_goals"] else "away"


def evaluate(rows, quotes, events, cfg):
    """rows: season_rows; quotes: {(date, home, away): replay_quotes row}; events: {(date, home, away): event}."""
    samples, seed = cfg["score"]["bootstrap_samples"], cfg["score"]["seed"]
    skips, diffs, kb, cb, spreads, vols = defaultdict(int), [], [], [], [], []
    kickoff_off = 0
    for r in rows:
        k = (r["match_date"], r["home"], r["away"])
        ev = events.get(k)
        if ev and r["kickoff_utc"]:
            gap = abs((ev["kickoff"] - datetime.fromisoformat(r["kickoff_utc"])).total_seconds()) / 60
            kickoff_off += gap > KICKOFF_TOLERANCE_MIN
        q = quotes.get(k)
        if q is None or q["status"] != "ok":
            skips[q["reason"] if q else "not fetched"] += 1
            continue
        qq = {o: (q[f"bid_{o}"], q[f"ask_{o}"]) for o in OUTCOMES}
        try:
            p = implied_probs(qq, cfg["kalshi"]["max_spread"])
        except Skip as s:
            skips["spread over cap" if str(s).startswith("spread") else str(s)] += 1
            continue
        o = _outcome(r)
        kb.append(brier(p, o))
        cb.append(brier({x: r[f"c_{x}"] for x in OUTCOMES}, o))
        diffs.append(kb[-1] - cb[-1])
        spreads.append(statistics.fmean(a - b for b, a in qq.values()))
        if ev:
            vols.append(ev["volume"])
    rep = {"matches": len(rows), "scored": len(diffs), "skipped": dict(skips), "kickoff_mismatch": kickoff_off}
    if diffs:
        rep.update(brier_kalshi=statistics.fmean(kb), brier_closing=statistics.fmean(cb),
                   diff=statistics.fmean(diffs), ci=bootstrap_ci(diffs, samples, seed),
                   median_spread=statistics.median(spreads),
                   median_volume=statistics.median(vols) if vols else None)
    return rep


def verdict(rep):
    if not rep.get("scored"):
        return "no data"
    lo, hi = rep["ci"]
    if lo > 0:
        return "Kalshi LESS sharp -> room for a model"
    if hi < 0:
        return "Kalshi sharper than closing"
    return "no detectable gap"


def print_report(reports):
    print(f"\n{'league':<13}{'matches':>8}{'scored':>8}{'Kalshi':>9}{'closing':>9}{'K - C':>9}"
          f"{'95% CI':>20}{'spread':>8}{'volume':>10}  verdict")
    for lg, rep in reports.items():
        if not rep.get("scored"):
            print(f"{lg:<13}{rep['matches']:>8}{0:>8}  no scored matches")
            continue
        lo, hi = rep["ci"]
        vol = f"{rep['median_volume']:>10,.0f}" if rep["median_volume"] is not None else f"{'-':>10}"
        print(f"{lg:<13}{rep['matches']:>8}{rep['scored']:>8}{rep['brier_kalshi']:>9.4f}{rep['brier_closing']:>9.4f}"
              f"{rep['diff']:>+9.4f}   {lo:+.4f} to {hi:+.4f}{rep['median_spread']:>8.3f}{vol}  {verdict(rep)}")
    print("\nSkips and checks:")
    for lg, rep in reports.items():
        bits = [f"{n} {r}" for r, n in sorted(rep["skipped"].items(), key=lambda x: -x[1])]
        if rep["kickoff_mismatch"]:
            bits.append(f"{rep['kickoff_mismatch']} Kalshi kickoffs >{KICKOFF_TOLERANCE_MIN} min off the results file")
        print(f"  {lg}: {'; '.join(bits) or 'none'}")
    print("\nK - C is the Brier score of Kalshi's price a day out minus that of bookmaker closing odds, per match."
          "\nspread = median bid/ask spread; volume = median contracts traded per match (all three markets).")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--leagues", nargs="+", help="config league keys (default: all)")
    ap.add_argument("--seasons", nargs="+", type=int, help="season start years (default: config season)")
    ap.add_argument("--limit", type=int, help="most recent N matches per league and season (for a quick test)")
    a = ap.parse_args()
    cfg = load_config()
    leagues = a.leagues or list(cfg["leagues"])
    seasons = a.seasons or [cfg["season"]]
    conn = connect(str(ROOT / cfg["db_path"]))
    conn.executescript(SCHEMA)
    client = KalshiClient(cfg["kalshi"]["base_url"])
    reports = {}
    for lg in leagues:
        spec = cfg["leagues"][lg]
        idx = index_events(client.settled_markets(spec["kalshi_series"]), cfg["kalshi"]["kickoff_offset_minutes"])
        rows = []
        for y in seasons:
            n = refresh(conn, lg, spec["fdcouk"], y)
            got = season_rows(conn, lg, y)
            rows += got[-a.limit:] if a.limit else got
            print(f"{lg} {y}/{(y + 1) % 100:02d}: {n} results loaded, {len(got)} with closing odds", flush=True)
        print(f"{lg}: fetching Kalshi prices for {len(rows)} matches (cached after the first run)...", flush=True)
        fetch_quotes(conn, client, cfg, lg, spec["kalshi_series"], rows, idx)
        events, quotes = {}, {}
        for r in rows:
            k = (r["match_date"], r["home"], r["away"])
            ev = find_event(idx, r["home"], r["away"], r["match_date"])
            if ev:
                events[k] = ev
            q = conn.execute("SELECT * FROM replay_quotes WHERE league = ? AND match_date = ? AND home = ? AND away = ?"
                             " ORDER BY fetched_at DESC", (lg, *k)).fetchone()
            if q:
                quotes[k] = dict(q)
        reports[lg] = evaluate(rows, quotes, events, cfg)
    print_report(reports)


if __name__ == "__main__":
    main()
