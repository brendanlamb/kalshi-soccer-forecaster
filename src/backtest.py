"""Replay played matches through a prompt version and score it against bookmaker closing odds.

Each match is given only the inputs it would have had before kickoff (results strictly before the
match date). Development tool for choosing a prompt before a window is frozen; never part of the gate.

    python -m src.backtest --league EPL --prompt v1 v2 --run bt1          # estimate (spends API credit)
    python -m src.backtest --league EPL --prompt v1 v2 --run bt1 --score  # score only, no API calls
"""
import argparse
import json
import statistics
from concurrent.futures import ThreadPoolExecutor

from .config import ROOT, load_config
from .data import fdcouk
from .data.db import connect, utcnow
from .estimator import baseline, features
from .estimator.estimator import OUTCOMES, estimate, input_spec
from .score.score import bootstrap_ci, brier


def matches(conn, league, min_prior, limit=None):
    """Played matches with closing odds and kickoff time, after min_prior league results."""
    rows = [dict(r) for r in conn.execute(
        "SELECT r.*, c.p_home AS c_home, c.p_draw AS c_draw, c.p_away AS c_away FROM results r"
        " JOIN closing_odds c USING (league, match_date, home, away)"
        " WHERE r.league = ? AND r.kickoff_utc IS NOT NULL ORDER BY r.match_date, r.kickoff_utc, r.home",
        (league,))]
    out = []
    for r in rows:
        prior = conn.execute("SELECT COUNT(*) FROM results WHERE league = ? AND match_date < ?",
                             (league, r["match_date"])).fetchone()[0]
        if prior >= min_prior:
            out.append(r)
    return out[-limit:] if limit else out


def _event(r):
    return {"league": r["league"], "home": r["home"], "away": r["away"], "kickoff_utc": r["kickoff_utc"]}


def _key(r):
    return (r["league"], r["match_date"], r["home"], r["away"])


def pending(conn, run_id, version, rows):
    done = {tuple(x) for x in conn.execute(
        "SELECT league, match_date, home, away FROM backtest_estimates WHERE run_id = ? AND prompt_version = ?",
        (run_id, version))}
    return [r for r in rows if _key(r) not in done]


def run(conn, client, cfg, run_id, version, rows, workers=4):
    """Estimate every pending match. Resumable: matches already stored for (run, version) are skipped."""
    est_cfg = {**cfg["estimator"], "prompt_version": version}
    todo = pending(conn, run_id, version, rows)
    inputs = [features.build(conn, _event(r), season=cfg["season"], **input_spec(version)) for r in todo]
    with ThreadPoolExecutor(max_workers=workers) as pool:
        for i, (r, inp, est) in enumerate(zip(todo, inputs, pool.map(lambda x: estimate(client, est_cfg, x), inputs))):
            p = est.get("probs") or {}
            conn.execute(
                "INSERT INTO backtest_estimates VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (run_id, version, *_key(r), utcnow(), est["model"], est["effort"], est["prompt_sha256"],
                 json.dumps(inp, sort_keys=True), est["raw_response"], est["status"], est["reject_reason"],
                 *(p.get(o) for o in OUTCOMES), est.get("confidence_note"),
                 est["input_tokens"], est["output_tokens"]),
            )
            conn.commit()
            print(f"  {version} {i + 1}/{len(todo)} {r['home']} v {r['away']}: {est['status']}", flush=True)
    return len(todo)


def _outcome(r):
    return "home" if r["home_goals"] > r["away_goals"] else "draw" if r["home_goals"] == r["away_goals"] else "away"


