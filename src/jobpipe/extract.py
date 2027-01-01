"""Structured hints from a job description, computed in memory only.

The description text is never returned, logged or stored. Only these leave:
salary range (min, max, currency, period), how many ranges the ad names, a
remote/hybrid/onsite hint, a seniority hint from "N+ years" phrases, the SHA-256
of the normalised text and its length.
"""

from __future__ import annotations

import hashlib
import html
import re
from collections.abc import Iterable
from dataclasses import dataclass
from itertools import chain

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def to_text(description: str | None) -> str:
    """HTML (possibly entity-escaped twice, as Greenhouse sends it) → plain text."""
    if not description:
        return ""
    text = html.unescape(html.unescape(description))
    text = _TAG.sub(" ", text)
    return _WS.sub(" ", text).strip()


@dataclass(frozen=True, slots=True)
class Salary:
    min: float
    max: float
    currency: str
    period: str
    bare_dollar: bool = False  # only "$" stood there: whose dollar it is, the place decides


@dataclass(frozen=True, slots=True)
class DescriptionFacts:
    salary: Salary | None
    remote_hint: str | None
    seniority_hint: str | None
    sha256: str | None
    chars: int | None
    salary_ranges: int | None = None  # how many different ranges the ad names, with this one


_CUR_PREFIX = (
    r"(?P<cur>CA\$|C\$|A\$|AU\$|NZ\$|S\$|US\$|USD\s?|CAD\s?|AUD\s?|GBP\s?|EUR\s?|INR\s?|"
    r"\$|£|€|₹)"
)
_NUM = r"(?P<{n}>\d{{1,3}}(?:[,.\s]\d{{3}})+(?:[.,]\d{{1,2}})?|\d+(?:\.\d+)?)\s?(?P<{n}k>[kK])?"
_RANGE = re.compile(
    _CUR_PREFIX
    + r"\s?"
    + _NUM.format(n="a")
    + r"\s?(?:USD|CAD|AUD|GBP|EUR)?(?:\s?/\s?(?:hr|hour|yr|year))?"
    + r"\s?(?:-|–|—|to)\s?(?:CA\$|C\$|AU?\$|NZ\$|S\$|US\$|\$|£|€|₹)?\s?"
    + _NUM.format(n="b")
    + r"(?P<cur2>\s?(?:USD|CAD|AUD|NZD|SGD|GBP|EUR|INR)\b)?",
)
# "between $112,000 and $176,000": a range too, but only where the sentence says that it is the
# pay (_is_said_pay): a budget and what customers spend are written the same way.
_CODE = r"(?:(?:USD|US|CAD|AUD|NZD|SGD|GBP|EUR)\s?)?"
_BETWEEN = re.compile(
    r"\b(?i:between)\s(?:(?:about|around|roughly|approximately|approx\.?)\s)?"
    + _CODE
    + _CUR_PREFIX
    + r"\s?"
    + _NUM.format(n="a")
    + r"\s?(?:USD|CAD|AUD|GBP|EUR)?"
    + r"(?P<unit>\s?(?:/|per |an |a )\s?(?:hour|hr|year|yr|annum|month|week|day)\b)?"
    + r"\s?(?:(?i:and)|&)\s?"
    + _CODE
    + r"(?:CA\$|C\$|AU?\$|NZ\$|S\$|US\$|\$|£|€|₹)?\s?"
    + _NUM.format(n="b")
    + r"(?P<cur2>\s?(?:USD|CAD|AUD|NZD|SGD|GBP|EUR|INR)\b)?",
)
_SINGLE = re.compile(
    _CUR_PREFIX
    + r"\s?"
    + _NUM.format(n="a")
    + r"(?P<cur2>\s?(?:USD|CAD|AUD|NZD|SGD|GBP|EUR)\b)?"
    + r"\s?(?=(?:/|per |an |a )\s?(?:hour|hr|year|yr|annum|month|week))",
    re.IGNORECASE,
)
_PERIOD = [
    ("hour", re.compile(r"^\W{0,3}(?:/\s?h(?:ou)?r|per hour|an hour|hourly|/hour|p/h)", re.I)),
    ("year", re.compile(r"^\W{0,3}(?:/\s?y(?:ea)?r|per year|a year|annual|per annum|/yr)", re.I)),
    ("month", re.compile(r"^\W{0,3}(?:/\s?mo(?:nth)?|per month|a month|monthly)", re.I)),
    ("week", re.compile(r"^\W{0,3}(?:/\s?w(?:ee)?k|per week|a week|weekly)", re.I)),
    ("day", re.compile(r"^\W{0,3}(?:/\s?day|per day|a day|daily)", re.I)),
]
_CURRENCY_MAP = {
    "$": "USD", "US$": "USD", "USD": "USD", "CA$": "CAD", "C$": "CAD", "CAD": "CAD",
    "A$": "AUD", "AU$": "AUD", "AUD": "AUD", "NZ$": "NZD", "NZD": "NZD", "S$": "SGD",
    "SGD": "SGD", "£": "GBP",
    "GBP": "GBP", "€": "EUR", "EUR": "EUR", "₹": "INR", "INR": "INR",
}  # fmt: skip
_BOUNDS = {
    "year": (10_000, 2_000_000),
    "month": (1_000, 200_000),
    "week": (250, 40_000),
    "day": (50, 8_000),
    "hour": (7, 1_000),
}


