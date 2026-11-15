"""Weekly markdown review for Brendan. It is never fed back into the prompt during a frozen window."""
import json
from datetime import datetime, timezone

from ..config import ROOT, load_config
from ..data.db import connect
from ..score.score import OUTCOMES, score_window, scored_matches

WORST = 5


def _f(x, signed=False):
    if x is None:
        return "n/a"
    return f"{x:+.4f}" if signed else f"{x:.4f}"


def _row(name, s):
    if not s.get("matches"):
        return f"| {name} | 0 | | | | | | |"
    ci = s["model_minus_kalshi_ci95"]
    return (f"| {name} | {s['matches']} | {_f(s['brier_model'])} | {_f(s['brier_kalshi'])} |"
            f" {_f(s['brier_baseline'])} | {_f(s['brier_closing'])} | {_f(s['model_minus_kalshi'], True)} |"
            f" {_f(ci[0], True)} to {_f(ci[1], True)} |")


def _group(matches, key):
    out = {}
    for m in matches:
        out.setdefault(key(m), []).append(m["model"] - m["kalshi"])
    return {k: (len(v), sum(v) / len(v)) for k, v in sorted(out.items())}


def _favourite(m):
    fav = max(OUTCOMES, key=lambda o: m["p_kalshi"][o])
    return f"market favourite ({fav}) {'won' if fav == m['outcome'] else 'did not win'}"


def render(conn, cfg, today=None):
    win = cfg["window"]
    s = score_window(conn, win["id"], cfg["score"]["bootstrap_samples"], cfg["score"]["seed"])
    matches = scored_matches(conn, win["id"])
    today = today or datetime.now(timezone.utc).date().isoformat()
    rejected = conn.execute("SELECT COUNT(*) FROM estimates WHERE window_id = ? AND status = 'rejected'",
                            (win["id"],)).fetchone()[0]
    pending = conn.execute("SELECT COUNT(*) FROM estimates WHERE window_id = ? AND status = 'ok'",
                           (win["id"],)).fetchone()[0] - len(matches)
    L = [f"# Weekly review - window {win['id']} - {today}", "",
         f"Window frozen: **{'yes' if win['frozen'] else 'no'}**. Prompt {cfg['estimator']['prompt_version']},"
         f" model {cfg['estimator']['model']}, threshold {win['threshold']}.",
         f"Settled and scored: {len(matches)} matches. Awaiting result: {pending}. Rejected estimates: {rejected}.",
         "", "## Brier comparison (lower is better)", "",
         "| Scope | Matches | Model | Kalshi | Baseline | Closing odds | Model - Kalshi | 95% CI |",
         "|---|---|---|---|---|---|---|---|", _row("Pooled", s["pooled"])]
    L += [_row(lg, v) for lg, v in s["by_league"].items()]
    L += ["", "Negative Model - Kalshi means the model beat the market. The gate needs the pooled 95% CI"
          " to sit entirely below zero, at least 150 matches and 6 weeks.",
          "", "## Paper P&L", "",
          f"Settled paper trades: {s['paper']['settled_trades']}. P&L after fees:"
          f" ${s['paper']['pnl_after_fees']:+.2f} (one contract per trade)."]
    L += ["", "## Calibration (model, all three outcomes per match)", "",
          "| Predicted | Count | Mean predicted | Hit rate |", "|---|---|---|---|"]
    L += [f"| {c['bucket']} | {c['n']} | {c['mean_predicted']:.3f} | {c['hit_rate']:.3f} |" for c in s["calibration"]]
    L += ["", "## Patterns (mean Model - Kalshi Brier by category)", "",
          "| Category | Matches | Model - Kalshi |", "|---|---|---|"]
    for title, key in (("League", lambda m: m["league"]), ("Result", lambda m: f"actual result: {m['outcome']}"),
                       ("Favourite", _favourite)):
        L += [f"| {k} | {n} | {_f(d, True)} |" for k, (n, d) in _group(matches, key).items()]
    L += ["", f"## Worst {WORST} misses vs the market", ""]
    listed = 0
    for m in sorted(matches, key=lambda m: m["kalshi"] - m["model"])[:WORST]:
        if m["model"] <= m["kalshi"]:
            break
        listed += 1
        pm, pk = m["p_model"], m["p_kalshi"]
        factors = "; ".join(json.loads(m["key_factors_json"] or "[]"))
        L += [f"**{m['home']} {m['score']} {m['away']}** ({m['league']}, {m['kickoff_utc'][:10]})",
              f"- Model {pm['home']:.2f} / {pm['draw']:.2f} / {pm['away']:.2f},"
              f" Kalshi {pk['home']:.2f} / {pk['draw']:.2f} / {pk['away']:.2f} (home / draw / away)",
              f"- Brier: model {_f(m['model'])}, Kalshi {_f(m['kalshi'])}",
              f"- Model's note: {m['confidence_note']}", f"- Key factors: {factors}", ""]
    if not listed:
        L.append("None yet.")
    return "\n".join(L).rstrip() + "\n"


def main():
    cfg = load_config()
    conn = connect(str(ROOT / cfg["db_path"]))
    today = datetime.now(timezone.utc).date().isoformat()
    out = ROOT / "var" / "reports" / f"{today}-{cfg['window']['id']}.md"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(conn, cfg, today))
    print(out)


if __name__ == "__main__":
    main()
