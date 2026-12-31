"""Where a remote job may be done from, as the text of its ad says it.

A board's place field often says more than the ad allows: "Remote - United States" stands above
"candidates must reside in one of the following states". Of 134 remote jobs drawn by lot on
31 Dec 2026, the first place of the board was wrong or not the whole answer for 23.

This module reads the ad in memory, sentence by sentence. **No sentence leaves it.** What leaves
is a list of short marks, one for each sentence that can speak of where one lives:

* ``=US|CA``            the whole sentence was understood: these areas, nothing else;
* ``~US``               the right to work there, or its citizenship, is asked for;
* ``-0123456789ab=US``  a line that holds nothing but names of places;
* ``+0123456789ab=US``  a wish ("Austin preferred"), not a condition;
* ``$0123456789ab=CA``  the pay for this job in these countries: it may be open there too;
* ``?0123456789ab=US``  not understood: a person has to read it. ``!`` instead of ``?``: with a
  word such as "only", "except", "hybrid" or "time zone" in it, or a name that no list knows.

The twelve characters are a fingerprint of the board and the sentence, so that a reader can note
once what a sentence means and find it again the next day. The names behind "=" are codes out of
lists in this file and in `geo.py`: ``US``, ``US-TX``, ``CA-Ontario``, ``R:EMEA`` (a region),
``T:GB:london`` (a town), ``T:US-MD:?`` (a town that no list knows), ``Z:East Coast``, ``W`` (the
world). A sentence without a mark cannot say where one lives; the words that decide
this were tried on 48,237 sentences of 823 boards.
"""

from __future__ import annotations

import hashlib
import html
import re
from collections.abc import Iterable
from functools import lru_cache
from itertools import pairwise

from jobpipe.geo import COUNTRIES, NON_US_CITIES, US_CITIES, US_STATES
from jobpipe.second_look import asks_for_a_reader

RULES = 1  # goes up with every change that can change a mark
MAX_MARKS = 40
MAX_SENTENCE = 700
MAX_AD = 500_000  # the longest of 10,124 ads had 20,274 letters of text

# ---------------------------------------------------------------- names of places

_MORE_COUNTRIES = {
    "AD": "andorra", "AF": "afghanistan", "AO": "angola", "AU": "australian", "BA": "bosnia",
    "BB": "barbados", "BF": "burkina faso", "BI": "burundi", "BJ": "benin", "BM": "bermuda",
    "BN": "brunei", "BR": "brazilian", "BS": "bahamas", "BT": "bhutan", "BW": "botswana",
    "BZ": "belize", "CA": "canadian", "CD": "democratic republic of the congo",
    "CI": "ivory coast|côte d'ivoire|cote d'ivoire", "CM": "cameroon", "CU": "cuba",
    "CV": "cape verde", "DE": "german", "ES": "spanish", "FJ": "fiji", "FR": "french",
    "GA": "gabon", "GB": "british|the uk|the united kingdom|united kindgdom|u.k",
    "GD": "grenada", "GI": "gibraltar", "GL": "greenland", "GM": "gambia", "GY": "guyana",
    "HN": "honduras", "HT": "haiti", "IE": "irish|republic of ireland", "IM": "isle of man",
    "IN": "indian", "IQ": "iraq", "IR": "iran", "KG": "kyrgyzstan", "KH": "cambodia",
    "KR": "republic of korea", "LA": "laos", "LI": "liechtenstein", "LR": "liberia",
    "LS": "lesotho", "LY": "libya", "MC": "monaco", "ME": "montenegro", "MG": "madagascar",
    "ML": "mali", "MM": "myanmar", "MN": "mongolia", "MO": "macau|macao", "MR": "mauritania",
    "MU": "mauritius", "MV": "maldives", "MW": "malawi", "MX": "mexican", "MZ": "mozambique",
    "NA": "namibia", "NE": "niger", "NI": "nicaragua", "NL": "dutch", "PG": "papua new guinea",
    "PH": "the philippines", "PL": "polish", "PS": "palestine", "SC": "seychelles",
    "SD": "sudan", "SL": "sierra leone", "SM": "san marino", "SN": "senegal", "SO": "somalia",
    "SR": "suriname", "SS": "south sudan", "SV": "el salvador", "SY": "syria", "TG": "togo",
    "TJ": "tajikistan", "TL": "timor-leste", "TM": "turkmenistan", "TT": "trinidad and tobago",
    "TZ": "tanzania", "UG": "uganda",
    "US": "u.s|u.s.a|the us|the usa|the united states|unites states|america",
    "YE": "yemen", "ZM": "zambia", "ZW": "zimbabwe",
}  # fmt: skip
_PARTS = {
    "GB-England": "england", "GB-Scotland": "scotland", "GB-Wales": "wales",
    "GB-NorthernIreland": "northern ireland", "CA-Ontario": "ontario",
    "CA-Quebec": "quebec|québec", "CA-BritishColumbia": "british columbia",
    "CA-Alberta": "alberta", "CA-Manitoba": "manitoba", "CA-Saskatchewan": "saskatchewan",
    "CA-NovaScotia": "nova scotia", "CA-NewBrunswick": "new brunswick",
    "CA-Newfoundland": "newfoundland", "CA-PrinceEdwardIsland": "prince edward island",
    "AU-NewSouthWales": "new south wales",
    "AU-Queensland": "queensland", "AU-Victoria": "victoria", "AU-Tasmania": "tasmania",
    "AU-SouthAustralia": "south australia", "AU-WesternAustralia": "western australia",
    "AU-AustralianCapitalTerritory": "australian capital territory",
}  # fmt: skip
_REGIONS = {
    "R:EMEA": "emea", "R:Europe": "europe|european", "R:EU": "european union",
    "R:Western Europe": "western europe", "R:Eastern Europe": "eastern europe",
    "R:DACH": "dach", "R:Nordics": "nordics|nordic", "R:Benelux": "benelux",
    "R:Baltics": "baltics", "R:Middle East": "middle east", "R:MENA": "mena",
    "R:Africa": "africa|african", "R:Americas": "americas|the americas|amer",
    "R:North America": "north america|north american|northern america|namer",
    "R:LATAM": "latam|latin america|latam region|latin american",
    "R:South America": "south america|south american", "R:Central America": "central america",
    "R:APAC": "apac|asia pacific|asia-pacific", "R:Asia": "asia|asian",
    "R:Southeast Asia": "southeast asia|south east asia|south-east asia",
    "R:Oceania": "oceania", "R:ANZ": "australia and new zealand",
    "W": "worldwide|globally|anywhere in the world",
    "Z:Lower 48": "lower 48|continental us|continental u.s.|continental united states"
    "|contiguous us|contiguous u.s.|contiguous united states",
    "Z:East Coast": "east coast", "Z:West Coast": "west coast",
    "Z:Midwest": "midwest|mid-west|mid west",
    "Z:Northeast": "northeast", "Z:Southeast": "southeast", "Z:Southwest": "southwest",
    "Z:Northwest": "northwest", "Z:Pacific Northwest": "pacific northwest",
    "Z:Scandinavia": "scandinavia|scandinavian", "Z:Iberia": "iberia|iberian",
    "Z:Caribbean": "caribbean", "Z:Balkans": "balkans",
    "Z:Gulf": "gcc countries|gcc region|gulf states",
    "Z:New England": "new england", "Z:Mid-Atlantic": "mid-atlantic", "Z:Tri-state": "tri-state",
}  # fmt: skip
_CITY_WORDS = {
    "T:US-NY:new york city": "new york city|nyc",
    "T:US-CA:bay area": "bay area|san francisco bay area|silicon valley",
    "US-NY": "new york|new york state", "US-WA": "washington state",
    "US-DC": "d.c.|washington dc|washington, dc|washington d.c.|washington, d.c.",
}  # fmt: skip
# Words that mean something else in most ads ("mobile", "reading", "cork"), and Jordan.
_NOT_NAMES = {"jordan", "cork", "hamburg", "lima", "georgia (country)", "france, metropolitan"}


def _name_table() -> dict[str, str]:
    table = {name: code for name, code in COUNTRIES.items() if len(name) > 3 or "." in name}
    table |= {name.lower(): f"US-{code}" for code, name in US_STATES.items()}
    table |= {name: f"T:{code}:{name}" for name, code in NON_US_CITIES.items()}
    table |= {name: f"T:US-{code}:{name}" for name, code in US_CITIES.items()}
    for group in (_MORE_COUNTRIES, _PARTS, _REGIONS, _CITY_WORDS):
        table |= {name: code for code, names in group.items() for name in names.split("|")}
    return {name: code for name, code in table.items() if name not in _NOT_NAMES}


