from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent


def load_config(path=None):
    with open(path or ROOT / "config.yaml") as f:
        return yaml.safe_load(f)


def enabled_leagues(cfg):
    return {name: lg for name, lg in cfg["leagues"].items() if lg.get("enabled")}