def score(conn, cfg, run_id, versions, rows):
    """Per version: Brier vs closing odds and baseline, on matches every version estimated successfully."""
    by_v = {}
    for v in versions:
        by_v[v] = {(x["league"], x["match_date"], x["home"], x["away"]): dict(x) for x in conn.execute(
            "SELECT * FROM backtest_estimates WHERE run_id = ? AND prompt_version = ?", (run_id, v))}
    common = [r for r in rows if all(by_v[v].get(_key(r), {}).get("status") == "ok" for v in versions)]
    samples, seed = cfg["score"]["bootstrap_samples"], cfg["score"]["seed"]
    price = cfg["estimator"]["price_per_mtok"]
    report = {"run_id": run_id, "matches_scored": len(common), "versions": {}}
    close, base = [], []
    for r in common:
        o = _outcome(r)
        close.append(brier({k: r[f"c_{k}"] for k in OUTCOMES}, o))
        prior = [dict(x) for x in conn.execute(
            "SELECT * FROM results WHERE league = ? AND match_date < ?", (r["league"], r["match_date"]))]
        base.append(brier(baseline.predict(prior, r["home"], r["away"], cfg["baseline"]["shrink_k"]), o))
    model = {}
    for v in versions:
        rows_v = by_v[v]
        model[v] = [brier({k: rows_v[_key(r)][f"p_{k}"] for k in OUTCOMES}, _outcome(r)) for r in common]
        diff = [m - c for m, c in zip(model[v], close)]
        fav = [max(rows_v[_key(r)][f"p_{k}"] for k in OUTCOMES) for r in common]
        fav_close = [max(r[f"c_{k}"] for k in OUTCOMES) for r in common]
        all_v = list(rows_v.values())
        tin = sum(x["input_tokens"] or 0 for x in all_v)
        tout = sum(x["output_tokens"] or 0 for x in all_v)
        report["versions"][v] = {
            "estimated": len(all_v),
            "rejected": sum(1 for x in all_v if x["status"] != "ok"),
            "brier_model": statistics.fmean(model[v]) if common else None,
            "model_minus_closing": statistics.fmean(diff) if common else None,
            "model_minus_closing_ci95": bootstrap_ci(diff, samples, seed),
            "mean_top_probability": statistics.fmean(fav) if common else None,
            "mean_top_probability_closing": statistics.fmean(fav_close) if common else None,
            "cost_usd": (tin * price["input"] + tout * price["output"]) / 1e6,
            "cost_per_match_usd": ((tin * price["input"] + tout * price["output"]) / 1e6 / len(all_v)) if all_v else None,
        }
    report["brier_closing"] = statistics.fmean(close) if common else None
    report["brier_baseline"] = statistics.fmean(base) if common else None
    if len(versions) == 2 and common:
        a, b = versions
        d = [y - x for x, y in zip(model[a], model[b])]
        report[f"{b}_minus_{a}"] = statistics.fmean(d)
        report[f"{b}_minus_{a}_ci95"] = bootstrap_ci(d, samples, seed)
    return report


def print_report(rep):
    print(f"\nRun {rep['run_id']}: {rep['matches_scored']} matches scored (every version succeeded on them).")
    if not rep["matches_scored"]:
        return
    print(f"  bookmaker closing odds  Brier {rep['brier_closing']:.4f}")
    print(f"  shots baseline          Brier {rep['brier_baseline']:.4f}")
    for v, s in rep["versions"].items():
        lo, hi = s["model_minus_closing_ci95"]
        print(f"  prompt {v:<16} Brier {s['brier_model']:.4f}  vs closing {s['model_minus_closing']:+.4f}"
              f" (95% CI {lo:+.4f} to {hi:+.4f})  top-prob {s['mean_top_probability']:.3f}"
              f" (closing {s['mean_top_probability_closing']:.3f})  rejected {s['rejected']}"
              f"  cost ${s['cost_usd']:.2f} (${s['cost_per_match_usd']:.3f}/match)")
    for k, val in rep.items():
        if k.endswith("_minus_v1") and not k.endswith("ci95"):
            lo, hi = rep[k + "_ci95"]
            print(f"  {k}: {val:+.4f} (95% CI {lo:+.4f} to {hi:+.4f}); negative means the newer prompt is better")
    print("  Brier: lower is better. top-prob: average of each match's highest probability (how decisive).")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--league", default="EPL")
    ap.add_argument("--prompt", nargs="+", default=["v1", "v2"])
    ap.add_argument("--run", required=True, help="run id; reuse it to resume or rescore")
    ap.add_argument("--min-prior", type=int, default=30, help="skip matches before this many league results")
    ap.add_argument("--limit", type=int, help="only the most recent N matches")
    ap.add_argument("--workers", type=int, default=4)
    ap.add_argument("--score", action="store_true", help="score stored estimates only; no API calls")
    ap.add_argument("--yes", action="store_true", help="skip the cost confirmation")
    a = ap.parse_args()

    cfg = load_config()
    lg = cfg["leagues"][a.league]
    conn = connect(str(ROOT / cfg["db_path"]))
    fdcouk.refresh(conn, a.league, lg["fdcouk"], cfg["season"])
    fdcouk.refresh_previous_season(conn, a.league, [("top", lg["fdcouk"]), ("lower", lg["fdcouk_lower"])],
                                   cfg["season"])
    rows = matches(conn, a.league, a.min_prior, a.limit)
    if not a.score:
        n = sum(len(pending(conn, a.run, v, rows)) for v in a.prompt)
        print(f"{len(rows)} matches; {n} estimates to make with {cfg['estimator']['model']}"
              f" at {cfg['estimator']['effort']} effort.")
        if n and not a.yes and input("This spends API credit. Continue? [y/N] ").strip().lower() != "y":
            return
        from .run_daily import load_env
        import anthropic
        load_env()
        client = anthropic.Anthropic()
        for v in a.prompt:
            run(conn, client, cfg, a.run, v, rows, a.workers)
    print_report(score(conn, cfg, a.run, a.prompt, rows))


if __name__ == "__main__":
    main()