NAMES = _name_table()
_ANY_NAME = "|".join(sorted((re.escape(n) for n in NAMES), key=len, reverse=True))
_WORDS = re.compile(rf"(?i)(?<![\w-])(?:{_ANY_NAME})(?![\w])")
# Written in capitals only: "us" and "la" are words.
_CAPITALS = {
    "US": "US", "USA": "US", "UK": "GB", "EU": "R:EU", "UAE": "AE", "EMEA": "R:EMEA",
    "APAC": "R:APAC", "APJ": "R:APAC", "LATAM": "R:LATAM", "AMER": "R:Americas",
    "NAM": "R:North America", "NAMER": "R:North America", "ANZ": "R:ANZ", "DACH": "R:DACH",
    "MENA": "R:MENA", "NYC": "T:US-NY:new york city", "SF": "T:US-CA:san francisco",
    "LA": "T:US-CA:los angeles", "DC": "US-DC",
}  # fmt: skip
_CAPS = re.compile(
    r"\b(?:U\.S\.A?\.?|USA|US|U\.K\.?|UK|EU|UAE|EMEA|APAC|APJ|LATAM|AMER|NAM|NAMER|ANZ|DACH|MENA"
    r"|NYC|SF|LA|DC)\b(?!\$)"  # "US$500" is an amount
)
_STATE = (
    r"(?:A[KLRZ]|C[AOT]|D[CE]|FL|GA|HI|I[ADLN]|K[SY]|LA|M[ADEINOST]|N[CDEHJMVY]|O[HKR]|PA|RI"
    r"|S[CD]|T[NX]|UT|V[AT]|W[AIVY])"
)
_STATES = re.compile(
    rf"(?<![\w-]){_STATE}(?:\s*(?:,|/|&|;|\band\b|\bor\b|,\s*and|,\s*or)\s*{_STATE})+(?![\w])"
)
_ONE_STATE = re.compile(_STATE)
_TOWN_STATE = re.compile(rf"\b((?:[A-Z][\w.'-]*\s){{0,2}}[A-Z][\w.'-]*),\s*({_STATE})\b")
_IN_BRACKETS = re.compile(rf"\(({_STATE})\)")
_PROVINCE_OF = {
    "ON": "CA-Ontario", "QC": "CA-Quebec", "BC": "CA-BritishColumbia", "AB": "CA-Alberta",
    "MB": "CA-Manitoba", "SK": "CA-Saskatchewan", "NS": "CA-NovaScotia", "NB": "CA-NewBrunswick",
    "NL": "CA-Newfoundland", "PE": "CA-PrinceEdwardIsland",
}  # fmt: skip
_PROVINCE = rf"(?:{'|'.join(_PROVINCE_OF)})"
_PROVINCES = re.compile(
    rf"\b{_PROVINCE}\b(?=\s*(?:,|/|&|and|or)\s*\b{_PROVINCE}\b)|(?<=, )(?:ON|QC|BC|AB)\b"
)


# A town that stands in no list of ours keeps its name to itself: "Jane Roe, MD" looks the same.
NO_NAME = "?"


def _towns(sentence: str, known: dict[int, tuple[int, str]]) -> list[tuple[int, str]]:
    """In "Waltham, MA" a town is meant and not all of Massachusetts; "Texas, CA" is two states.
    ``known``: where a known name ends, with its start and its code; a name that turns out to be
    a town ("New York, NY") is changed there."""
    out: list[tuple[int, str]] = []
    for m in _TOWN_STATE.finditer(sentence):
        word, state = m[1], m[2]
        start, code = known.get(m.end(1), (m.start(1), ""))
        if re.fullmatch(_STATE, word.split()[-1]) or any(
            begin <= m.start(2) < end for end, (begin, _) in known.items()
        ):
            continue  # a list of codes, or a name that holds the code ("Arlington, VA")
        if not code or code.startswith("T:") or code == f"US-{state}":
            if not code.startswith(f"T:US-{state}:"):
                name = sentence[start : m.end(1)].lower() if code else NO_NAME
                known[m.end(1)] = (start, "")
                out.append((start, f"T:US-{state}:{name}"))
        else:
            out.append((m.start(2), f"US-{state}"))
    return out


Span = tuple[int, int, str]  # where a name starts and ends, and its code
# "Fluent German is a must": a language, and no country.
_LANGUAGE = re.compile(
    r"\b(?:fluen\w+|languages?|speak\w*|spoken|written|bilingual|native|proficien\w+"
    r"|business[- ]level|translat\w+)\b",
    re.IGNORECASE,
)
_LANGUAGES = frozenset({"german", "spanish", "french", "dutch", "polish", "irish"})


@lru_cache(maxsize=200_000)
def _spans(sentence: str) -> tuple[Span, ...]:
    known = {  # "I" with a dot matches "i", and its small letter is none of ours
        m.end(): (m.start(), code)
        for m in _WORDS.finditer(sentence)
        if (code := NAMES.get(m[0].lower()))
    }
    towns = _towns(sentence, known)
    found = [(start, end, code) for end, (start, code) in known.items() if code]
    found += [(start, start + len(code.split(":")[-1]), code) for start, code in towns]
    lists = [m.span() for m in _STATES.finditer(sentence)]
    for a, b in lists:
        found += [(m.start(), m.end(), f"US-{m[0]}") for m in _ONE_STATE.finditer(sentence, a, b)]
    for m in _CAPS.finditer(sentence):
        code = _CAPITALS.get(m[0].replace(".", ""))
        if code and not any(a <= m.start() < b for a, b in lists):  # "TX, AR, or LA"
            found.append((m.start(), m.end(), code))
    found += [(m.start(1), m.end(1), f"US-{m[1]}") for m in _IN_BRACKETS.finditer(sentence)]
    found += [(m.start(), m.end(), _PROVINCE_OF[m[0]]) for m in _PROVINCES.finditer(sentence)]
    if _LANGUAGE.search(sentence):
        found = [x for x in found if sentence[x[0] : x[1]].lower() not in _LANGUAGES]
    return tuple(sorted(found))


def names(sentence: str) -> tuple[str, ...]:
    """The places that a sentence names, as codes, each once and in the order of the text."""
    return tuple(dict.fromkeys(code for _, _, code in _spans(sentence)))


_NAMED = re.compile(rf"(?<![\w-])(?i:{_ANY_NAME})(?:\s*,\s*{_STATE}\b)?(?![\w])")


def _without_names(sentence: str, blank: str) -> str:
    for pattern in (_NAMED, _STATES, _TOWN_STATE, _IN_BRACKETS, _PROVINCES, _CAPS):
        sentence = pattern.sub(blank, sentence)
    return sentence


# ---------------------------------------------------------------- the text, cut into sentences

_SCRIPT = re.compile(r"(?is)<(script|style)\b.*?(</\1>|\Z)")
_BREAK = re.compile(
    r"(?i)<(?:br|/?(?:p|div|li|ul|ol|dl|dt|dd|h\d|tr|td|th|table|section|blockquote))\b[^<>]*>"
)
_TAG = re.compile(r"<[/!?A-Za-z][^<>]*>")  # "travel <10%, team >5" is no tag
_SPACE = re.compile(r"[^\S\n]+|[\u200b\ufeff]+")
_ADDRESS = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63})+")  # it can name a person
_SAME = str.maketrans(
    {"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-", "•": "\n"}
    | dict.fromkeys("\u2010\u2011\u2012\u2212", "-")
    | {"\u00ad": "", "İ": "I", "ı": "i", "ſ": "s", "\u212a": "K", "\u212b": "Å"}
)
_FLAG = re.compile("[\U0001f1e6-\U0001f1ff]{2}")  # two letters that a screen shows as one flag
_FLAGS = {code: name.title() for name, code in reversed(COUNTRIES.items()) if "(" not in name}
_POINT = re.compile(r"\b([NSW])\.?\s+(?=(?:Carolina|Dakota|Virginia)\b)")
_POINTS = {"N": "North ", "S": "South ", "W": "West "}
_SHORT = re.compile(
    r"(?i)\b(U\.S\.A|U\.S|U\.K|D\.C|Inc|Ltd|Co|Corp|e\.g|i\.e|etc|vs|St|No|approx|incl|a\.m|p\.m"
    r"|Dr|Mr|Ms|Mrs|Mt|Ft)\."
)
_END = re.compile(r"(?<=[.!?;])\s+(?=[A-Z\"'(*\d])")


_HEADS_A_LIST = re.compile(
    r"^(?=.{4,70}$)(?:\W*(?:\w+\s+){0,2}locations?\W*$"
    r"|.*\b(?:locations?|where|hir(?:e|ing)|open|resid\w+|live|states|countries|regions?|exclud\w+"
    r"|not in|remote(?:ly)?|based|eligible|people|candidates|restrictions?)\b.*:\s*$"
    r"|.*\b(?:not|people|residents|open|live|based|hire|remotely)\s+(?:in|of|from)$)",
    re.IGNORECASE,
)


def _country_of(flag: re.Match[str]) -> str:
    code = "".join(chr(ord(letter) - 0x1F1A5) for letter in flag[0])
    return f" {_FLAGS.get(code, code)} "


def _no_script(found: re.Match[str]) -> str:
    if not found[2]:
        raise ValueError("a script without an end: what stands behind it would be lost")
    return " "


def sentences(description: str | None) -> list[str]:
    """The lines and sentences of an ad, HTML or plain, escaped once or twice, without its mail
    addresses. An ad that is too long, or broken so that a part of it would be lost, is an error:
    nobody has read it."""
    if not description:
        return []
    if len(description) > MAX_AD:
        raise ValueError(f"an ad of {len(description)} characters")
    escaped = "&lt;" in description and not _TAG.search(description)  # Greenhouse sends it so
    text = html.unescape(description) if escaped else description
    if _TAG.search(text):
        text = text.replace("\n", " ")  # what it is in HTML; in a plain text it ends a line
    text = _TAG.sub("", _BREAK.sub("\n", _SCRIPT.sub(_no_script, text)))
    text = _ADDRESS.sub(" ", html.unescape(text).translate(_SAME))
    text = _FLAG.sub(_country_of, text)
    text = _POINT.sub(lambda m: _POINTS[m[1]], _SPACE.sub(" ", text))
    out: list[str] = []
    heading, room = "", 0  # the lines below a heading that may belong to it
    for line in text.split("\n"):
        clean = " ".join(line.split())
        if len(clean) < 2:
            continue
        if heading and (len(clean) <= 3 or (room and len(clean) < 60 and not may_say_where(clean))):
            out.append(f"{heading}: {clean}")  # "We hire in:", and below it "TX"
            room -= len(clean) > 3
            continue
        kept = _SHORT.sub("\\1\x01", clean)
        out += [s for part in _END.split(kept) if (s := part.replace("\x01", ".").strip())]
        if _HEADS_A_LIST.search(clean):
            heading, room = clean.rstrip(" :."), 3 if clean.endswith((":", "in", "of")) else 1
        elif len(clean) >= 60 or not names(clean):
            heading = ""
        else:
            room = 0
    return out


