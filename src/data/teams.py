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
    # Championship (Kalshi uses both short and full names across seasons)
    "birmingham city": "Birmingham", "blackburn rovers": "Blackburn", "charlton athletic": "Charlton",
    "derby county": "Derby", "leicester city": "Leicester", "norwich city": "Norwich",
    "preston north end": "Preston", "queens park rangers": "QPR", "stoke city": "Stoke",
    "swansea city": "Swansea", "west bromwich": "West Brom", "west bromwich albion": "West Brom",
    "wolverhampton": "Wolves", "sheffield weds": "Sheffield Wednesday", "oxford": "Oxford United",
    # Serie B
    "juve stabia": "Stabia", "sudtirol": "Sudtirol Bolzano", "verona": "Hellas Verona",
    "vicenza": "L.R. Vicenza", "virtus entella": "Entella",
    # 2. Bundesliga
    "fortuna dusseldorf": "Dusseldorf", "preußen münster": "Munster", "preussen munster": "Munster",
    "holstein kiel": "Kiel", "nurnberg": "Nuremberg", "st pauli": "St. Pauli",
    # LaLiga 2
    "celta b": "Celta Fortuna", "sociedad b": "Real Sociedad B", "sp gijon": "Gijon",
    # Ligue 2
    "clermont": "Clermont Foot", "laval": "Stade Lavallois", "nancy": "Nancy-Lorraine",
    "sochaux": "Sochaux-Montbeliard", "st etienne": "Saint-Etienne",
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
    # Championship
    "Birmingham", "Blackburn", "Bolton", "Bristol City", "Burnley", "Cardiff", "Charlton", "Derby",
    "Leicester", "Lincoln", "Middlesbrough", "Millwall", "Norwich", "Oxford United", "Portsmouth",
    "Preston", "QPR", "Sheffield United", "Sheffield Wednesday", "Southampton", "Stoke", "Swansea",
    "Watford", "West Brom", "West Ham", "Wolves", "Wrexham",
    # Serie B
    "Arezzo", "Ascoli", "Avellino", "Bari", "Benevento", "Carrarese", "Catanzaro", "Cesena",
    "Cremonese", "Empoli", "Entella", "Hellas Verona", "L.R. Vicenza", "Mantova", "Modena", "Padova",
    "Palermo", "Pescara", "Pisa", "Reggiana", "Sampdoria", "Spezia", "Stabia", "Sudtirol Bolzano",
    # 2. Bundesliga
    "Bielefeld", "Bochum", "Braunschweig", "Cottbus", "Darmstadt", "Dresden", "Dusseldorf",
    "Greuther Furth", "Hannover", "Heidenheim", "Hertha", "Kaiserslautern", "Karlsruhe", "Kiel",
    "Magdeburg", "Munster", "Nuremberg", "Osnabruck", "St. Pauli", "Wolfsburg",
    # LaLiga 2
    "Albacete", "Almeria", "Andorra", "Burgos", "Cadiz", "Castellon", "Celta Fortuna", "Ceuta",
    "Cordoba", "Cultural Leonesa", "Eibar", "Eldense", "Gijon", "Girona", "Granada", "Huesca",
    "Las Palmas", "Leganes", "Mallorca", "Mirandes", "Oviedo", "Real Sociedad B", "Sabadell",
    "Tenerife", "Valladolid", "Zaragoza",
    # Ligue 2
    "Amiens", "Annecy", "Bastia", "Boulogne", "Clermont Foot", "Dijon", "Dunkerque", "Grenoble", "Guingamp", "Metz",
    "Montpellier", "Nancy-Lorraine", "Nantes", "Pau", "Red Star", "Reims", "Rodez", "Saint-Etienne",
    "Sochaux-Montbeliard", "Stade Lavallois",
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
