"""Baseline: independent Poisson goals from shots-on-target strengths. Never trades."""
from math import exp, factorial

from .features import prior_results

MAX_GOALS = 10
MIN_LEAGUE_MATCHES = 20


def _pmf(lam, k):
    return exp(-lam) * lam ** k / factorial(k)


def outcome_probs(lam_home, lam_away):
    ph = [_pmf(lam_home, k) for k in range(MAX_GOALS + 1)]
    pa = [_pmf(lam_away, k) for k in range(MAX_GOALS + 1)]
    home = sum(ph[i] * pa[j] for i in range(MAX_GOALS + 1) for j in range(i))
    draw = sum(ph[i] * pa[i] for i in range(MAX_GOALS + 1))
    away = sum(ph[i] * pa[j] for i in range(MAX_GOALS + 1) for j in range(i + 1, MAX_GOALS + 1))
    total = home + draw + away
    return {"home": home / total, "draw": draw / total, "away": away / total}


def _strengths(results, team, league_sot, k):
    """(attack, defence) ratios vs league average, shrunk toward 1 with k phantom matches."""
    sf = sa = n = 0
    for r in results:
        if r["home_sot"] is None or r["away_sot"] is None:
            continue
        if team == r["home"]:
            sf, sa, n = sf + r["home_sot"], sa + r["away_sot"], n + 1
        elif team == r["away"]:
            sf, sa, n = sf + r["away_sot"], sa + r["home_sot"], n + 1
    if n == 0:
        return 1.0, 1.0
    attack = (sf / n) / league_sot
    defence = (sa / n) / league_sot
    return (n * attack + k) / (n + k), (n * defence + k) / (n + k)


def predict(results, home, away, shrink_k=5):
    """results: played matches strictly before the match being predicted."""
    n = len(results)
    if n < MIN_LEAGUE_MATCHES:
        return outcome_probs(1.5, 1.2)  # long-run top-flight averages; too little data to do better
    mu_home = sum(r["home_goals"] for r in results) / n
    mu_away = sum(r["away_goals"] for r in results) / n
    with_sot = [r for r in results if r["home_sot"] is not None and r["away_sot"] is not None]
    if not with_sot:
        return outcome_probs(mu_home, mu_away)
    league_sot = sum(r["home_sot"] + r["away_sot"] for r in with_sot) / (2 * len(with_sot))
    att_h, def_h = _strengths(results, home, league_sot, shrink_k)
    att_a, def_a = _strengths(results, away, league_sot, shrink_k)
    return outcome_probs(mu_home * att_h * def_a, mu_away * att_a * def_h)


def predict_event(conn, event, shrink_k=5):
    return predict(prior_results(conn, event["league"], event["kickoff_utc"]),
                   event["home"], event["away"], shrink_k)