# A wide and cheap net, so that nine sentences in ten are never looked at again.
_NET = re.compile(
    r"(?i)\b(?:resid(?:e|es|ing|ence|ents?|ency)|liv(?:e|es|ing)|domiciled?|based|locat(?:ed|ions?|e)"
    r"|relocat\w*|remote(?:ly)?|anywhere|home ?-?office|work(?:ing)? from|virtual|distributed"
    r"|on-?site|in-?office|in[- ]person|hybrid|commut\w*|offices?|headquarter\w*|hq|eligib\w*"
    r"|authori[sz]\w*|right to work|work permit|visas?|sponsor\w*|citizen\w*|clearance"
    r"|time ?zones?|hours|[ECMP][SD]?T|GMT|UTC|CES?T|BST|IST|states?|country|countries|region\w*"
    r"|province\w*|territor\w*|cit(?:y|ies)|area|metro|within|outside|employer of record|eor"
    r"|payroll|hire|hiring|jurisdiction\w*|local|nationwide|national|global\w*|international\w*"
    r"|worldwide|continental|proximity|airport|geographic\w*|conus|stateside|domestic|abroad"
    r"|dmv|dfw|socal|norcal|nova|pnw|rtp|msp|uki|gcc|cee|carolinas|dakotas|mason-dixon|building"
    r"|overseas|soil|tele(?:work|commut)\w*|wfh|rto|badge|locals?|attendance|presence|coast|hubs?"
    r"|plant|studio|labs?|sits?|sitting|overlap\w*|settled|stationed|sites?|in the bay|out of state"
    r"|exclud\w*|except|(?:mon|tues|wednes|thurs|fri)days?|days? (?:a|per) week|home"
    r"|(?:people|someone|somebody|anyone|candidates?|applicants?|persons?|folks|role|job|position)"
    r" (?:is |are )?(?:in|from|near|on|around|of|for)|move to|texans?|californians?|new yorkers?)\b"
    r"|remote|\(country\)"
)


_CODE_ALONE = re.compile(rf"(?<![\w&/-]){_STATE}(?![\w&])")


def may_say_where(sentence: str) -> bool:
    """False for a sentence that needs no second look."""
    return bool(_NET.search(sentence) or _CODE_ALONE.search(sentence) or names(sentence))


# ---------------------------------------------------------------- which sentences count

_X = re.VERBOSE | re.IGNORECASE
_PERSON = (
    r"(?:candidates?|applicants?|applications?|you(?:'re|'ll)?|individuals?|people|persons?|folks"
    r"|those|anyone|everyone|talent|employees?|hires?|team\s?members?|someone|contractors?"
    r"|consultants?|residents?|professionals?|colleagues?|they|who|he|she)"
)
_JOB = (
    r"(?:role|position|job|opportunity|opening|seat|vacancy|posting|requisition|this|it|work"
    r"|employment|contract|internship)"
)
_IS_AT = (
    r"(?:based|located|locate|situated|resid(?:e|es|ing|ents?)|liv(?:e|es|ing)|sit(?:s|ting)?"
    r"|domiciled|remote(?:ly)?|work(?:s|ing)?\s+(?:remote(?:ly)?|from|in|within|out\s+of|on-?site"
    r"|hybrid))"
)


# Words between two parts of a pattern. Every text can be cut into them in one way only: written
# as "gap, word, gap, word" with a dash in both, a line such as "This role ------------" in some
# old form took hours, and with it the whole day. "in-house" and "his/her" are one word here, or
# two where the second one is what the pattern looks for.
def _word(joint: str) -> str:
    return rf"\w++(?:[{joint}]++\w++)*+"


def _up_to(n: int) -> str:
    """A gap, and at most ``n`` words with the gaps behind them."""
    joint = "'’&./()-"
    word = rf"\W++{_word(joint)}"
    return (
        rf"(?:(?:{word}){{0,{n - 1}}}?\W++(?:\w++[{joint}]++)*?"
        rf"|(?:{word}){{{n}}}\W++)"
    )


_FOUR_WORDS = (  # at most four, at the head of a line
    rf"\W*+(?:(?:{_word("/&'’-")}\W++){{0,3}}?(?:\w++[/&'’-]++)*?"
    rf"|(?:{_word("/&'’-")}\W++){{4}})"
)

