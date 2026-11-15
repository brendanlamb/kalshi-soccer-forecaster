"""Map each source's team spelling to one canonical name (Kalshi's spelling)."""
import re

# alias (normalised) -> canonical. Add a line when a source uses a new spelling.
_ALIASES = {
    "brighton and hove albion": "Brighton",
    "coventry city": "Coventry",
    "hull": "Hull City",
    "ipswich": "Ipswich Town",
    "leeds": "Leeds United",
    "man city": "Manchester City",
    "man united": "Manchester United",
    "newcastle united": "Newcastle",
    "nott'm forest": "Nottingham Forest",
    "tottenham hotspur": "Tottenham",
    "afc bournemouth": "Bournemouth",
}
_CANONICAL = [
    "Arsenal", "Aston Villa", "Bournemouth", "Brentford", "Brighton", "Chelsea", "Coventry",
    "Crystal Palace", "Everton", "Fulham", "Hull City", "Ipswich Town", "Leeds United",
    "Liverpool", "Manchester City", "Manchester United", "Newcastle", "Nottingham Forest",
    "Sunderland", "Tottenham",
]
_BY_KEY = {c.lower(): c for c in _CANONICAL}


class UnknownTeam(KeyError):
    pass


def canonical(name):
    key = name.strip().lower().replace("&", "and")
    key = re.sub(r"\s+(fc|afc)$", "", key)
    key = re.sub(r"\s+", " ", key)
    if key in _BY_KEY:
        return _BY_KEY[key]
    if key in _ALIASES:
        return _ALIASES[key]
    raise UnknownTeam(name)
