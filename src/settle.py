"""Daily settle job: refresh results, then score the current window."""
import json

from .config import ROOT, enabled_leagues, load_config
from .data import fdcouk
from .data.db import connect
from .jobs import run_job
from .score.score import score_window


def main():
    cfg = load_config()
    conn = connect(str(ROOT / cfg["db_path"]))

    def job():
        for league, lg in enabled_leagues(cfg).items():
            fdcouk.refresh(conn, league, lg["fdcouk"], cfg["season"])
        return score_window(conn, cfg["window"]["id"], cfg["score"]["bootstrap_samples"], cfg["score"]["seed"])

    print(json.dumps(run_job(conn, "settle", job), indent=2))


if __name__ == "__main__":
    main()