# A first look: any word that can have to do with where one works.
_FIRST = re.compile(
    r"""
    \b(?:resid(?:e|es|ing|ence|ency|ent|ents)|domiciled?)\b
  | \bliv(?:e|es|ing)\s+(?:and\s+work(?:ing)?\s+)?(?:in|within|near|close|closer|elsewhere|anywhere
      |outside|around|at|on|there|here|locally|across)\b
  | \b(?:must|should|need(?:s|ed)?\s+to|required\s+to|have\s+to|able\s+to|willing(?:ness)?\s+to
      |prefer(?:red|ence|ably)?|ideal(?:ly)?|requires?|expected\s+to|currently|already|to)\s+
      (?:\w+\s+){0,3}(?:be\s+)?(?:located|based|situated|sit|work(?:ing)?\s+(?:from|in|within
      |out\s+of|on-?site|remotely))\b
  | \b(?:located|based|working|work|remotely|remote|available|open|sits?|sitting|situated|anywhere
      |hybrid|on-?site|in-?office|in-?person|home-?based|field-?based|office)\b
  | -based\b | \bbased\s*:
  | \b(?:hir(?:e|es|ing)|employ(?:ing)?|recruit(?:ing)?|consider(?:ing|ed|ation)?|accept(?:ing)?
      |onboard(?:ing)?|support(?:ing)?\s+employment)\b
  | \b(?:eligib\w+|authori[sz]\w+|right\s+to\s+work|work\s+permit|visas?|sponsor\w*|citizen\w*
      |legally)\b
  | \blocations?\b | \b(?:relocat\w*|commut\w*|proximity|nearby|vicinity|local(?:ly)?|airport)\b
  | \b(?:only|exclusively|limited\s+to|restricted\s+to|except(?:ion|ions|ing)?|exclud\w+
      |not\s+(?:able|currently|available|open|hiring|accepting)|unable|cannot|outside)\b
  | \btime\s?-?zones?\b | \bterritor(?:y|ies)\b | \bregions?\b | \bstates?\s*: | \bfollowing\b
  | \b(?:candidates?|applicants?|applications?|individuals?|people|residents?|those|anyone|someone
      |talent)\s+(?:in|from|within|across|near|around|on)\b
    """,
    _X,
)
# A condition on where one lives that names no place.
_NAMELESS = re.compile(
    r"""
    \b(?:following|these|those|listed|approved|eligible|certain|select(?:ed)?|specific|some|many
      |most|all|other|any|registered|\d+|the|a|one\s+of(?:\s+the)?)\s+
      (?:u\.?s\.?\s+|canadian\s+|european\s+|eu\s+)?(?:states|countries|provinces|jurisdictions
      |territories|locations|locales|regions|cities|metros?|hubs?|metro\s+areas|markets
      |zip\s+codes|state|country|province|city)\b
  | \bwithin\s+(?:a\s+|an\s+)?(?:[\w-]+\s+){0,4}(?:miles?|mi|km|kilomet\w+|minutes?|mins?|hours?
      |commut\w+|driving|drive|distance|radius)\b
  | \b\d+\s*-?\s*(?:miles?|mi|km|minutes?|mins?|hours?)\s+(?:of|from|to|radius|drive|commute)\b
  | \b(?:commut(?:e|able|ing)|near|close\s+to|proximity\s+to|access\s+to)\s+(?:\w+\s+){0,3}
      (?:airport|office|hub|site|headquarters|hq|city)\b
  | \b(?:reside|residing|domiciled)\b | \blive\s+(?:in|within|near|close|locally)\b
  | \b(?:is|are|be|as|a|this|fully|currently)\s+(?:\w+\s+){0,2}(?:hybrid|on-?site|in-?office
      |in-?person|office-?based|office-?first)\b
  | \bhybrid\s+(?:role|position|schedule|model|work|policy|environment|opportunity|\(|-|:|with
      |from|in|at|basis|setup)
  | \b(?:\w+|\d)\s*(?:-|to|\+)?\s*\w*\s*days?\s*(?:a|per|each|/|in|on-?site|in-?office|from)\s*
      (?:the\s+)?(?:week|office|site|hub|month)\b
  | \brelocat(?:e|ing|ion)\b | \bhome\s+(?:country|state|location)\b
  | \blocation\s+(?:requirements?|restrictions?|eligib\w+|polic\w+)\b
  | \b(?:not|un)\s*(?:able|currently)?\s*(?:to\s+)?(?:hir(?:e|ing)|employ|consider)\b
    """,
    _X,
)
# Words of a condition. A sentence with one of them is never waved through by its subject alone.
_FIRM = re.compile(
    r"""
    \b(?:expected\s+to|authori[sz]ed|eligib\w*\s+to\s+work|right\s+to\s+work|citizen\w*
      |territor(?:y|ies)\s*:|in-?office|on-?site|hybrid|based\s+in|must|only|reside|residing
      |required|requires?|requirement|unable|cannot|not\s+(?:able|hir\w+|consider\w*|accept\w*
      |open|available|eligible|currently)|exclud\w+|except\w*|following|relocat\w+|willing\w*
      |prefer\w*|ideal\w*|commut(?:e|able|ing)|within
      |candidates?\s+(?:in|from|based|located|who|living)
      |applicants?\s+(?:in|from|based|located|who|living)|hiring|hire|this\s+(?:role|position|job
      |is)|the\s+(?:role|position)\s+is|open\s+to|limited\s+to|restricted|live|living|located\s+in
      |days?)\b
    """,
    _X,
)
_PAY = re.compile(
    r"[$£€]\s?\d|\b(?:salar(?:y|ies)|compensation|pay\s+(?:range|zone|band|transparency|scale|rate)s?"
    r"|base\s+pay|ote|on-target|wages?|remuneration|bonus(?:es)?|equity|usd|cad|gbp|eur)\b",
    re.IGNORECASE,
)
_LAW = re.compile(
    r"\b(?:fair\s+chance|criminal\s+(?:histor|record|background)\w*|convictions?|arrests?"
    r"|consumer\s+privacy|ccpa|cpra|gdpr|privacy|personal\s+(?:data|information)|data\s+protection"
    r"|e-?verify|equal\s+(?:employment\s+)?opportunit\w+|discriminat\w+|accommodations?|polygraph"
    r"|lie\s+detector|affirmative\s+action|protected\s+veteran|veteran\s+status|eeoc?|retention"
    r"|third[- ]party\s+recruiters?|recruit(?:ing|ment)\s+agenc\w+|scams?|recruitment\s+fraud"
    r"|phishing|background\s+checks?|export\s+control\w*|itar)\b",
    re.IGNORECASE,
)
_PERK = re.compile(
    r"\b(?:benefits?|401\s?\(?k\)?|insurance|pto|paid\s+time\s+off|holidays?|parental|stipends?"
    r"|rrsp|perks?|catered|lunch(?:es)?|snacks|commuter|wellness|medical|dental|vision|retirement"
    r"|(?:health|flexible)\s+(?:savings|spending|insurance|plans?)|savings\s+accounts?"
    r"|stock\s+(?:purchase|options?)|espp|financial\s+planning"
    r"|pension|reimburse\w*|allowance|off-?sites?|retreats?|summits?|co-?working|equipment|laptop"
    r"|home\s+office)\b",
    re.IGNORECASE,
)
_OURS = re.compile(
    r"\b(?:we|we're|we've|our|us|company|founded|headquartered|headquarters|hq|offices?|customers?"
    r"|clients?|users?|partners?|investors?|backed|funded|series\s+[a-f]|fortune|awards?|named"
    r"|recognized|best\s+(?:places?|workplaces?)|trusted\s+by"
    r"|global(?:ly)?\s+(?:leader|company|team|presence)|countries|presence|operat(?:e|es|ing|ions)"
    r"|serv(?:e|es|ing)|publicly\s+traded|nasdaq|nyse)\b",
    re.IGNORECASE,
)
_NOT_OURS = re.compile(
    r"\b(?:candidates?|applicants?|applications?|role|position|job|you(?:r|'ll|'re)?|remote(?:ly)?"
    r"|hybrid|on-?site|in-?office|in-?person|based)\b",
    re.IGNORECASE,
)
_YOURS = re.compile(
    r"\b(?:you|you'll|you're|your|candidates?|applicants?|applications?|role|position|job"
    r"|hir(?:e|ing)|employ(?:ees?|ment)?|based|locat(?:ed|ions?)|remote(?:ly)?|hybrid|on-?site"
    r"|in-?office|in-?person|territory|region|work\s+from|working\s+from)\b",
    re.IGNORECASE,
)
_FILL = re.compile(
    r"\b(?:remote(?:ly)?|hybrid|on-?site|in-?office|office|location(?:s|\(s\))?|based|only|or|and"
    r"|the|in|within|anywhere|from|home|work|area|city|state|states|region|usa?|friendly|first"
    r"|full[- ]time|flexible|primary|preferred|status|type|place|job|position|role|title"
    r"|department|team|country|greater|metro|metropolitan|time|zone|hq|headquarters)\b"
    r"|[^\w]|\d",
    re.IGNORECASE,
)
# A sentence that states where the person for this job lives, works from or may be hired.
_STATES_IT = re.compile(
    rf"""
    \b{_PERSON}\b{_up_to(9)}(?:{_IS_AT}|from|outside|in\s+(?:the|one|any|our|other|these|those
      |this|either|certain|select|specific|a|an|\W*[A-Z]))\b
  | \b{_JOB}\b{_up_to(12)}(?:remote(?:ly)?|based|located|open|available|hybrid|on-?site|onsite
      |in-?person|in-?office|office-?based|home-?based|field-?based|approved|eligible|restricted
      |limited|from|sits?|performed|within|requires?|can\s+be)\b
  | ^{_FOUR_WORDS}(?:locations?|location\s+requirements?|based|located|remote
      |remotely|hybrid|on-?site|onsite|in-?office|in-?person|reside|residency|live|lives|must|open
      |geograph\w*|territor(?:y|ies)|regions?|states?|countries|country|where|residents?)\b
  | \b(?:hir(?:e|es|ing)|recruit(?:ing)?|employ|onboard|accept(?:ing|ed)?|consider(?:ing|ed)?)\b
      {_up_to(7)}(?:in|from|within|across|outside|based|located|remote(?:ly)?|states?
      |countries|residing|living)\b
  | \b(?:prefer(?:red|ence|ences|ably)?|ideal(?:ly)?|strongly|priority)\b
  | \b(?:must|need\s+to|needs\s+to|required\s+to|have\s+to|able\s+to|willing(?:ness)?\s+to
      |expected\s+to|open\s+to|happy\s+to|comfortable)\b{_up_to(5)}(?:based|located|resid\w+
      |live|living|sit|relocat\w+|commut\w+|office|on-?site|onsite|in-?person|hybrid|within
      |work(?:ing)?\s+(?:from|in|within|out))\b
  | \b(?:relocat\w*|commut(?:e|ing|able|er)|domiciled|proximity|vicinity|airport
      |driving\s+distance|drive\s+of|radius)\b
  | \b(?:within|near|close\s+to|closer\s+to|around|nearby)\s+(?:[\w.-]+\s+){{0,5}}?(?:miles?|mi|km
      |kilomet\w+|minutes?|mins?|hours?|office|offices|hub|hubs|hq|headquarters|airport|metro|city
      |cities|area|location|locations|site)\b
  | \b(?:not|un)\s*(?:able|currently|open|hiring|available|eligible|considering|accepting)\b
      {_up_to(8)}(?:in|from|to\s+(?:hire|employ|consider|accept|residents?))\b
  | \b(?:only|except(?:ion|ions|ing|ed)?|exclud(?:e|es|ing|ed)|exclusions?|excluding|exclusively
      |limited\s+to|restricted\s+to|outside(?:\s+of)?|other\s+than)\b
  | \b(?:authori[sz]ed|authori[sz]ation|eligible|eligibility|right|legally|permitted|permit|visas?)
      \b{_up_to(6)}(?:work|employment|works)\b
  | \b(?:citizens?|citizenship|permanent\s+residen\w+|green\s+card)\b
  | \b(?:days?|x|times)\s*(?:a|per|each|/|in|on-?site|in-?office|from)\s*(?:the\s+)?(?:week|office
      |site|hub|month)\b | \b\d\s*(?:-|to)?\s*\d?\s*days?\b
  | \blocation\s+(?:requirements?|restrictions?)\b
  | \b(?:hybrid|in-?office|on-?site|onsite)\s+(?:role|position|work|schedule|model|policy
      |environment|requirement|expectation|expectations|setup|basis|opportunity|collaboration
      |culture|company|team)\b
  | \b(?:following|these|those|listed|approved|certain|select(?:ed)?|specific|registered|eligible
      |other|all\s+other|any|one\s+of)\s+(?:u\.?s\.?\s+)?(?:states|countries|provinces|locations
      |regions|cities|metros?|hubs?|areas|jurisdictions|state|country|time\s?zones?)\b
  | \btime\s?-?zones?\b | -based\s+(?:role|position|job|candidates?|applicants?|remote|opportunity
      |opening|only|employees?|individuals?|hire|hires|talent|person|contractors?|folks)
  | \bany(?:where)?\b{_up_to(4)}(?:in|within|across|country|state|location)\b
    """,
    _X,
)
# A place word right beside a name of a place says where, whatever the sentence is about.
_ONE_NAME = rf"(?:{_ANY_NAME}|U\.S\.A?\.?|USA|US|U\.K\.?|UK|EU|EMEA|APAC|LATAM|NYC|SF|DC|{_STATE})"
_BESIDE = re.compile(
    rf"""
    \b(?:based|located|locations?|remote(?:ly)?|reside|residing|live|living|sit|sitting|office
      |offices|hybrid|on-?site|in-?person|work|working|role|position|job)\b[\s,:|(–-]*
      (?:(?:in|out\s+of|from|within|across|near|at|on|to|for|be|either|our|the|of|anywhere|greater
      |any)\s+){{0,4}}{_ONE_NAME}(?![\w])
  | (?<![\w]){_ONE_NAME}[\s-]*(?:based|only|remote|office|hybrid|on-?site|residents?|location)\b
    """,
    _X,
)
# Plain words about where the person is. They count whatever else the sentence speaks of: "Perks:
# work from anywhere in the US", "the pay for this in-person role in Boston is".
_IN_A_NAME = (
    rf"(?:in|on|from|across|within|throughout|near|around)\s+(?:the\s+)?(?:greater\s+)?{_ONE_NAME}"
)
_PLAIN = re.compile(
    rf"""
    \banywhere\s+(?:with)?in\s+(?:the\s+)?{_ONE_NAME}(?![\w])
  | \b(?:in-?person|on-?site|in-?office|office-?based|hybrid)\s+(?:role|position|job)\b
  | \bonly\s+(?:able\s+to\s+)?(?:accept|consider|hir(?:e|ing)|employ)\w*\b
  | \bapplications?\s+(?:only\s+)?(?:from|for)\s+(?:candidates|applicants|those|people|individuals
      |residents|anyone)\b
  | \bhir(?:e|ing)\s+(?:\w+\s+){{0,3}}?{_IN_A_NAME}(?![\w]) | \bhire\b[^.;]{{0,60}}\bwherever\b
  | \b(?:hiring|seeking|looking\s+for|searching\s+for)\s+(?:an?|our|for\s+an?)\s+
      (?:(?!to\b|who\b|that\b|with\b)[\w/&,().-]+\s+){{1,9}}?
      (?:based\s+)?{_IN_A_NAME}(?![\w])
  | \b(?:looking\s+for|seeking)\b[^.;]{{0,160}}\b{_IN_A_NAME}(?:\s+\w+)?\s+area\b
  | \b(?:to\s+be|being)\s+(?:based\s+|located\s+)?{_IN_A_NAME}(?![\w])
  | \bliv(?:e|es|ing)\s+(?:and\s+work(?:ing)?\s+)?(?:full[- ]time\s+|permanently\s+|primarily\s+)?
      {_IN_A_NAME}(?![\w])
  | \bopen\s+to\s+remote\s+hires\b
  | {_ONE_NAME}(?:\s+area|\s+based)?(?:\s+candidates|\s+applicants)?(?:\s+\w+ly)?\s+preferred\b
  | \b(?:positions|jobs|placements|placement\s+opportunities)\s+(?:available\s+)?
      {_IN_A_NAME}(?![\w])
    """,
    _X,
)
# Words that name no place of ours and can still shut somebody out: a home in a time zone, a job
# that its own tags call hybrid, an office in a town that no list knows. They always ask for a
# reader.
_ZONE = (
    r"(?:\btime\s?-?zones?\b|\b(?:eastern|central|mountain|pacific)\s+(?:standard\s+|daylight\s+)?"
    r"time\b|(?-i:\b(?:UTC|GMT)\b|\b(?:[ECMP][SD]?T|CES?T|BST|IST|SGT|AES?T)\b))"
)
_ASKS = re.compile(
    rf"""
    \b(?:based|located|situated|resid\w+|live|lives|living|sit|sits|sitting|home|must\s+be\s+in
      |candidates?|applicants?|people|hiring|remote(?:ly)?\s+(?:in|within|from))\b
      [^.;]{{0,70}}?{_ZONE}
  | {_ZONE}\s*(?:/\s*\w+\s*)?(?:based|only|residents?|required|requirements?|restrictions?)\b
  | \b(?:remote|location)\b\W{{1,5}}(?:\w+\W+){{0,2}}?{_ZONE}
  | \#\s?li[-_\s]?(?:hybrid|on-?site|(?:in-?)?office)\b
  | \bhybrid\W+(?:(?:or|and)\s+)?(?:remote|on-?site|in-?office|work(?:ing|place|er|ers)?|role
      |position|job|schedule|policy|basis|set-?up|employees|options?|opportunit\w+
      |arrangements?|permitted|pursuant|expectations?|requirements?|office)\b
  | \b(?:remote|on-?site|in-?office|office|work|location|position|role|job|setting|schedule|prefer)
      \W+(?:(?:or|and|is|a|be|for)\s+)?hybrid\b(?!\W+(?:cloud|multi|cust|cms|deliv|app|clien))
  | \b(?:arrangement|type|model|mode|style|workplace|format|status)s?\s*[:|–-]\s*hybrid\b
  | \bwork(?:s|ing)?\s+(?:\w+\s+){{0,3}}?in[-\s]person\s+(?:from|in|at|out\s+of)\b
  | \bon[-\s]?site\b[^.;]{{0,60}}?\b(?:daily\s+basis|(?:every|each)\s+day|\d\s*(?:-\s*\d\s*)?days)\b
  | \blocation-based\s+(?:requirements?|restrictions?|expectations?|eligib\w+)\b
  | \bwork(?:s|ed|ing)?\s+(?:\w+\s+){{0,2}}?(?:remotely\s+or\s+)?on-?site\s+(?:at\s+our|in\s+our)\b
  | \bremote(?:ly)?\s+or\s+on-?site\b
  | \b(?:based|located|work(?:s|ing)?|report(?:s|ing)?|on-?site|in-?person)\s+
      (?:\w+\s+){{0,2}}?(?:out\s+of|at|in|from)\s+(?:our|the)\s+(?-i:[A-Z])[\w.,' -]{{2,50}}?
      \b(?:offices?|headquarters|hq|facility|plant|site|lab|campus|hub|factory|warehouse)\b
    """,
    _X,
)
# "Where: remote, worldwide": a line that names the whole world.
_WHOLE_WORLD = re.compile(
    r"\W*+(?:(?:job|work|role)\s+)?(?:locations?\b\W*+)?(?:(?:100\s?%|fully|open)\s+)?"
    r"(?:remote(?:ly)?\b)?\W*+(?:from\s+)?(?:global(?:ly)?|worldwide|international(?:ly)?"
    r"|anywhere(?:\s+in\s+the\s+world)?)\b\W*+(?:remote\b)?\W*+",
    re.IGNORECASE,
)
# The pay for this job in another country: "France | Remote: salary range".
_PAY_FOR = re.compile(
    r"\b(?:remote|candidates?|applicants?|locations?|based|residents?|hires?|employees|team\s?members?"
    r"|outside|range|salary|pay|compensation)\b",
    re.IGNORECASE,
)
_LABEL = re.compile(
    rf"""
    ^\W*(?:\w+\s+){{0,2}}?locations?(?:\s*/\s*\w+|\s+\w+){{0,2}}\s*[:|-]
  | \((?:[^()]*\b)?(?:hybrid|on-?site|in-?office|in-?person|remote)\b[^()]*\)
  | \bjoin\s+(?:our|the)\b[^.;]{{0,80}}\bin\s+(?:our\s+|the\s+)?{_ONE_NAME}(?![\w])
    """,
    _X,
)
_IN_OFFICE = re.compile(
    r"\b(?:primarily|mostly|fully|an?)\s+(?:an?\s+)?(?:in-?office|in-?person|on-?site"
    r"|office-?(?:based|first|centric))\b"
    r"|\bfrom\s+(?:the|our)\s+[\w,. ]{2,60}\boffice\b"
    r"|\bin\s+(?:either\s+)?our\s+[\w,. ]{2,60}\boffices?\b",
    re.IGNORECASE,
)
_DEMAND = re.compile(
    r"\b(?:must|need\s+to|required\s+to|have\s+to)\s+(?:\w+\s+){0,4}?(?:be\s+)?(?:based|located"
    r"|live|reside|relocate|work\s+from|sit)\b"
    r"|\b(?:unable|not\s+able|not\s+currently|cannot|can't|not)\s+(?:\w+\s+){0,2}?(?:hir\w+|employ"
    r"|consider\w*|accept\w*)\b"
    r"|\b(?:hire|hiring|employ)\s+(?:\w+\s+){0,3}?(?:in|from|within|residents)\b"
    r"|\bfollowing\s+(?:states|countries|locations|provinces|cities)\b|\breside\s+in\b"
    r"|\bopen\s+to\s+(?:candidates|applicants|residents)"
    r"|\bonly\s+(?:open|available|consider|hir|accept)",
    re.IGNORECASE,
)
_LAW_ALWAYS = re.compile(
    r"\b(?:ccpa|cpra|consumer\s+privacy|gdpr|data\s+protection|fair\s+chance"
    r"|criminal\s+(?:histor|record|background)\w*|convictions?|arrests?|e-?verify|form\s+i-?9"
    r"|polygraph|lie\s+detector|personal\s+(?:data|information)"
    r"|privacy\s+(?:notice|policy|rights|statement)|equal\s+(?:employment\s+)?opportunit\w+"
    r"|sex,?\s+(?:sexual|gender|age|national)|protected\s+veteran|disabilit(?:y|ies))\b",
    re.IGNORECASE,
)
_PAY_ALWAYS = re.compile(
    r"[$£€]\s?\d|\b\d{2,3}[,.]?\d{3}\b"
    r"|\b(?:salary|pay|compensation|ote|wage|base)\s+(?:\w+\s+){0,2}?(?:range|ranges|band|bands"
    r"|zone|zones|details|scale|tier|tiers|transparency)\b"
    r"|\b(?:tax\s+withholding|market\s+data|compensation\s+for\s+candidates)\b",
    re.IGNORECASE,
)
_OFFICE_DAYS = re.compile(
    r"\b(?:\w+|\d)\s*(?:-|to|\+)?\s*\w*\s*(?:days?|x|times)\s*(?:a|per|each|/|in|on-?site"
    r"|in-?office|from)\s*(?:the\s+|our\s+|an\s+)?(?:week|office|site|hub|month)\b",
    re.IGNORECASE,
)
_MOVING_HELP = re.compile(
    r"\brelocation\s+(?:assistance|support|package|packages|benefits?|reimbursements?|expenses?"
    r"|coverage|bonus|statement|stipend|costs?)\b",
    re.IGNORECASE,
)
_MUST_MOVE = re.compile(
    r"\b(?:must|required?|willing\w*|able|need|expected)\s+(?:\w+\s+){0,3}?(?:relocat\w+)"
    r"|\brelocat(?:e|ing|ion)\s+(?:to|is\s+required|required)\b",
    re.IGNORECASE,
)
_TIME_SPAN = re.compile(
    r"\b(?:interviews?|hours\s+of\s+your\s+time|volunteer|response\s+time"
    r"|within\s+\d+\s*(?:hours?|minutes?|days?|weeks?|months?)\s+(?:of|after|from)?)\b",
    re.IGNORECASE,
)
_NOT_A_SPAN = re.compile(
    r"\b(?:commut|office|hub|airport|drive|driving|radius|live|reside|based|located)\w*",
    re.IGNORECASE,
)
_TRAVEL = re.compile(r"\btravel\w*\b", re.IGNORECASE)
_NOT_JUST_TRAVEL = re.compile(
    r"\b(?:based|located|live|living|reside|residing|airport|office\s+\d|hybrid|candidates?"
    r"|applicants?|remote|open\s+to|only)\b",
    re.IGNORECASE,
)
# "Health savings account (US only)": a perk, and nobody's home.
_NOT_JUST_A_PERK = re.compile(
    r"\b(?:remote(?:ly)?|hybrid|on-?site|in-?office|in-?person|based|located|reside|residing|live"
    r"|living|hir(?:e|ing)|role|position|job|candidates?|applicants?|offices?|relocat\w+|commut\w+"
    r"|work(?:ing)?\s+from|must|required?|requires|states|open\s+to|time\s?-?zones?|travel\w*"
    r"|in\s+the\s+field|ability\s+to)\b",
    re.IGNORECASE,
)
# "We have offices in Toronto": the company about itself. "This role is in Toronto" is not.
_SELF = re.compile(
    r"^\W*(?!(?:This|That|These|Those|The|You|Your|Candidates?|Applicants?|Employees?|Must|If|For"
    r"|It|An?|Ideally|Ideal|Please|Locations?|Positions?|Roles?|Work|Remote|Hybrid|Based|All|Any"
    r"|Individuals|Successful|Preferred|Open|Role|Team|Here|There|Some|Most|Many|Only|Because"
    r"|While|As|In|On|At|To|With|From|Note|However|Depending|Senior|Junior|Staff|Lead|Head"
    r"|Director|Manager)\b)"
    r"(?:We|We're|We've|Our|[A-Z][\w.&'-]*(?:\s+(?:for|of|and|&|[A-Z][\w.&'-]*)){0,3})\s+"
    r"(?:\w+\s+){0,3}?(?:are|is|was|were|have|has|had|offices?|headquarters|headquartered|founded"
    r"|operates?|serves?)\b"
)
_ABOUT_YOU = re.compile(
    r"\b(?:you|candidates?|applicants?|role|position|hiring|hire|employ|looking\s+for|seeking"
    r"|office\s+(?:\d|days)|in-?office|in-?person|days)\b",
    re.IGNORECASE,
)
# "If you reside in California, read our privacy notice": who reads it, not who may apply.
_NOTICE = re.compile(
    r"\W*(?:if\s+you|for\s+(?:all\s+)?(?:residents|candidates|applicants|roles)|residents\s+of"
    r"|depending\s+on|pursuant\s+to)\b",
    re.IGNORECASE,
)
# "If you live near our office, you come in three days a week" closes no place to anybody;
# "Employees must live near our office" does.
_IF_NEAR = re.compile(
    r"^(?!.*\b(?:only|must\s+(?:live|reside|be\s+(?:based|located))|is\s+(?:a\s+must|required))\b)\W*(?:if\s+you|when\s+you"
    r"|for\s+(?:those|folks|employees|people|candidates|anyone|team\s?members)"
    r"|(?:those|folks|employees|team\s?members)\s+(?:who|that|living|located|based))\b[^.]{0,80}"
    r"\b(?:near|close|around|live\s+in|based\s+in|located\s+in|located\s+near|in\s+(?:our|the))\b"
    r"[^.]{0,90}\b(?:office|hub|hq|headquarters|co-?working)",
    re.IGNORECASE,
)
_WISH = re.compile(
    r"\b(?:prefer(?:red|ence|ences|ably)?|ideally|a\s+plus|bonus\s+points|nice\s+to\s+have"
    r"|high\s+interest)\b",
    re.IGNORECASE,
)
_HARD = re.compile(
    r"\b(?:must|only|required?|requires|requirement|needs?\s+to|have\s+to|has\s+to|unable|cannot"
    r"|not\s+(?:able|hir\w+|consider\w*"
    r"|accept\w*|open|available|eligible)|exclud\w+|except\w*|following|limited|restricted"
    r"|ideal\s+candidates?|relocat\w+|commut\w+|within\s+\d+|miles|or\s+(?:be\s+)?(?:based|located)"
    r"|\d\s*(?:\+|-\s*\d)?\s*(?:days|x)\b|hybrid|in-?office|on-?site|in-?person)\b",
    re.IGNORECASE,
)
# One wish and nothing beside it. Between two names of its list; from its word to the first name
# ("a preference for applicants who live in"); from the last name to its word ("Utah and Ohio are
# strongly preferred"); and what may stand before such names.
_HARD_WISH = re.compile(
    r"\b(?:certain|select|some)\s+states"
    r"|\bopen\s+to\s+(?:candidates|applicants)\s+(?:based|located|living)\s+(?:in|on)\s+the\s+"
    r"(?:east|west)|;",
    re.IGNORECASE,
)
_IN_A_LIST = re.compile(  # no bracket and no dash: "Texas (Austin preferred)" are two parts
    r"(?:[\s,/&.)'’]|\b(?:and|or|the|areas?|region|metros?|metropolitan|greater|nearby)\b)*",
    re.IGNORECASE,
)
_TO_THE_NAMES = re.compile(
    r"\W{0,3}(?:(?!(?:and|but|also|or|if|while|though|although)\b)[\w'’/-]+:?\s+){0,14}\(?",
    re.IGNORECASE,
)
_FROM_THE_NAMES = re.compile(
    r"[\s)-]*(?:(?:based|areas?|region|metro|candidates?|applicants?|locations?|is|are|be|a|big|strong"
    r"|strongly|highly|slightly)\s+)*",
    re.IGNORECASE,
)
_UP_TO_NAMES = re.compile(
    r"\b(?:(?:based|located|living|residing|being|candidates?|applicants?)\s+)*"
    r"(?:(?:in|near|from|on|within|or)\s+){0,3}(?:the\s+)?(?:greater\s+)?$",
    re.IGNORECASE,
)
# Words that can turn a sentence whose names look right: "anywhere, also outside the US", "in
# the US, near an airport", "Upper Midwest United States", "the Eastern time zone (US)".
_TWIST = re.compile(
    r"\btime\s?-?zones?\b|\bairports?\b|\bnear(?:by|\s?-?shore)?\b|\bclose\s+to\b|\boutside\b"
    r"|\bbeyond\b|\bmainland\b|\band/or\b|\bconsidered\b|\belsewhere\b|\bhubs?\b|\bmetro\w*\b"
    r"|\bsurrounding\b|\b(?:specific|certain|approved|select|various)\b"
    r"|\b(?:upper|lower|northern|southern|eastern|western|north|south|east|west|mid)\b"
    r"|(?-i:\b(?:[ECMP][SD]?T|GMT|UTC|CES?T|BST|IST|AES?T)\b)",
    re.IGNORECASE,
)
# "Based in Smallville or remote in the US": a place that stands in no list of ours.
_STRANGER = re.compile(
    r"\b(?:based|located|live|living|reside|residing|remote(?:ly)?|offices?|position|role|hybrid"
    r"|on-?site|work(?:ing)?)\s+(?:\w+\s+){0,2}?(?:in|near|from|around|of|within)\s+"
    r"(?:(?:the|our|downtown|greater)\s+)?(?-i:[A-Z][a-z]+)",
    re.IGNORECASE,
)
_REMOTE_TAG = re.compile(r"#\s?li[-_\s]?remote\b", re.IGNORECASE)
_OFFICE_TAG = re.compile(r"#\s?li[-_\s]?(?:on-?site|(?:in-?)?office)\b", re.IGNORECASE)
_YOU_THERE = re.compile(r"\b(?:you|expected|role|position)\b", re.IGNORECASE)


