"""Project settings: period, refinery reference table, search terms, outlet lists."""

START = "2026-01-01"
END = "2026-11-30"          # inclusive; December can be added after the month ends

# Reference table -> SQL table `refineries`. Articles are linked to a refinery,
# never to a state: a Texas outlet writing about Richmond counts for Richmond.
REFINERIES = {
    "richmond": {
        "name": "Richmond Refinery", "city": "Richmond", "state": "CA", "region": "West Coast",
        "lat": 37.9422, "lon": -122.3953,
        # base search phrase for news search engines
        "search": 'Chevron "Richmond" refinery',
        # extra name-based queries (refinery name without/with Chevron)
        "name_queries": ['"Richmond refinery"', '"Chevron Richmond"'],
        # an article is confirmed for this refinery if its text mentions one of these
        "must_any": ["richmond"],
        # homonyms: if any appear and none of must_any_strong do -> not this refinery
        "exclude": ["richmond, va", "richmond, virginia", "virginia"],
        "must_any_strong": ["contra costa", "bay area", "san francisco", "richmond, calif", "east bay"],
        # local outlets searched with `site:` (they also mark scope = local)
        "local_domains": ["richmondside.org", "richmondconfidential.org", "eastbaytimes.com",
                          "sfchronicle.com", "kqed.org", "localnewsmatters.org", "ktvu.com",
                          "abc7news.com", "nbcbayarea.com", "richmondstandard.com"],
        "youtube_q": ["Chevron Richmond refinery"],
        "subreddits": ["bayarea", "eastbay", "oakland", "sanfrancisco"],
    },
    "el_segundo": {
        "name": "El Segundo Refinery", "city": "El Segundo", "state": "CA", "region": "West Coast",
        "lat": 33.9110, "lon": -118.4120,
        "search": 'Chevron "El Segundo" refinery',
        # extra name-based queries (refinery name without/with Chevron)
        "name_queries": ['"El Segundo refinery"', '"Chevron El Segundo"'],
        "must_any": ["el segundo"],
        "exclude": [],
        "must_any_strong": [],
        "local_domains": ["easyreadernews.com", "dailybreeze.com", "latimes.com", "heraldpublications.com",
                          "mynewsla.com", "ktla.com", "nbclosangeles.com", "abc7.com", "dailynews.com"],
        "youtube_q": ["Chevron El Segundo refinery"],
        "subreddits": ["LosAngeles", "southbay", "ManhattanBeach"],
    },
    "pasadena": {
        "name": "Pasadena Refinery", "city": "Pasadena", "state": "TX", "region": "Gulf Coast",
        "lat": 29.7230, "lon": -95.2070,
        "search": 'Chevron "Pasadena" Texas refinery',
        # extra name-based queries (refinery name without/with Chevron)
        "name_queries": ['"Pasadena refinery" Chevron', '"Pasadena Refining System"'],
        "must_any": ["pasadena"],
        # Pasadena, CA is the main homonym
        "exclude": ["pasadena, calif", "pasadena, ca", "rose bowl", "caltech", "los angeles county"],
        "must_any_strong": ["texas", "houston", "harris county", "ship channel", "pasadena, tx",
                            "pasadena refining"],
        "local_domains": ["houstonchronicle.com", "chron.com", "khou.com", "click2houston.com",
                          "abc13.com", "houstonpublicmedia.org", "fox26houston.com"],
        "youtube_q": ["Chevron Pasadena Texas refinery"],
        "subreddits": ["houston"],
    },
    "pascagoula": {
        "name": "Pascagoula Refinery", "city": "Pascagoula", "state": "MS", "region": "Gulf Coast",
        "lat": 30.3410, "lon": -88.4970,
        "search": 'Chevron "Pascagoula" refinery',
        # extra name-based queries (refinery name without/with Chevron)
        "name_queries": ['"Pascagoula refinery"', '"Chevron Pascagoula"'],
        "must_any": ["pascagoula"],
        "exclude": [],
        "must_any_strong": [],
        "local_domains": ["wlox.com", "sunherald.com", "gulflive.com", "mississippitoday.org",
                          "wxxv25.com", "gulfcoastnewstoday.com"],
        "youtube_q": ["Chevron Pascagoula refinery"],
        "subreddits": ["mississippi"],
    },
    "salt_lake": {
        "name": "Salt Lake City Refinery", "city": "Salt Lake City", "state": "UT", "region": "Mountain West",
        "lat": 40.8249, "lon": -111.9238,
        "search": 'Chevron "Salt Lake" refinery',
        # extra name-based queries (refinery name without/with Chevron)
        "name_queries": ['"Salt Lake refinery" Chevron', '"North Salt Lake" Chevron refinery'],
        "must_any": ["salt lake"],
        "exclude": [],
        "must_any_strong": [],
        "local_domains": ["sltrib.com", "ksl.com", "deseret.com", "kutv.com", "fox13now.com",
                          "kuer.org", "davisclipper.com", "abc4.com"],
        "youtube_q": ["Chevron Salt Lake refinery"],
        "subreddits": ["SaltLakeCity", "Utah"],
    },
}

# Source types by domain (anything else = independent). Scope (local vs national) is
# separate: an outlet in a refinery's local_domains is "local" for that refinery.
SOURCE_TYPES = {
    "owned": ["chevron.com", "richmondstandard.com"],   # Richmond Standard is funded by Chevron
    "trade": ["qcintel.com", "ogj.com", "hydrocarbonprocessing.com", "waterwaysjournal.net",
              "workboat.com", "seatrade-maritime.com", "railway.supply", "bicmagazine.com",
              "worldoil.com", "offshore-mag.com", "energyintel.com", "industrialinfo.com",
              "biobased-diesel.com", "argusmedia.com", "spglobal.com", "opisnet.com",
              "rigzone.com", "naturalgasintel.com"],
    "financial": ["marketscreener.com", "finviz.com", "nasdaq.com", "zacks.com", "gurufocus.com",
                  "longbridge.com", "rallies.ai", "stocktwits.com", "investing.com", "fool.com",
                  "seekingalpha.com", "marketwatch.com", "barrons.com", "benzinga.com"],
    "aggregator": ["yahoo.com", "msn.com", "aol.com", "dailydigest.com", "cedarnews.net",
                   "newsbreak.com", "ground.news", "inkl.com"],
}

# Executives and refinery leaders live in data/people.csv (editable, with validity dates).
# Each person is searched as "<name>" Chevron, month by month within valid_from..valid_to.

# Signals that the article carries Chevron's own position
CHEVRON_VOICE_PATTERNS = [
    r"chevron (?:spokes(?:person|man|woman))",
    r"spokes(?:person|man|woman) for chevron",
    r"chevron said",
    r"chevron says",
    r"chevron stated",
    r"said in a statement",
    r"according to chevron",
    r"chevron officials? (?:said|say|announced)",
    r"a chevron representative",
]