def _num(raw: str, k: str | None) -> float:
    """Parse "120,000", "120.000", "120,000.00", "140.000,00", "140.000.00", "57.50"."""
    digits = raw.replace(" ", "")
    m = re.fullmatch(r"(\d{1,3}(?:[,.]\d{3})+)(?:[,.](\d{1,2}))?", digits)
    if m:
        whole = float(re.sub(r"[,.]", "", m.group(1)))
        value = whole + (float(f"0.{m.group(2)}") if m.group(2) else 0.0)
    else:
        try:
            value = float(digits.replace(",", ""))
        except ValueError:
            return float("nan")
    return value * 1000 if k else value


MAX_UNSAID_HOURLY = 100  # above it, "$600 - $800" without a unit can be a day or thousands


def _period_after(text: str, end: int, lo: float, hi: float) -> str | None:
    tail = text[end : end + 40]
    for period, pat in _PERIOD:
        if pat.search(tail):
            return period
    if lo < 1000:
        return "hour" if hi <= MAX_UNSAID_HOURLY else None
    return "year"


# "$10 - $20 billion in payments", "$5M", "$2.5bn": company size or funding, never pay.
_MILLIONS = re.compile(r"\s?(?:m|mm|mn|b|bn|t|tn)\b|\s?-?(?:million|billion|trillion)s?\b", re.I)


# What an amount is called in the words right before it, up to the end of the sentence. The last
# of these words decides: "Referral bonus $250 - $500" is no pay, "Plus a bonus. The salary range
# is $150,000 - $180,000" is.
_CLAUSE_END = re.compile(r"[.;!?|•]\s|\s[-–—]\s(?=[A-Z])")
_PAY = (
    r"salar(?:y|ies)|\bpay\b|\bpaid\b|\bbase\b|compensation|\bwages?\b|\brates?\b|\bearn\w*"
    r"|\bOTE\b|\btarget earnings|\bhiring range|\bpackage\b|\bcomp\b"
)
_ON_TOP = r"bonus(?:es)?|stipends?|allowances?|referrals?|reimburse\w*|tuition|scholarships?"
_CALLED = re.compile(f"(?P<pay>{_PAY})|(?P<on_top>{_ON_TOP})", re.I)
MAX_ON_TOP = 40_000  # "base and bonus $150,000 - $180,000" names the whole pay after all
# "$10,000 sign-on bonus", but not "$150,000 - $180,000 plus bonus"
_ON_TOP_AFTER = re.compile(
    rf"^\s?(?:(?!(?:plus|and|with|or|incl\w*|as|DOE)\b)[\w/-]+\s){{0,4}}(?:{_ON_TOP})\b", re.I
)
# "deals of $50K - $150K", "a budget between $1,000 and ...", but not "Deal Desk Analyst $90,000"
_BUSINESS = re.compile(
    r"\b(?:quotas?|deals?(?: sizes?)?|budgets?|contracts?(?: values?)?|ACV|ARR|revenues?|funding"
    r"|raised|grants?|portfolios?|accounts?|spend|projects?|transactions?|proposals?|customers?)"
    r"(?:\s(?!salar|pay|base|comp)[\w-]+){0,3}?"
    r"\s?(?:of|from|between|worth|valued at|averaging|sizes?|over|above|up to|:)"
    r"(?: about| around| up to)?\s*$", re.I)  # fmt: skip