_VERB = re.compile(r"\b(?:is|are|be|must|can|may|we|not)\b", re.IGNORECASE)


def _only_names(sentence: str) -> bool:
    """Nothing but names of places and words such as "remote" or "location", and no statement."""
    return (
        len(sentence) < 120
        and not _VERB.search(sentence)
        and not _FILL.sub("", _without_names(sentence, ""))
    )


_LETTERS = re.compile(r"[^\W\d_]")
_NOT_A_PLACE = re.compile(
    r"\b(?:tiers?|zones?|ote|pay|salary|ranges?|base|offices?|hubs?|employees|benefits|holidays|covers?"
    r"|about|why|teams?|entit(?:y|ies)|laws?|act|travel\w*|knowledge|licen[sc]\w*|experience|expenses?"
    r"|customers?|engineers|operations|regulated|pto|with|fluen\w*|languages?)\b|[$£€]\s?\d",
    re.IGNORECASE,
)


def _mostly_names(sentence: str) -> bool:
    """A short line of places with a word that nobody foresaw: "Leeds, York or Hull (Team)"."""
    if len(sentence) >= 120 or _VERB.search(sentence) or _NOT_A_PLACE.search(sentence):
        return False
    rest = len(_LETTERS.findall(_FILL.sub("", _without_names(sentence, " "))))
    return rest <= 0.45 * len(_LETTERS.findall(sentence))


