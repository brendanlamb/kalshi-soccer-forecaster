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
    # La Liga
    "ath bilbao": "Bilbao", "ath madrid": "Atletico", "betis": "Real Betis", "celta": "Celta Vigo",
    "espanol": "Espanyol", "la coruna": "Deportivo De La Coruna", "sociedad": "Real Sociedad",
    # Bundesliga
    "ein frankfurt": "Frankfurt", "fc koln": "FC Köln", "m'gladbach": "M´gladbach",
    "rb leipzig": "Leipzig", "schalke 04": "Schalke", "werder bremen": "Bremen",
    # Serie A
    "parma": "Parma Calcio",
    # Ligue 1
    "brest": "Stade Brest 29", "paris sg": "PSG", "rennes": "Stade Rennais",
    "strasbourg": "Strasbourg Alsace",
}
_CANONICAL = [
    "Arsenal", "Aston Villa", "Bournemouth", "Brentford", "Brighton", "Chelsea", "Coventry",
    "Crystal Palace", "Everton", "Fulham", "Hull City", "Ipswich Town", "Leeds United",
    "Liverpool", "Manchester City", "Manchester United", "Newcastle", "Nottingham Forest",
    "Sunderland", "Tottenham",
    # La Liga
    "Alaves", "Atletico", "Barcelona", "Bilbao", "Celta Vigo", "Deportivo De La Coruna", "Elche",
    "Espanyol", "Getafe", "Levante", "Malaga", "Osasuna", "Real Betis", "Real Madrid",
    "Real Sociedad", "Santander", "Sevilla", "Valencia", "Vallecano", "Villarreal",
    # Bundesliga
    "Augsburg", "Bayern Munich", "Bremen", "Dortmund", "Elversberg", "FC Köln", "Frankfurt",
    "Freiburg", "Hamburg", "Hoffenheim", "Leipzig", "Leverkusen", "Mainz", "M´gladbach",
    "Paderborn", "Schalke", "Stuttgart", "Union Berlin",
    # Serie A
    "Atalanta", "Bologna", "Cagliari", "Como", "Fiorentina", "Frosinone", "Genoa", "Inter",
    "Juventus", "Lazio", "Lecce", "Milan", "Monza", "Napoli", "Parma Calcio", "Roma", "Sassuolo",
    "Torino", "Udinese", "Venezia",
    # Ligue 1
    "Angers", "Auxerre", "Le Havre", "Le Mans", "Lens", "Lille", "Lorient", "Lyon", "Marseille",
    "Monaco", "Nice", "PSG", "Paris FC", "Stade Brest 29", "Stade Rennais", "Strasbourg Alsace",
    "Toulouse", "Troyes",
]
_BY_KEY = {c.lower(): c for c in _CANONICAL}


class UnknownTeam(KeyError):
    pass


def canonical(name):
    key = re.sub(r"\s+", " ", name.strip().lower().replace("&", "and"))
    for k in (key, re.sub(r"\s+(fc|afc)$", "", key)):   # exact spelling first: "Paris FC" is a name
        if k in _BY_KEY:
            return _BY_KEY[k]
        if k in _ALIASES:
            return _ALIASES[k]
    raise UnknownTeam(name)


def canonical_or_raw(name):
    """For other divisions and past seasons: unknown clubs keep their source spelling."""
    try:
        return canonical(name)
    except UnknownTeam:
        return name.strip()