# The words that lead straight into "between": "the base salary for this role is", "you will earn".
# "Pay" right before it is a noun only with a word that makes it one: "companies pay between ...".
_LEADS_IN = re.compile(
    r"(?:\b(?:salar(?:y|ies)|compensation|wages?|OTE|earnings|(?:hourly|pay|base|starting) rate"
    r"|(?:base|annual|yearly|hourly|starting|expected|target|gross|total|the|your|our) pay|^pay"
    r"|\bpay(?=\s(?:range|scale|band|for|is|will|ranges)\b))\b"
    r"(?:\s(?:range|scale|band|rate|salary|pay))?"
    r"(?:,?\s(?:for|in|at)\s[\w\s,'-]{1,60}?)?"
    r"(?:\s(?:is|are|will|be|of|expected|to|ranges?|falls?|lands?|currently|typically|anywhere"
    r"|somewhere))*\s?[:,]?"
    r"|\b(?:role|position|job) pays"
    r"|\b(?:you|we)(?:['’]ll| will)? (?:earn|make|pay|be paid))"
    r"\s?(?:in\s)?$", re.I)  # fmt: skip
_NOT_THE_PAY = re.compile(
    r"\b(?:equity|stock|shares|RSUs?|options?|commissions?|variable|bonus(?:es)?|overtime"
    r"|relocation|incentives?|stipends?|allowances?|severance|budget|household|incomes?"
    r"|with (?:wages|salaries|earnings|compensation))\b",
    re.I,
)
# Pay by the month, by the visit: an amount without a unit that we know is then no yearly pay.
_OTHER_UNIT = re.compile(r"\b(?:month|week|dai|day|night)(?:ly)?\b|\bper\b|\beach\b", re.I)
_OTHER_UNIT_AFTER = re.compile(
    r"^\s?(?:per|each|every|for (?:each|every)|an?|off|bi-?weekly|semi-?\w+|/)"
    r"|\b\d+[- ](?:month|week|day)s?\b",
    re.I,
)


def _is_said_pay(text: str, m: re.Match[str]) -> bool:
    """The sentence says that "between A and B" is the pay, and by the year or the hour when it
    names no unit. In doubt it is not: a missing salary is better than a wrong one."""
    before = _CLAUSE_END.split(text[max(0, m.start() - 90) : m.start()])[-1].lstrip()
    tail = text[m.end() : m.end() + 40]
    has_unit = any(pat.search(tail) for _, pat in _PERIOD)
    if _NOT_THE_PAY.search(before) or _ON_TOP_AFTER.search(tail):
        return False
    if not has_unit and (
        m.group("unit") or _OTHER_UNIT.search(before) or _OTHER_UNIT_AFTER.search(tail)
    ):
        return False
    return bool(_LEADS_IN.search(before)) or (not before and has_unit)


def _is_other_money(text: str, m: re.Match[str], lo: float) -> bool:
    """Money that is not the pay: of the company, of its customers, or paid on top of the pay."""
    if any(_MILLIONS.match(text, m.end(n)) for n in ("a", "b") if n in m.re.groupindex):
        return True
    start = m.start("cur")
    before = _CLAUSE_END.split(text[max(0, start - 90) : start])[-1]
    if _BUSINESS.search(before):
        return True
    if lo >= MAX_ON_TOP:
        return False
    called = [c.lastgroup for c in _CALLED.finditer(before)]
    if called:
        return called[-1] == "on_top"
    return bool(_ON_TOP_AFTER.search(text[m.end() : m.end() + 60]))