def _about_something_else(s: str) -> bool:
    """Pay, law, perks or the company, without a word of a condition."""
    if _FIRM.search(s):
        return False
    if _PAY.search(s) or _LAW.search(s) or _PERK.search(s):
        return True
    return bool(_OURS.search(s) and not _NOT_OURS.search(s)) or not _YOURS.search(s)


def _harmless_all_the_same(s: str) -> bool:
    """Families that stay harmless with a firm word in them."""
    if _LAW_ALWAYS.search(s) and _NOTICE.match(s):
        return True
    if _DEMAND.search(s):
        return False
    if _SELF.search(s) and not _ABOUT_YOU.search(s):
        return True
    return bool(
        _LAW_ALWAYS.search(s)
        or (_PERK.search(s) and not _NOT_JUST_A_PERK.search(s))
        or (_PAY_ALWAYS.search(s) and not _OFFICE_DAYS.search(s))
        or (_MOVING_HELP.search(s) and not _MUST_MOVE.search(s))
        or (_TIME_SPAN.search(s) and not _NOT_A_SPAN.search(s))
    )


def _counts(s: str, named: tuple[str, ...]) -> bool:
    """True when the sentence can say where one may live."""
    if _PLAIN.search(s) and not _LAW_ALWAYS.search(s):
        return True
    if not _FIRST.search(s) and not _NAMELESS.search(s):
        return False
    label = bool(named) and bool(_LABEL.search(s))
    in_office = bool(_IN_OFFICE.search(s)) and not _IF_NEAR.search(s)
    if _about_something_else(s) and (
        _LAW_ALWAYS.search(s) or not (label or (in_office and _YOU_THERE.search(s)))
    ):
        return False
    if label or in_office:
        return True
    if _harmless_all_the_same(s):
        return False
    if named and _BESIDE.search(s):
        return True
    just_travel = _TRAVEL.search(s) and not _NOT_JUST_TRAVEL.search(s) and not _DEMAND.search(s)
    return not just_travel and bool(_STATES_IT.search(s))


