"""Daily run: refresh data -> snapshot Kalshi -> estimate matches inside the horizon -> decide -> log."""
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .config import ROOT, enabled_leagues, load_config
from .data import fdcouk
from .data.db import connect, log_market, utcnow
from .decide.decide import decide
from .estimator import baseline, features
from .estimator.estimator import OUTCOMES, estimate
from .jobs import run_job
from .kalshi.client import KalshiClient
from .kalshi.markets import snapshot_league


def load_env(path=ROOT / ".env"):
    if Path(path).exists():
        for line in Path(path).read_text().splitlines():
            if "=" in line and not line.lstrip().startswith("#"):
                k, v = line.split("=", 1)
                os.environ.setdefault(k.strip(), v.strip())


def due(event, now, horizon_hours):
    """None if the match should be estimated now, else the reason it is skipped."""
    kickoff = datetime.fromisoformat(event["kickoff_utc"])
    if kickoff <= now:
        return "kickoff has passed"
    if kickoff > now + timedelta(hours=horizon_hours):
        return f"kickoff more than {horizon_hours}h away"
    return None


def store_estimate(conn, window_id, event, inputs, est, base, base_version):
    probs = est.get("probs") or {}
    conn.execute(
        "INSERT INTO estimates (window_id, event_ticker, league, home, away, kickoff_utc, estimated_at,"
        " snapshot_at, model, effort, prompt_version, prompt_sha256, inputs_json, raw_response, status,"
        " reject_reason, p_home, p_draw, p_away, confidence_note, key_factors_json, k_home, k_draw, k_away,"
        " baseline_version, b_home, b_draw, b_away) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (window_id, event["event_ticker"], event["league"], event["home"], event["away"],
         event["kickoff_utc"], utcnow(), event["snapshot_at"], est["model"], est["effort"],
         est["prompt_version"], est["prompt_sha256"], json.dumps(inputs, sort_keys=True),
         est["raw_response"], est["status"], est["reject_reason"],
         *(probs.get(o) for o in OUTCOMES), est.get("confidence_note"),
         json.dumps(est.get("key_factors")) if est.get("key_factors") is not None else None,
         *(event["implied"][o] for o in OUTCOMES), base_version, *(base[o] for o in OUTCOMES)),
    )


def run(cfg, conn, kalshi, claude, now=None):
    now = now or datetime.now(timezone.utc)
    win, est_cfg, base_cfg = cfg["window"], cfg["estimator"], cfg["baseline"]
    estimated = []
    for league, lg in enabled_leagues(cfg).items():
        fdcouk.refresh(conn, league, lg["fdcouk"], cfg["season"])
        events = snapshot_league(conn, kalshi, league, lg["kalshi_series"], cfg["kalshi"]["max_spread"],
                                 cfg["kalshi"]["kickoff_offset_minutes"])
        for event in events:
            reason = due(event, now, win["estimate_horizon_hours"])
            if reason is None and conn.execute(
                    "SELECT 1 FROM estimates WHERE window_id = ? AND event_ticker = ?",
                    (win["id"], event["event_ticker"])).fetchone():
                reason = "already estimated in this window"
            if reason:
                log_market(conn, event["event_ticker"], "skip", reason)
                continue
            inputs = features.build(conn, event)
            base = baseline.predict_event(conn, event, base_cfg["shrink_k"])
            est = estimate(claude, est_cfg, inputs)
            store_estimate(conn, win["id"], event, inputs, est, base, base_cfg["version"])
            if est["status"] == "ok":
                log_market(conn, event["event_ticker"], "estimate")
                estimated.append((event, est["probs"]))
            else:
                log_market(conn, event["event_ticker"], "estimate_rejected", est["reject_reason"])
            conn.commit()
    traded = decide(conn, estimated, win["id"], win["threshold"], cfg["kalshi"]["taker_fee_rate"],
                    est_cfg["prompt_version"], now.date().isoformat())
    conn.commit()
    return {"estimated": len(estimated), "paper_trade": traded}


def main():
    import anthropic
    load_env()
    cfg = load_config()
    conn = connect(str(ROOT / cfg["db_path"]))
    kalshi, claude = KalshiClient(cfg["kalshi"]["base_url"]), anthropic.Anthropic()
    print(json.dumps(run_job(conn, "daily", lambda: run(cfg, conn, kalshi, claude))))


if __name__ == "__main__":
    main()