# "HK$45,000", "R$ 9.000", "$40,000 - $60,000 MXN": a money that this reader does not know.
# Read as US dollars it would be a wrong number, so the ad counts as one without a range.
_UNKNOWN = (
    r"AED|ARS|BRL|CHF|CLP|CNY|COP|CZK|DKK|HKD|HUF|IDR|ILS|JPY|KRW|MXN|MXP|MYR|NOK|NTD|PEN|PHP|PLN"
    r"|RMB|RON|SEK|THB|TRY|TWD|UAH|UYU|VND|ZAR"
)
_UNKNOWN_BEFORE = re.compile(rf"(?:[A-Z]|\b(?:{_UNKNOWN})\s?)$")
_UNKNOWN_AFTER = re.compile(rf"\s?\(?(?:(?:{_UNKNOWN})\b|(?i:pesos?|reais|yen|won)\b)")
_CODE_BEFORE = re.compile(r"\b(USD|US|CAD|AUD|NZD|SGD)\s?$")


def _currency(text: str, m: re.Match[str]) -> tuple[str, bool] | None:
    """The currency, and whether it is only a bare "$". None: a money this reader does not know."""
    before = text[max(0, m.start("cur") - 5) : m.start("cur")]
    sign, code = m.group("cur").strip().upper(), (m.group("cur2") or "").strip().upper()
    ends = [m.end(n) for n in ("a", "b") if n in m.re.groupindex]
    if any(_UNKNOWN_AFTER.match(text, e) for e in ends):
        return None
    if sign == "$" and not code:
        named = _CODE_BEFORE.search(before)
        if named:
            code = "USD" if named.group(1) == "US" else named.group(1)
        elif _UNKNOWN_BEFORE.search(before):
            return None
    return _CURRENCY_MAP[code or sign], not code and sign == "$"


def _salary(text: str, m: re.Match[str], lo: float, hi: float) -> Salary | None:
    money = _currency(text, m)
    period = _period_after(text, m.end(), lo, hi)
    if money is None or period is None or _is_other_money(text, m, lo):
        return None
    b_lo, b_hi = _BOUNDS[period]
    if b_lo <= lo and hi <= b_hi and hi <= lo * 4:
        return Salary(lo, hi, money[0], period, money[1])
    return None


def _ends(m: re.Match[str]) -> tuple[float, float]:
    lo = hi = _num(m.group("a"), m.group("ak"))
    if "b" in m.re.groupindex:
        hi = _num(m.group("b"), m.group("bk"))
        if m.group("ak") and not m.group("bk") and hi < 1000:
            hi *= 1000
        if m.group("bk") and not m.group("ak") and lo < 1000:
            lo *= 1000
    return min(lo, hi), max(lo, hi)


def find_salary(text: str) -> Salary | None:
    """The first amount in the text that can be the pay: "A - B" before any other wording."""
    between = list(_BETWEEN.finditer(text))
    # One end of a "between A and B" that is not the pay is not the pay either.
    single = [
        m
        for m in _SINGLE.finditer(text)
        if not any(b.start() <= m.start() < b.end() for b in between)
    ]
    said = [m for m in between if _is_said_pay(text, m)]
    for m in [*_RANGE.finditer(text), *sorted([*said, *single], key=lambda m: m.start())]:
        if found := _salary(text, m, *_ends(m)):
            return found
    return None


# Count, never choose: an ad that names a range for New York and one for the rest of the country
# has two, and the reader of our row has to know it. Money on top of the pay is no second range.
_YEARLY = {"year": 1, "month": 12, "week": 52, "day": 260, "hour": 2080}
SAME_PAY = 0.02  # "$60 - $75 an hour ($124,800 - $156,000)" is one range in two units
MOST_RANGES = 50  # an ad with more of them is a table of something: nobody reads on
_NO_PAY = re.compile(
    rf"(?P<pay>{_PAY})|(?P<other>{_ON_TOP}|equity|stock|shares|RSUs?|options?|commissions?"
    r"|incentives?|severance)", re.I)  # fmt: skip
# "$50,000 - $90,000 in equity", "$10,000 - $20,000 sign-on bonus". Small letters only: in
# "$90,000 - $120,000 Bonus: ..." the next heading has begun.
_NO_PAY_AFTER = re.compile(
    r"^\s?(?:(?:in|of|worth of|as)\s)?(?:(?:annual|yearly|new|hire|sign-on|signing|company)\s){0,2}"
    rf"(?:{_ON_TOP}|equity|stock|shares|RSUs?|options?|commissions?|incentives?|severance)\b"
)