# ---------------------------------------------------------------- the marks

# A sentence made of nothing but these words and names of places can be read as a whole.
_KNOWN = frozenset(
    re.findall(
        r"\S+",
        """this that is are be been being can will may an a the our we we're were you you'll your
    role position job opportunity opening seat full-time full time part-time contract permanent
    employee remote remotely fully completely entirely 100% % open available to for of candidate
    candidates applicants applicant individuals people talent employees based located locate living
    live lives
    residing reside resides resident residents currently presently in within across throughout from
    anywhere any and or must be only who that which where work working works worked performed hiring
    hire hired accepting considering consider applications eligible location locations position's
    requirements requirement type one following states state us u.s. u.s countries country either
    both home sit sits candidates' greater area areas status at time please note it it's as
    home-based field-based need needs should required physically legally authorized""",
    )
)
_WORD = re.compile(r"[A-Za-z%0-9'’.-]+")
_RIGHT_TO_WORK = re.compile(r"\blegally\b|\bauthori[sz]ed\b", re.IGNORECASE)
_LIVES = re.compile(r"\b(?:located|based|resid\w+|live|living)\b", re.IGNORECASE)
# The right to work in a country, its citizenship, its export rules: they ask for a country, and
# not for a home in it.
_PAPERS = re.compile(
    r"\b(?:authori[sz](?:ed|ations?)|eligib(?:le|ility)|permitted|legally|entitled|right|permit)\b"
    r"[^;]{0,60}\bwork(?:ing|s)?\b"
    r"|\bwork\s+(?:authori[sz]ation|permit|visa|eligibility)\b|\bemployment\s+eligibility\b"
    r"|\b(?:citizens?|citizenship|(?:u\.?s\.?|foreign)\s+persons?|security\s+clearance)\b"
    r"|\bexport\s+(?:control|authori[sz]ation)s?\b",
    re.IGNORECASE,
)
_NOT_PAPERS = re.compile(
    r"\b(?:located|based|resid(?:e|es|ing|ence|ency)|live|lives|living|remote(?:ly)?|hybrid"
    r"|on-?site|in-?office|in-?person|offices?|commut\w+|relocat\w+|states\s*:|following\s+(?:states"
    r"|countries|locations)|hir(?:e|ing)\s+(?:in|from|within)|time\s?-?zones?|open\s+to|territory"
    r"|region|only\s+(?:in|from|within)|outside|performed|homes?|states|payroll|address|presence"
    r"|visits?|come\s+in|get\s+to|daily|weekly|(?:days|times)\s+a\s+week|every\s+(?:day|week))\b",
    re.IGNORECASE,
)
_PERMANENT = re.compile(r"\bpermanent\W+residen(?:ts?|cy|ce)\b", re.IGNORECASE)
# "For Colorado based applicants" stands above a notice; "For this role, we ..." is about the job.
_HEADING = re.compile(r"\W*for\b(?!\s+this\s+(?:role|position|job)\b)", re.IGNORECASE)
_TURNS = re.compile(r"\bexcept|\bnot\b|\boutside\b|\beither\b.*\boffice", re.IGNORECASE)
_SAYS_WHERE = re.compile(
    r"\b(?:remote(?:ly)?|based|located|reside|residing|live|living|open|must|hiring|applicants?"
    r"|candidates?|only|anywhere|work(?:ing)?|position|role)\b",
    re.IGNORECASE,
)


# "in the US, only in these states: TX", "in the United States and reside in Ohio"
_THEN = re.compile(
    r"(?:\W|\b(?:and|in|within|states?|the|following|resid(?:e|es|ing)|one|of|these|only|located"
    r"|based|currently|be|candidates)\b)*",
    re.IGNORECASE,
)
_COMMA = re.compile(r"[\s,(]*")


_AROUND = re.compile(r"\b(?:greater|area)\b", re.IGNORECASE)


_FOREIGN = re.compile(r"(?!US|CA$|R:|Z:|T:US|W$)")  # another country, or a part or a town of it


_WASHINGTON_STATE = re.compile(r"\bWA\b|(?i:washington\s+state|state\s+of\s+washington)")


def _two_meanings(s: str, named: tuple[str, ...]) -> bool:
    """Washington beside Maryland or Virginia is the city; Georgia beside Armenia the country;
    "CA, DE" or "IN, IL" can be states or countries."""
    codes = set(named)
    city = {"US-WA", "US-MD", "US-VA", "US-DC", "US-DE", "US-NY"}
    if "US-WA" in codes and len(codes) > 1 and codes <= city and not _WASHINGTON_STATE.search(s):
        return True
    if "US-GA" in codes and any(_FOREIGN.match(code) for code in codes):
        return True
    lands = {"US-CA", "US-DE", "US-IN", "US-IL"}  # Canada, Germany, India, Israel
    return len(codes) > 1 and codes <= lands and all(b - a == 2 for a, b, _ in _spans(s))


def _home(code: str) -> str:
    """The country of a part or a town: US for US-TX, US-TX for T:US-TX:austin."""
    return code.split(":")[1] if code.startswith("T:") else code.partition("-")[0]


def _settled(s: str) -> tuple[str, ...] | None:
    """The areas of a sentence that was understood to the last word. A country beside parts of it
    is dropped where the words say that the parts are meant ("Ontario, Canada", "in the US and
    located in Utah"); None where they do not ("California or anywhere in the US")."""
    spans = _spans(s)
    codes = {code for _, _, code in spans}
    drop: set[str] = {"US"} & codes if "Z:Lower 48" in codes else set()
    for whole in codes - drop:
        if whole[1:2] == ":":
            if len(codes) > 1 and whole[0] in "RZ" and whole != "Z:Lower 48":
                return None  # a region beside other names: "the Americas (US, Canada)"
            continue
        parts = [x for x in spans if x[2] != whole and _lies_in(x[2], whole)]
        if parts:
            if not _parts_are_meant(s, [x for x in spans if x[2] == whole], parts):
                return None
            drop.add(whole)
    return tuple(code for code in names(s) if code not in drop)


def _parts_are_meant(s: str, wholes: list[Span], parts: list[Span]) -> bool:
    first, last = min(parts), max(parts)
    if len(wholes) == 1 and wholes[0][0] >= last[1]:
        return bool(_COMMA.fullmatch(s[last[1] : wholes[0][0]]))
    if len(wholes) == len(parts) and all(
        a[1] <= b[0] and _COMMA.fullmatch(s[a[1] : b[0]])
        for a, b in zip(parts, wholes, strict=True)
    ):
        return True  # "Nashville, Tennessee or Memphis, Tennessee"
    if any(x[2].startswith("T:") for x in parts) or wholes[-1][1] > first[0]:
        return False
    return bool(_THEN.fullmatch(s[wholes[-1][1] : first[0]]))


