"""Location → country classification (recon) and US state lookup.

The recon step only needs one answer per job: is it open in the US, somewhere
else, or unknown ("Remote", "Hybrid", blank)? The silver layer reuses the same
tables for country/state/city parsing.

Rules, in order, per location segment (segments are split on ``;``, ``|``,
`` / ``, `` or `` and newlines):

1. explicit US markers: "United States", "USA", "U.S.", a standalone "US",
   "US-Remote", "Remote (US)" …
2. ``City, ST`` where ST is a US state/territory postal code, or a US state name;
   a known city abroad keeps its country only when the two letters mean that country
   ("Berlin, DE") or a region of it ("Amsterdam, NH"): "Paris, TX" is in Texas;
3. a well-known US metro name ("San Francisco", "NYC", "Bay Area" …);
4. a non-US country name/code or a well-known non-US city → that country, the first
   one named when there are several;
5. otherwise unknown. "Georgia" on its own is a country and a US state: unknown too.

Structured hints (Lever ``country``, Ashby ``addressCountry``) win over text.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

US_STATES: dict[str, str] = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
    "PR": "Puerto Rico",
}  # fmt: skip
US_STATE_NAMES = {v.lower(): k for k, v in US_STATES.items()}

US_CITIES: dict[str, str] = {
    "new york city": "NY", "new york": "NY", "nyc": "NY", "brooklyn": "NY", "manhattan": "NY",
    "san francisco": "CA", "sf bay area": "CA", "bay area": "CA", "silicon valley": "CA",
    "los angeles": "CA", "san jose": "CA", "san diego": "CA", "palo alto": "CA",
    "mountain view": "CA", "menlo park": "CA", "sunnyvale": "CA", "santa clara": "CA",
    "redwood city": "CA", "oakland": "CA", "irvine": "CA", "santa monica": "CA",
    "seattle": "WA", "bellevue": "WA", "redmond": "WA", "kirkland": "WA",
    "austin": "TX", "dallas": "TX", "houston": "TX", "san antonio": "TX", "plano": "TX",
    "boston": "MA", "cambridge, ma": "MA", "somerville": "MA",
    "chicago": "IL", "denver": "CO", "boulder": "CO", "atlanta": "GA", "miami": "FL",
    "tampa": "FL", "orlando": "FL", "phoenix": "AZ", "scottsdale": "AZ", "tempe": "AZ",
    "portland, or": "OR", "salt lake city": "UT", "lehi": "UT", "provo": "UT",
    "minneapolis": "MN", "detroit": "MI", "ann arbor": "MI", "pittsburgh": "PA",
    "philadelphia": "PA", "raleigh": "NC", "durham": "NC", "charlotte": "NC",
    "nashville": "TN", "columbus": "OH", "cincinnati": "OH", "cleveland": "OH",
    "st. louis": "MO", "kansas city": "MO", "indianapolis": "IN", "baltimore": "MD",
    "arlington, va": "VA", "reston": "VA", "mclean": "VA", "washington, d.c.": "DC",
    "washington dc": "DC", "washington d.c.": "DC", "las vegas": "NV", "honolulu": "HI",
    "jersey city": "NJ", "hoboken": "NJ", "princeton": "NJ", "stamford": "CT",
    "new haven": "CT", "madison, wi": "WI", "milwaukee": "WI", "omaha": "NE",
    "sacramento": "CA", "berkeley": "CA", "emeryville": "CA", "south san francisco": "CA",
    "el segundo": "CA", "pasadena": "CA", "culver city": "CA", "san mateo": "CA",
    "foster city": "CA", "burlingame": "CA", "san carlos": "CA", "cupertino": "CA",
    "huntsville": "AL", "birmingham, al": "AL", "boise": "ID", "albuquerque": "NM",
    "richmond, va": "VA", "herndon": "VA", "chantilly": "VA", "bethesda": "MD",
    "rockville": "MD", "columbia, md": "MD", "louisville": "KY", "new orleans": "LA",
    "oklahoma city": "OK", "tulsa": "OK", "des moines": "IA", "madison": "WI",
}  # fmt: skip

# Country name / alias (lowercase) -> ISO 3166-1 alpha-2.
COUNTRIES: dict[str, str] = {
    "united states": "US", "united states of america": "US", "usa": "US", "u.s.a.": "US",
    "u.s.": "US", "america": "US",
    "canada": "CA", "mexico": "MX", "méxico": "MX", "brazil": "BR", "brasil": "BR",
    "argentina": "AR", "chile": "CL", "colombia": "CO", "peru": "PE", "uruguay": "UY",
    "costa rica": "CR", "guatemala": "GT", "panama": "PA", "dominican republic": "DO",
    "ecuador": "EC", "venezuela": "VE", "bolivia": "BO", "paraguay": "PY", "jamaica": "JM",
    "united kingdom": "GB", "uk": "GB", "u.k.": "GB", "england": "GB", "scotland": "GB",
    "wales": "GB", "northern ireland": "GB", "great britain": "GB", "ireland": "IE",
    "germany": "DE", "deutschland": "DE", "france": "FR", "spain": "ES", "españa": "ES",
    "portugal": "PT", "italy": "IT", "italia": "IT", "netherlands": "NL",
    "the netherlands": "NL", "belgium": "BE", "luxembourg": "LU", "switzerland": "CH",
    "austria": "AT", "denmark": "DK", "sweden": "SE", "norway": "NO", "finland": "FI",
    "iceland": "IS", "poland": "PL", "czech republic": "CZ", "czechia": "CZ",
    "slovakia": "SK", "hungary": "HU", "romania": "RO", "bulgaria": "BG", "greece": "GR",
    "croatia": "HR", "serbia": "RS", "slovenia": "SI", "estonia": "EE", "latvia": "LV",
    "lithuania": "LT", "ukraine": "UA", "turkey": "TR", "türkiye": "TR", "cyprus": "CY",
    "malta": "MT", "bosnia and herzegovina": "BA", "north macedonia": "MK", "albania": "AL",
    "moldova": "MD", "belarus": "BY", "russia": "RU", "armenia": "AM", "azerbaijan": "AZ",
    "israel": "IL", "united arab emirates": "AE", "uae": "AE", "saudi arabia": "SA",
    "qatar": "QA", "egypt": "EG", "morocco": "MA", "nigeria": "NG", "kenya": "KE",
    "south africa": "ZA", "ghana": "GH", "rwanda": "RW", "ethiopia": "ET", "tunisia": "TN",
    "jordan": "JO", "lebanon": "LB", "bahrain": "BH", "kuwait": "KW", "oman": "OM",
    "pakistan": "PK", "india": "IN", "sri lanka": "LK", "bangladesh": "BD", "nepal": "NP",
    "china": "CN", "hong kong": "HK", "taiwan": "TW", "japan": "JP", "south korea": "KR",
    "korea": "KR", "singapore": "SG", "malaysia": "MY", "indonesia": "ID",
    "philippines": "PH", "thailand": "TH", "vietnam": "VN", "viet nam": "VN",
    "australia": "AU", "new zealand": "NZ", "kazakhstan": "KZ", "uzbekistan": "UZ",
    "georgia (country)": "GE", "algeria": "DZ", "cayman islands": "KY", "eswatini": "SZ",
    "swaziland": "SZ", "kosovo": "XK", "france, metropolitan": "FR",
}  # fmt: skip

# ISO 3166-1 alpha-2, and XK. A two-letter hint outside this list is not a country.
_ISO = (
    "AD AE AF AG AI AL AM AO AQ AR AS AT AU AW AX AZ BA BB BD BE BF BG BH BI BJ BL BM BN BO BQ BR "
    "BS BT BV BW BY BZ CA CC CD CF CG CH CI CK CL CM CN CO CR CU CV CW CX CY CZ DE DJ DK DM DO DZ "
    "EC EE EG EH ER ES ET FI FJ FK FM FO FR GA GB GD GE GF GG GH GI GL GM GN GP GQ GR GS GT GU GW "
    "GY HK HM HN HR HT HU ID IE IL IM IN IO IQ IR IS IT JE JM JO JP KE KG KH KI KM KN KP KR KW KY "
    "KZ LA LB LC LI LK LR LS LT LU LV LY MA MC MD ME MF MG MH MK ML MM MN MO MP MQ MR MS MT MU MV "
    "MW MX MY MZ NA NC NE NF NG NI NL NO NP NR NU NZ OM PA PE PF PG PH PK PL PM PN PR PS PT PW PY "
    "QA RE RO RS RU RW SA SB SC SD SE SG SH SI SJ SK SL SM SN SO SR SS ST SV SX SY SZ TC TD TF TG "
    "TH TJ TK TL TM TN TO TR TT TV TW TZ UA UG UM US UY UZ VA VC VE VG VI VN VU WF WS XK YE YT ZA "
    "ZM ZW"
)
ISO_CODES = frozenset(_ISO.split())

# Three-letter codes, read only in capitals after a comma ("Nova Lima, BRA").
ALPHA3 = {
    "ARG": "AR", "AUS": "AU", "BRA": "BR", "CAN": "CA", "CHE": "CH", "CHL": "CL", "CHN": "CN",
    "COL": "CO", "CRI": "CR", "DEU": "DE", "DNK": "DK", "ESP": "ES", "FRA": "FR", "GBR": "GB",
    "HKG": "HK", "KWT": "KW", "LTU": "LT", "NOR": "NO", "TWN": "TW",
    "IND": "IN", "IRL": "IE", "ISR": "IL", "ITA": "IT", "JOR": "JO", "JPN": "JP", "KOR": "KR",
    "KSA": "SA", "MEX": "MX", "NLD": "NL", "PHL": "PH", "POL": "PL", "PRT": "PT", "QAT": "QA",
    "SGP": "SG", "ZAF": "ZA",
}  # fmt: skip

NON_US_CITIES: dict[str, str] = {
    "london": "GB", "manchester": "GB", "edinburgh": "GB", "cambridge, uk": "GB",
    "bristol": "GB", "belfast": "GB", "glasgow": "GB", "leeds": "GB", "dublin": "IE",
    "cork": "IE", "toronto": "CA", "vancouver": "CA", "montreal": "CA", "montréal": "CA",
    "ottawa": "CA", "calgary": "CA", "waterloo": "CA", "edmonton": "CA", "kitchener": "CA",
    "berlin": "DE", "munich": "DE", "münchen": "DE", "hamburg": "DE", "frankfurt": "DE",
    "cologne": "DE", "paris": "FR", "lyon": "FR", "amsterdam": "NL", "rotterdam": "NL",
    "utrecht": "NL", "the hague": "NL", "eindhoven": "NL", "brussels": "BE", "zurich": "CH",
    "zürich": "CH", "geneva": "CH", "lausanne": "CH", "vienna": "AT", "copenhagen": "DK",
    "stockholm": "SE", "gothenburg": "SE", "oslo": "NO", "helsinki": "FI", "madrid": "ES",
    "barcelona": "ES", "valencia": "ES", "lisbon": "PT", "porto": "PT", "milan": "IT",
    "rome": "IT", "warsaw": "PL", "krakow": "PL", "kraków": "PL", "wroclaw": "PL",
    "wrocław": "PL", "gdansk": "PL", "prague": "CZ", "brno": "CZ", "budapest": "HU",
    "bucharest": "RO", "cluj-napoca": "RO", "sofia": "BG", "athens": "GR", "zagreb": "HR",
    "belgrade": "RS", "tallinn": "EE", "riga": "LV", "vilnius": "LT", "kyiv": "UA",
    "kiev": "UA", "lviv": "UA", "istanbul": "TR", "tel aviv": "IL", "tel aviv-yafo": "IL",
    "jerusalem": "IL", "haifa": "IL", "herzliya": "IL", "dubai": "AE", "abu dhabi": "AE",
    "riyadh": "SA", "cairo": "EG", "lagos": "NG", "nairobi": "KE", "cape town": "ZA",
    "johannesburg": "ZA", "bangalore": "IN", "bengaluru": "IN", "hyderabad": "IN",
    "pune": "IN", "mumbai": "IN", "new delhi": "IN", "delhi": "IN", "gurgaon": "IN",
    "gurugram": "IN", "noida": "IN", "chennai": "IN", "kolkata": "IN", "ahmedabad": "IN",
    "karachi": "PK", "lahore": "PK", "islamabad": "PK", "colombo": "LK", "dhaka": "BD",
    "beijing": "CN", "shanghai": "CN", "shenzhen": "CN", "hangzhou": "CN", "taipei": "TW",
    "tokyo": "JP", "osaka": "JP", "seoul": "KR", "manila": "PH", "makati": "PH",
    "cebu": "PH", "jakarta": "ID", "kuala lumpur": "MY", "bangkok": "TH",
    "ho chi minh city": "VN", "hanoi": "VN", "sydney": "AU", "melbourne": "AU",
    "brisbane": "AU", "perth": "AU", "auckland": "NZ", "wellington": "NZ",
    "mexico city": "MX", "ciudad de méxico": "MX", "guadalajara": "MX", "monterrey": "MX",
    "são paulo": "BR", "sao paulo": "BR", "rio de janeiro": "BR", "florianópolis": "BR",
    "buenos aires": "AR", "santiago": "CL", "bogotá": "CO", "bogota": "CO",
    "medellín": "CO", "medellin": "CO", "lima": "PE", "montevideo": "UY",
    "san josé, costa rica": "CR", "tbilisi": "GE", "batumi": "GE", "kutaisi": "GE",
    "yerevan": "AM", "almaty": "KZ",
}  # fmt: skip

# Regions abroad with the two letters of a US state, as written after a known city.
FOREIGN_REGIONS = {
    ("amsterdam", "NH"), ("utrecht", "UT"), ("perth", "WA"), ("chennai", "TN"),
    ("florianópolis", "SC"), ("milan", "MI"), ("barcelona", "CT"), ("madrid", "MD"),
    ("lagos", "LA"),
}  # fmt: skip

# Two letters that are a US state and a country as well, written after a city of that country.
# Only with the code: "Cali" or "London" alone says nothing about Colombia or Canada.
CITIES_WITH_CODE: dict[str, frozenset[str]] = {
    "DE": frozenset({
        "stuttgart", "düsseldorf", "dusseldorf", "duesseldorf", "leipzig", "dresden", "nuremberg",
        "nürnberg", "hannover", "bonn", "essen", "dortmund", "karlsruhe", "mannheim", "heidelberg",
        "bremen", "aachen", "freiburg", "jena", "potsdam", "köln", "koln", "walldorf",
        "ingolstadt", "wolfsburg", "augsburg", "ulm", "regensburg", "münster", "darmstadt",
        "erlangen"}),
    "IN": frozenset({
        "kochi", "jaipur", "indore", "coimbatore", "thiruvananthapuram", "trivandrum",
        "chandigarh", "mohali", "lucknow", "nagpur", "vadodara", "surat", "bhubaneswar",
        "visakhapatnam", "mysore", "mysuru", "mangalore", "goa", "faridabad", "nashik", "bhopal",
        "patna", "vijayawada", "madurai", "kozhikode", "ghaziabad", "navi mumbai", "thane"}),
    "IL": frozenset({
        "tel-aviv", "tel aviv yafo", "ramat gan", "petah tikva", "petach tikva", "herzeliya",
        "netanya", "beer sheva", "be'er sheva", "ra'anana", "raanana", "kfar saba",
        "hod hasharon", "rehovot", "yokneam", "caesarea", "rishon lezion", "holon", "bnei brak",
        "rosh haayin", "ashdod"}),
    "CO": frozenset({"cali", "barranquilla", "cartagena", "bucaramanga", "pereira"}),
    "MA": frozenset({"casablanca", "rabat", "tangier", "marrakesh", "marrakech"}),
    "CA": frozenset({
        "mississauga", "markham", "brampton", "hamilton", "quebec city", "québec city",
        "winnipeg", "halifax", "surrey", "burnaby", "victoria", "regina", "saskatoon", "laval",
        "gatineau", "oakville", "guelph", "vaughan", "kelowna", "london"}),
    "AR": frozenset({"cordoba", "córdoba", "rosario", "mendoza", "la plata"}),
    "ID": frozenset({"bandung", "surabaya", "bali", "yogyakarta"}),
    "PA": frozenset({"panama", "panama city"}),
    "MT": frozenset({"valletta", "sliema", "st. julians", "st julians"}),
    "AL": frozenset({"tirana"}), "MD": frozenset({"chisinau", "chișinău"}),
    "TN": frozenset({"tunis"}), "AZ": frozenset({"baku"}),
}  # fmt: skip
# Provinces and states abroad: they say the country before any two letters after them do.
# "NL" and "PE" stand for the Netherlands and Peru as well, so they are not in here.
_PROVINCE_CODES = {"ON": "CA", "QC": "CA", "BC": "CA", "AB": "CA", "MB": "CA", "NS": "CA",
                   "NB": "CA", "NSW": "AU", "QLD": "AU"}  # fmt: skip
_PROVINCE = re.compile(
    r"\b(?:(?P<CA>ontario|qu[eé]bec|british columbia|alberta|manitoba|saskatchewan|nova scotia"
    r"|new brunswick(?!,? (?:nj|new jersey)\b)|newfoundland)|(?P<AU>new south wales|queensland"
    r"|tasmania))\b",
    re.IGNORECASE,
)
_ONTARIO_IN_CALIFORNIA = re.compile(r"^ontario,\s*(?:ca|california)\b", re.IGNORECASE)

# Region words: definitely not US-only, but no single country.
NON_US_REGIONS = ("emea", "apac", "latam", "europe", "asia", "africa", "middle east", "oceania")
NON_US_REGION_CODE = "XX"

_SPLIT = re.compile(r"\s*(?:;|\||\n| / | or |•)\s*", re.IGNORECASE)
_US_MARKER = re.compile(
    r"(?<![a-z])(?:united states|u\.s\.a\.?|usa|u\.s\.)(?![a-z])"
    r"|(?-i:(?<![A-Za-z])US(?![A-Za-z]))"
    r"|\bus[- ](?:remote|based|only|east|west|central)\b"
    r"|\b(?:remote|anywhere)[ ,\-–(]*(?:in the )?us\b",
    re.IGNORECASE,
)
_STATE_CODE = re.compile(r",\s*([A-Z]{2,3})\b(?![a-z])")
_WORD_BOUNDARY_CACHE: dict[str, re.Pattern[str]] = {}

_HINTS: dict[str, str] = {
    "us": "US", "usa": "US", "united states": "US", "united states of america": "US",
    "uk": "GB", "georgia": "GE", "eu": NON_US_REGION_CODE, "european union": NON_US_REGION_CODE,
}  # fmt: skip


def _word(term: str) -> re.Pattern[str]:
    pat = _WORD_BOUNDARY_CACHE.get(term)
    if pat is None:
        pat = re.compile(r"(?<![\w])" + re.escape(term) + r"(?![\w])", re.IGNORECASE)
        _WORD_BOUNDARY_CACHE[term] = pat
    return pat


def normalize_country_hint(hint: str) -> str | None:
    h = hint.strip().lower()
    if not h:
        return None
    for name in (h, h.replace(".", "")):  # "U.S.A" and "U.S." as well
        if name in _HINTS:
            return _HINTS[name]
        if name.upper() in ISO_CODES:
            return name.upper()
        if name in COUNTRIES:
            return COUNTRIES[name]
    return None


def split_locations(text: str) -> list[str]:
    return [s for s in (p.strip(" ,-–") for p in _SPLIT.split(text or "")) if s]


def _first_named(low: str, names: dict[str, str]) -> tuple[str, str] | None:
    """The name that comes first in the text (the longer one of two at the same place)."""
    hits = [(m.start(), -len(n), n) for n in names if (m := _word(n).search(low))]
    return (min(hits)[2], names[min(hits)[2]]) if hits else None


def _comes_first(low: str, name: str, other: str) -> bool:
    a, b = _word(name).search(low), _word(other).search(low)
    return a is not None and (b is None or a.start() <= b.start())


def _city_and_country(seg: str) -> str | None:
    """ "San Jose, Costa Rica": two parts, and the second one is a country and nothing else.
    "Singapore, Australia" is a list of two countries: the first one counts."""
    parts = [p.strip() for p in _PREFIX.sub("", seg).split(",")]
    if len(parts) == 1:
        return ALPHA3.get(parts[0])
    if len(parts) != 2:
        return None
    if country := COUNTRIES.get(parts[1].lower()):
        return COUNTRIES.get(parts[0].lower(), country)
    # "Jakarta, IND" is written so by a real board: a known city says more than its code.
    code = ALPHA3.get(parts[1])
    return NON_US_CITIES.get(parts[0].lower(), code) if code else None


_PREFIX = re.compile(
    r"^\s*(?:remote|hybrid|on[- ]?site|in[- ]office)\s*(?:[-–:,(/]|\bin\b)\s*", re.IGNORECASE
)
_AMERICAS = re.compile(r"\b(?:north|south|central|latin) america\b")
_NOT_A_PLACE = re.compile(r"\b(?:georgia|remote|hybrid|on[- ]?site|in[- ]office)\b")


def _georgia(low: str) -> str | None:
    """ "Georgia" is the US state when another place stands next to it ("Savannah, Georgia"),
    the country next to one of its cities. Alone, or with "remote", it is not known."""
    city = _first_named(low, NON_US_CITIES)
    if city and city[1] == "GE":
        return "GE"
    rest = _NOT_A_PLACE.sub("", low)
    return "US" if re.search(r"[^\W\d_]{2,}", rest) else None


def _province(seg: str) -> str | None:
    """ "Markham, Ontario, CA", "Sydney, New South Wales, Australia": the country of the province,
    unless a US state is named before it ("Virginia - Remote, Toronto, Ontario")."""
    m = _PROVINCE.search(seg)
    if m is None or _ONTARIO_IN_CALIFORNIA.search(_PREFIX.sub("", seg)):
        return None
    before = seg[: m.start()].lower()
    if any(_word(name).search(before) for name in US_STATE_NAMES):
        return None
    if any(c.group(1) in US_STATES for c in _STATE_CODE.finditer(seg[: m.start()])):
        return None
    return m.lastgroup


def classify_segment(segment: str) -> str | None:
    """Return an ISO-2 country code, ``XX`` for a non-US region, or None (unknown)."""
    seg = segment.strip()
    if not seg:
        return None
    low = seg.lower()
    if _US_MARKER.search(seg):
        return "US"
    if abroad_state := _province(seg):
        return abroad_state
    for m in _STATE_CODE.finditer(seg):
        code = m.group(1)
        if code in _PROVINCE_CODES:
            return _PROVINCE_CODES[code]
        if code in US_STATES:
            town = _PREFIX.sub("", low[: m.start()]).rpartition(",")[2].strip()
            if town in CITIES_WITH_CODE.get(code, ()):
                return code
            # "Berlin, DE" / "Toronto, CA" / "Bangalore, IN": after a city of that country the
            # code is the country, not a state. After any other city it is the state.
            abroad = _first_named(low[: m.start()], NON_US_CITIES)
            if abroad and (abroad[1] == code or (abroad[0], code) in FOREIGN_REGIONS):
                return abroad[1]
            return "US"
    if _word("new england").search(low):  # the region around Boston, not England
        return "US"
    for name in US_STATE_NAMES:
        if name != "georgia" and _word(name).search(low):
            return "US"
    if _word("georgia").search(low):
        return _georgia(low)
    if country := _city_and_country(seg):
        return country
    us_city, city = _first_named(low, US_CITIES), _first_named(low, NON_US_CITIES)
    if us_city and (city is None or _comes_first(low, us_city[0], city[0])):
        return "US"
    if _AMERICAS.search(low):  # "Latin America" names no single country, least of all the US
        return NON_US_REGION_CODE
    found = (None if us_city else _first_named(low, COUNTRIES)) or city
    if found:
        return found[1]
    for region in NON_US_REGIONS:
        if _word(region).search(low):
            return NON_US_REGION_CODE
    return None


def job_countries(locations: Iterable[str], hints: Iterable[str] = ()) -> set[str]:
    """All countries a job is open in (empty set = unknown)."""
    out: set[str] = set()
    for hint in hints:
        code = normalize_country_hint(hint)
        if code:
            out.add(code)
    for text in locations:
        for seg in split_locations(text):
            code = classify_segment(seg)
            if code:
                out.add(code)
    return out


_REMOTE_WORD = re.compile(r"\bremote\b|\banywhere\b|\bwork from home\b|\bwfh\b", re.I)
_HYBRID_WORD = re.compile(r"\bhybrid\b", re.I)
_PAREN = re.compile(r"\s*\((?:remote|hybrid|on[- ]?site)[^)]*\)\s*", re.IGNORECASE)
_STATE_SUFFIX = re.compile(
    r"^(?P<city>[A-Za-zÀ-ÿ .'\-]+?),\s*(?P<st>[A-Z]{2}|[A-Za-z .]+?)"
    r"(?:,\s*(?:US|USA|United States))?$"
)

# What boards write after the state: "Red Oak, TX.", "Dublin, CA (HQ)", "Meridian, ID 83642",
# "Arvada, CO - US", "Hayward, CA -  Onsite", "Washington, DC - Secret clearance required".
_AFTER_STATE = re.compile(
    r"\s*(?:\.|\([^)]*\)|\s\d{5}(?:-\d{4})?|,?\s+(?:USA?|United States(?: of America)?)|\s+HQ"
    r"|\s*[-–]\s*(?:USA?|hybrid|on-?site|[^,;]*clearance required))\s*$",
    re.IGNORECASE,
)
_CITY_NAMES = {  # one city, one name
    "new york city": "New York", "nyc": "New York", "washington dc": "Washington",
    "washington, dc": "Washington",
}  # fmt: skip


@dataclass(frozen=True, slots=True)
class ParsedLocation:
    country_code: str | None
    state_code: str | None
    city: str | None
    remote_text: str | None  # "remote" / "hybrid" when the location string says so


# Names of a state that are as often the city.
_STATE_OR_CITY = ("new york", "washington", "la")


def _city_and_state(core: str, names: dict[str, str]) -> tuple[str | None, str | None]:
    """ "Austin, TX" -> ("Austin", "TX"); a state on its own has no city."""
    if m := _STATE_SUFFIX.match(core):
        st = m.group("st").strip()
        code = st if st in US_STATES else US_STATE_NAMES.get(st.lower())
        if code:
            city = m.group("city").strip()
            if names and st.lower() in _STATE_OR_CITY:  # "San Francisco, New York": two cities
                if city.lower() in NON_US_CITIES and code == "NY":  # "London, New York"
                    return "New York", code
                code = US_CITIES.get(city.lower(), code)
            return names.get(city.lower(), city), code
    return None, US_STATE_NAMES.get(core.lower())


def _without_tail(core: str) -> str:
    for _ in range(3):
        shorter = _AFTER_STATE.sub("", core).strip(" -–,")
        if not shorter or shorter == core:
            break
        core = shorter
    return core


def parse_location(location: str | None, country_hint: str | None = None) -> ParsedLocation:
    """Primary location string → country / US state / city (+ remote words)."""
    text = (location or "").strip()
    # The places of remote jobs have a decision of their own (D-029): read as they were.
    remote = bool(_REMOTE_WORD.search(text))
    if not remote:
        text = text.replace("’", "'")
    remote_text = None
    if _HYBRID_WORD.search(text):
        remote_text = "hybrid"
    elif remote:
        remote_text = "remote"
    parts = split_locations(text)
    first = parts[0] if parts else ""  # e.g. "-" or " / " split into nothing
    country = classify_segment(first) if first else None
    if country is None and "georgia" in first.lower():  # "Georgia; Illinois; New York"
        country = "US" if any(classify_segment(p) == "US" for p in parts[1:]) else None
    hint = normalize_country_hint(country_hint) if country_hint else None
    core = _PAREN.sub(" ", _PREFIX.sub("", first)).strip(" -–,")
    if core.lower() in COUNTRIES:  # a country and nothing else: no field says it better
        country = COUNTRIES[core.lower()]
    elif hint and not (hint == NON_US_REGION_CODE and country):
        country = hint
    state = city = None
    if country == "US" and core:
        names = {"nyc": "New York", "new york city": "New York"} if remote else _CITY_NAMES
        city, state = _city_and_state(core, {} if remote else names)
        if state is None and not remote:
            short = _without_tail(core)
            if short.lower() not in ("washington", "new york"):  # the state or the city?
                city, state = _city_and_state(short, names)
            if state is None and len(parts) == 3 and core.upper() in ("US", "USA"):
                state = US_STATE_NAMES.get(parts[1].lower())  # "US | Illinois | Chicago"
                city = parts[2] if state else None
        if state is None:
            low = core.lower()
            named = [n for n in US_CITIES if _word(n).search(low)]
            if named and not remote:  # "San Francisco, New York": the first one named
                first_city = _first_named(low, US_CITIES)
                named = [first_city[0]] if first_city else named
            if named:
                name = named[0]
                state = US_CITIES[name]
                if name not in ("bay area", "sf bay area", "silicon valley"):
                    city = names.get(name) or name.split(",")[0].title()
        if city and city.lower() in ("remote", "us", "usa", "united states", "anywhere"):
            city = None
    elif country and country not in ("US", NON_US_REGION_CODE) and core:
        head = core.split(",")[0].strip()
        if head.lower() in NON_US_CITIES:
            city = head
    return ParsedLocation(country, state, city, remote_text)