def _is_beside_the_pay(text: str, m: re.Match[str]) -> bool:
    start = m.start("cur")
    before = _CLAUSE_END.split(text[max(0, start - 90) : start])[-1]
    called = [c.lastgroup for c in _NO_PAY.finditer(before)]
    return (bool(called) and called[-1] == "other") or bool(
        _NO_PAY_AFTER.search(text[m.end() : m.end() + 60])
    )


def different_ranges(found: Iterable[Salary]) -> int:
    """How many of these are not the same pay, written twice or by the hour and by the year."""
    kept: list[Salary] = []
    for s in found:
        for k in kept:
            if k.currency != s.currency:
                continue
            a, b = _YEARLY[k.period], _YEARLY[s.period]
            room = 0.0 if k.period == s.period else SAME_PAY
            if (abs(k.min * a - s.min * b) <= room * k.min * a
                    and abs(k.max * a - s.max * b) <= room * k.max * a):  # fmt: skip
                break
        else:
            kept.append(s)
            if len(kept) == MOST_RANGES:
                break
    return len(kept)


def count_ranges(text: str, shown: Salary) -> int:
    """How many different pay ranges the ad names, the one that is shown with them."""
    said = [m for m in _BETWEEN.finditer(text) if _is_said_pay(text, m)]
    found = (
        s
        for m in chain(_RANGE.finditer(text), said)
        if (s := _salary(text, m, *_ends(m))) and not _is_beside_the_pay(text, m)
    )
    return different_ranges(chain([shown], found))


_HYBRID = re.compile(
    r"\bhybrid\b|\b(?:[1-4]|one|two|three|four) days? (?:a|per) week (?:in|at) (?:the|our) office"
    r"|\bdays? (?:a|per) week in(?:-| )office\b",
    re.I,
)
_REMOTE = re.compile(
    r"\bfully remote\b|\b100% remote\b|\bremote[- ]first\b|\bremote[- ]friendly\b"
    r"|\bwork from anywhere\b|\bthis (?:is a |role is )?remote (?:role|position)\b",
    re.I,
)
_ONSITE = re.compile(
    r"\bon[- ]site\b|\bin[- ]office\b|\b5 days (?:a|per) week (?:in|at) (?:the|our) office\b",
    re.I,
)


def remote_hint(text: str) -> str | None:
    if _HYBRID.search(text):
        return "hybrid"
    if _REMOTE.search(text):
        return "remote"
    if _ONSITE.search(text):
        return "onsite"
    return None


_YEARS = re.compile(
    r"(\d{1,2})\s?\+?\s?(?:-|–|to)?\s?(?:\d{1,2})?\+?\s?years?(?:'|’)?\s(?:of\s)?"
    r"(?:[a-z/\- ]{0,40}?)"
    r"(?:experience|exp\b)",
    re.I,
)


def seniority_hint(text: str) -> str | None:
    years = [int(m.group(1)) for m in _YEARS.finditer(text) if int(m.group(1)) <= 25]
    if not years:
        return None
    y = max(years)
    if y <= 1:
        return "junior"
    if y <= 4:
        return "mid"
    if y <= 7:
        return "senior"
    return "staff_principal"


def _safe_salary(text: str) -> Salary | None:
    try:
        return find_salary(text)
    except (ValueError, ArithmeticError):
        return None  # odd number formats must never fail a run


def _safe_count(text: str, shown: Salary | None) -> int | None:
    if shown is None:
        return None
    try:
        return count_ranges(text, shown)
    except (ValueError, ArithmeticError):
        return None


def analyse(description: str | None) -> DescriptionFacts:
    text = to_text(description)
    if not text:
        return DescriptionFacts(None, None, None, None, None)
    salary = _safe_salary(text)
    return DescriptionFacts(
        salary=salary,
        remote_hint=remote_hint(text),
        seniority_hint=seniority_hint(text),
        sha256=hashlib.sha256(text.encode("utf-8", "replace")).hexdigest(),
        chars=len(text),
        salary_ranges=_safe_count(text, salary),
    )