def _lies_in(code: str, whole: str) -> bool:
    while code != (up := _home(code)):
        if up == whole:
            return True
        code = up
    return False


# Every word is known, and still the sentence is not about where the person for this job lives:
# a question, a heading above something else; where the staff is; a second way out ("or remote");
# the terms for people who live there ("must be full-time"); "US time"; one office of several.
_NOT_WHOLE = re.compile(
    r"\?|:\W*$|^\W*(?:please\s+)?note\b.*\bfor\b|\bworking\s+in\b.*\bmust\b"
    r"|\bpeople\s+(?:who|you)\s+work\s+for\b|\bworking\s+for\b"
    r"|\bor\s+(?:be\s+)?(?:(?:fully|100%|completely|entirely)\s+)?(?:remote(?:ly)?|anywhere)\b"
    r"|\b(?:remote(?:ly)?|anywhere),?\s+or\b|\banywhere\s+and\b"
    r"|\b(?:our|one\s+of|the)\s+(?:\w+\s+)?locations?\s+(?:in|at)\b"
    r"|(?<!full)(?<!part)(?<!this)[\s-]time\b(?!\s+(?:employee|position|role|job|remote))"
    r"|\b(?:may|might|could)\s+(?:only\s+)?be\s+(?:open|available)\b|\bas\s+an?\b|\bas\s+contract"
    r"|\b(?:resid\w+|living|live|located|based)\b.*\b(?:must\s+be|are|will\s+be|hired)\s+"
    r"(?:hired\s+)?(?:full|part|contract|permanent|employee)",
    re.IGNORECASE,
)


_STAFF = re.compile(r"\b(?:employees|people|individuals|talent)\b", re.IGNORECASE)
_FOR_YOU = re.compile(
    r"\b(?:must|only|need|required?|should|open|hir(?:e|ing)|accepting|consider(?:ing)?|eligible)\b",
    re.IGNORECASE,
)


def _whole(s: str, named: tuple[str, ...]) -> tuple[str, tuple[str, ...]] | None:
    """The areas of a sentence that was understood to the last word, behind "="; behind "~" where
    it asks for the right to work."""
    if not named or len(s) > 420 or _HEADING.match(s) or s.count("[") != s.count("]"):
        return None  # "Based in: [OPEN - Europe" is a form that nobody filled in
    if _AROUND.search(s) and not all(code.startswith("T:") for code in named):
        return None  # "in the Washington, DC area" reaches into Maryland and Virginia
    if _NOT_WHOLE.search(s) or _two_meanings(s, named):
        return None
    if _STAFF.search(s) and not _FOR_YOU.search(s):
        return None  # "Our people live in Ohio and Utah"
    for word in _WORD.findall(_without_names(s, " ")):
        if word.strip(".-") and not {word.lower(), word.strip(".-'’").lower()} & _KNOWN:
            return None
    if _RIGHT_TO_WORK.search(s):
        return None if _LIVES.search(s) else ("~", named)
    if not _SAYS_WHERE.search(s) or _TURNS.search(s):
        return None
    areas = _settled(s)
    return ("=", areas) if areas else None


_BESIDE_A_WISH = frozenset(
    re.findall(
        r"\S+",
        """ideally preferred preferably preference strongly strong highly right now not required but
    plus would great nice bonus if possible though although have has to with given also other city
    metro cities nearby near close our hq office offices hub hubs us we team flexible flexibility
    locations location ideal for the a""",
    )
) | {""}


def _only_a_wish(s: str) -> bool:
    """One list of names and a wish for them, and no other word about a home: "Boston preferred",
    and not "based in the Midwest, ideally near Chicago" or "open to Europe, with London
    preferred"."""
    spans = _spans(s)
    first, last = spans[0][0], max(end for _, end, _ in spans)
    if len({code for _, _, code in spans}) > 4 or _HARD_WISH.search(s):
        return False
    if any(not _IN_A_LIST.fullmatch(s[a[1] : b[0]]) for a, b in pairwise(spans)):
        return False
    for word in _WISH.finditer(s):
        if _TO_THE_NAMES.fullmatch(s, word.end(), first):
            rest = f"{s[: word.start()]} | {s[last:]}"
        elif _FROM_THE_NAMES.fullmatch(s, last, word.start()):
            rest = f"{_UP_TO_NAMES.sub('', s[:first])} | {s[word.end() :]}"
        else:
            continue
        return not any(other.search(rest) for other in (_LIVES, _TWIST, _STRANGER)) and not (
            {word.strip(".-'’").lower() for word in _WORD.findall(rest)} - _KNOWN - _BESIDE_A_WISH
        )
    return False


def _only_papers(s: str, named: tuple[str, ...]) -> bool:
    """It asks for the right to work in whole countries, and says no word about a home there."""
    return (
        bool(named)
        and all(re.fullmatch(r"[A-Z]{2}", code) for code in named)
        and bool(_PAPERS.search(s))
        and not _LAW_ALWAYS.search(s)
        and not _NOT_PAPERS.search(_PERMANENT.sub("", s))
    )


_DIGITS = re.compile(
    r"((?:utc|gmt)\s?[+-]?\s?\d+|\d[\d,.]*\+?\s?(?:-\s?\d+\s?)?(?:(?!per\b)\w+\s)?"
    r"(?:states|countries|provinces|cities|miles?|mi|km|hours?|minutes?|mins?)\b)|\d+"
)


def fingerprint(board: str, sentence: str) -> str:
    """Twelve characters for a sentence of a board, all of it. Digits do not count, so that "3
    days" and "4 days", or the pay of the next job, need no second reading; but "50 states" and
    "38 states", "20 miles" and "UTC+2" say another thing than their like."""
    form = _DIGITS.sub(lambda m: m[1] or "#", " ".join(sentence.lower().split()))
    return hashlib.sha256(f"{board}\n{form}".encode()).hexdigest()[:12]


_AN_OFFICE = re.compile(
    r"\b(?:hybrid|on-?site|in-?office|offices?|hq|headquarters|in[- ]person)\b", re.IGNORECASE
)
_RESIDENTS = re.compile(r"\bresid\w+|\bonly\b", re.IGNORECASE)


@lru_cache(maxsize=200_000)
def mark(board: str, sentence: str) -> str | None:
    """The mark of one sentence, or None when it cannot say where one lives.

    ``board`` is ``provider/name``: "Canada" alone on a line means another thing on each board.
    """
    s = sentence[:MAX_SENTENCE]
    named = names(s)
    areas = "|".join(named)
    asks = f"!{fingerprint(board, sentence)}={areas}"
    if named and _only_names(s):
        if _AN_OFFICE.search(s) or len(sentence) > MAX_SENTENCE:
            return asks
        if _WISH.search(s) and not _only_a_wish(s):
            return asks
        return ("+" if _WISH.search(s) else "-") + asks[1:]
    if _WHOLE_WORLD.fullmatch(s):
        return f"-{fingerprint(board, sentence)}=W"
    if _only_papers(s, named):
        return f"~{areas}"
    if (not named and not _NAMELESS.search(s)) or not _counts(s, named) or _IF_NEAR.search(s):
        if _ASKS.search(s) and (_OFFICE_TAG.search(s) or not _REMOTE_TAG.search(s)):
            return asks
        lands = [code for code in named if re.fullmatch(r"[A-Z]{2}", code)]
        for_them = _PAY_FOR.search(s) or len(s) < 80  # "France: 50,000 to 60,000 EUR"
        if lands and _PAY.search(s) and for_them and not _PERK.search(s):
            whole = len(lands) == len(named) and not _RESIDENTS.search(s)
            return f"${fingerprint(board, sentence)}={'|'.join(lands)}" if whole else asks
        if named and _mostly_names(s):
            return "?" + asks[1:]
        if _IF_NEAR.search(s):
            return None
        return asks if asks_for_a_reader(s, _spans(s)) else None
    if whole_ := _whole(s, named):
        return whole_[0] + "|".join(whole_[1])
    hard = _HARD.search(s) or len(sentence) > MAX_SENTENCE  # nobody here has seen its end
    if hard or (named and _WISH.search(s)):
        return asks if hard or not _only_a_wish(s) else "+" + asks[1:]
    rest = _without_names(s, " ")  # the "west" of "West Coast" is part of a name
    return asks if _TWIST.search(rest) or _STRANGER.search(rest) else "?" + asks[1:]


def marks(board: str, found: Iterable[str]) -> list[str]:
    """The marks of an ad, each once, in the order of the text."""
    out = dict.fromkeys(m for s in found if (m := mark(board, s)))
    return list(out)


def forget() -> None:
    """Drop the sentences that the two caches hold."""
    mark.cache_clear()
    _spans.cache_clear()


def looks_remote(title: str, places: Iterable[str], workplace: str | None) -> bool:
    """A wide first look; whether a job counts as remote is decided in the warehouse."""
    return any(_REMOTE.search(text or "") for text in (workplace, title, *places))


_REMOTE = re.compile(
    r"remote|anywhere|\bhome\b|virtual|distributed|telecommut|telework|work from|wfh",
    re.IGNORECASE,
)
