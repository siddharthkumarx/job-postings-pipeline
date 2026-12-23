"""What is true, written by hand: titles, places, pay and dates, with what a reader of the
public numbers should be told about each.

Nothing here is computed by the pipeline's own rules. Every row says what a company put on
its board and, next to it, the one answer that is right (or ``None``: nobody can know, so
nothing may be claimed). The judge compares the published numbers with these answers.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Title:
    text: str
    family: str
    seniority: str
    base: int  # yearly pay in USD around which this role's pay is drawn


TITLES: list[Title] = [
    Title("Data Engineer", "data_engineer", "mid", 150),
    Title("Senior Data Engineer", "data_engineer", "senior", 185),
    Title("Analytics Engineer", "analytics_engineer", "mid", 145),
    Title("Senior Analytics Engineer", "analytics_engineer", "senior", 170),
    Title("Data Analyst", "data_analyst", "mid", 105),
    Title("Junior Data Analyst", "data_analyst", "junior", 80),
    Title("Machine Learning Engineer", "ml_engineer", "mid", 190),
    Title("Staff Machine Learning Engineer", "ml_engineer", "staff_principal", 250),
    Title("Data Scientist", "data_scientist", "mid", 155),
    Title("Software Engineer", "software_engineer", "mid", 160),
    Title("Senior Software Engineer, Backend", "software_engineer", "senior", 195),
    Title("Software Engineer Intern", "software_engineer", "intern", 90),
    Title("Site Reliability Engineer", "devops_sre", "mid", 165),
    Title("Security Engineer", "security", "mid", 170),
    Title("Product Manager", "product_manager", "mid", 160),
    Title("Senior Product Designer", "design", "senior", 165),
    Title("QA Engineer", "qa_test", "mid", 115),
    Title("IT Support Specialist", "it_support", "mid", 75),
    Title("Embedded Firmware Engineer", "hardware_engineer", "mid", 150),
    Title("Solutions Engineer", "solutions_engineer", "mid", 150),
    Title("Engineering Manager", "engineering_manager", "manager", 220),
    Title("Director of Engineering", "engineering_manager", "director", 260),
    Title("Account Executive", "sales", "mid", 130),
    Title("Customer Success Manager", "customer_success", "mid", 100),
    Title("Supply Chain Planner", "operations", "mid", 95),
    Title("Senior Accountant", "finance", "senior", 105),
    Title("Technical Recruiter", "people_hr", "mid", 100),
    Title("Corporate Counsel", "legal", "mid", 190),
]

# Titles in ten languages. The title rules are English (documented in the dataset card), so a
# title without an English role word is "other"; the text itself must come through unchanged.
LANGUAGE_TITLES: list[Title] = [
    Title("Ingénieur de données (H/F)", "other", "mid", 90),
    Title("Datenanalyst (m/w/d) für Müllgebühren", "other", "mid", 80),
    Title("Ingeniero de Datos", "other", "mid", 80),
    Title("Engenheiro de Dados Sênior – São Paulo", "other", "mid", 80),
    Title("データエンジニア", "other", "mid", 90),
    Title("高级数据工程师", "other", "mid", 90),
    Title("데이터 엔지니어", "other", "mid", 90),
    Title("Инженер по данным", "other", "mid", 80),
    Title("مهندس بيانات", "other", "mid", 80),
    Title("Veri Mühendisi – İstanbul", "other", "mid", 80),
]


@dataclass(frozen=True)
class Place:
    text: str | None
    country: str | None
    state: str | None = None
    city: str | None = None
    remote: str | None = None  # what the place text itself says: remote | hybrid
    hint: str | None = None  # the provider's own country field, when it has one
    more: tuple[str, ...] = ()  # further places of the same posting


PLACES: list[tuple[int, Place]] = [
    (16, Place("San Francisco, CA", "US", "CA", "San Francisco")),
    (14, Place("New York, NY", "US", "NY", "New York")),
    (8, Place("Austin, TX", "US", "TX", "Austin")),
    (7, Place("Seattle, WA", "US", "WA", "Seattle")),
    (6, Place("Boston, MA", "US", "MA", "Boston")),
    (5, Place("Chicago, IL", "US", "IL", "Chicago")),
    (5, Place("Denver, CO", "US", "CO", "Denver")),
    (4, Place("Atlanta, GA", "US", "GA", "Atlanta")),
    (10, Place("Remote - US", "US", None, None, "remote")),
    (4, Place("Remote, United States", "US", None, None, "remote")),
    (4, Place("Hybrid - New York, NY", "US", "NY", "New York", "hybrid")),
    (4, Place("London, United Kingdom", "GB", None, "London")),
    (3, Place("Toronto, Canada", "CA", None, "Toronto")),
    (3, Place("Berlin, Germany", "DE", None, "Berlin")),
    (4, Place("Bengaluru, India", "IN", None, "Bengaluru")),
    (2, Place("Dublin, Ireland", "IE", None, "Dublin")),
    (1, Place("Paris, France", "FR", None, "Paris")),
]

PLACE_REMOTE = [
    Place("Remote", None, None, None, "remote"),
    Place("Remote", "US", None, None, "remote", hint="US"),
    Place("REMOTE ", None, None, None, "remote"),
]
PLACE_DASH = [Place("-", None), Place("–", None), Place(" / ", None), Place("N/A", None)]
# "Georgia" alone is a country and a US state. Only the provider's own country field decides.
PLACE_GEORGIA = [
    Place("Georgia", None),
    Place("Georgia", "GE", hint="Georgia"),
    Place("Georgia", "US", "GA", hint="United States"),
    Place("Tbilisi, Georgia", "GE", None, "Tbilisi"),
    Place("Savannah, Georgia", "US", "GA", "Savannah"),
]
# Cities that carry a famous name in the US, and codes that are a state and a country.
PLACE_NAMESAKES = [
    Place("Paris, TX", "US", "TX", "Paris"),
    Place("Vancouver, WA", "US", "WA", "Vancouver"),
    Place("Dublin, OH", "US", "OH", "Dublin"),
    Place("Melbourne, FL", "US", "FL", "Melbourne"),
    Place("Paris, Texas", "US", "TX", "Paris"),
    Place("Rome, NY", "US", "NY", "Rome"),
    Place("Berlin, DE", "DE", None, "Berlin"),
    Place("Toronto, CA", "CA", None, "Toronto"),
    Place("Darmstadt, DE", "DE", hint="Germany"),
]
# Three countries in one line: the first one named is the primary place, as with a list
# split by ";" (docs/data-contracts.md: location_raw is the primary location).
PLACE_THREE = [
    Place("Spain, France, Germany", "ES"),
    Place("Poland; Romania; Ukraine", "PL"),
    Place("Portugal / Spain / Italy", "PT"),
    Place("Canada, Mexico, Brazil", "CA"),
]
LANGUAGE_PLACES = [
    Place("Paris, France", "FR", None, "Paris"),
    Place("München, Deutschland", "DE", None, "München"),
    Place("Madrid, España", "ES", None, "Madrid"),
    Place("São Paulo, Brasil", "BR", None, "São Paulo"),
    Place("Tokyo, Japan", "JP", None, "Tokyo"),
    Place("Shanghai, China", "CN", None, "Shanghai"),
    Place("Seoul, South Korea", "KR", None, "Seoul"),
    Place("Warsaw, Poland", "PL", None, "Warsaw"),
    Place("Dubai, UAE", "AE", None, "Dubai"),
    Place("Istanbul, Türkiye", "TR", None, "Istanbul"),
]
TEN_PLACES = [
    "San Francisco, CA", "New York, NY", "Austin, TX", "Seattle, WA", "Boston, MA",
    "Chicago, IL", "Denver, CO", "Atlanta, GA", "Miami, FL", "Portland, OR",
]  # fmt: skip


@dataclass(frozen=True)
class Pay:
    """One way of stating pay. ``low``/``high``/``currency``/``period`` are the right answer,
    ``None`` when no pay may be claimed. ``field`` is what the provider's pay field holds
    (low, high, currency, period), ``text`` what the job ad says."""

    low: float | None
    high: float | None
    currency: str | None
    period: str | None
    text: str = ""
    field: tuple[object, object, str, str] | None = None


NO_PAY = Pay(None, None, None, None)

# Where people write "$" for their own money: a "$" alone says nothing about which one.
DOLLAR_AT_HOME = {"AR", "AU", "BR", "CA", "CL", "CO", "HK", "MX", "NZ", "SG", "TW", "UY"}

PAY_HOUR = [
    Pay(45.5, 60, "USD", "hour", "The pay range is $45.50 - $60 per hour.", (45.5, 60, "USD", "hour")),
    Pay(28, 34, "USD", "hour", "Pay: $28/hr - $34/hr.", (28, 34, "USD", "hour")),
]  # fmt: skip
PAY_YEAR = [
    Pay(118000, 142000, "USD", "year", "Salary: $118,000 - $142,000 per year.",
        (118000, 142000, "USD", "year")),
    Pay(120000, 160000, "USD", "year", "Salary: $120K – $160K.", (120000, 160000, "USD", "year")),
]  # fmt: skip
PAY_CURRENCY = [
    Pay(70000, 90000, "EUR", "year", "Salary: €70,000 - €90,000 per year.",
        (70000, 90000, "EUR", "year")),
    Pay(55000, 65000, "GBP", "year", "Salary: £55k - £65k.", (55000, 65000, "GBP", "year")),
    Pay(110000, 135000, "CAD", "year", "Salary: CA$110,000 - CA$135,000 a year.",
        (110000, 135000, "CAD", "year")),
]  # fmt: skip
PAY_DOTS = [
    Pay(65000, 80000, "EUR", "year", "Gehalt: €65.000 - €80.000 per year."),
    Pay(140000, 175000, "USD", "year", "Salary: $140,000.00 - $175,000.00 per year."),
    Pay(65000, 80000, "EUR", "year", "Gehalt: €65.000,00 - €80.000,00 per annum."),
]
PAY_COMPETITIVE = [
    Pay(None, None, None, None, "Competitive salary and equity."),
    Pay(None, None, None, None,
        "Competitive pay. Our customers move $10 - $20 billion of goods with us."),
    Pay(None, None, None, None, "Competitive. We raised $30-$45 million last year."),
]  # fmt: skip
PAY_ZERO = [
    Pay(None, None, None, None, "Pay: $0 - $0 per year.", (0, 0, "USD", "year")),
    Pay(130000, 150000, "USD", "year", "Salary: $130,000 - $150,000 per year.",
        (0, 0, "USD", "year")),
]  # fmt: skip
PAY_SWAPPED = [
    Pay(125000, 155000, "USD", "year", "Salary: $155,000 - $125,000 per year.",
        (155000, 125000, "USD", "year")),
    Pay(30, 42, "USD", "hour", "Pay: $42 - $30 per hour.", (42, 30, "USD", "hour")),
]  # fmt: skip

# Dates a board gives for a posting that really opened on the day the storm says. ``None``
# as the second item: no opening date may be claimed from it.
DATE_FUTURE = ["2031-06-01T00:00:00+00:00", "2027-12-31T23:59:59-05:00"]
DATE_PAST = ["1970-01-01T00:00:00+00:00", "0001-01-01T00:00:00+05:00", "0001-01-01T00:00:00Z"]
# Milliseconds, for the provider that sends numbers: year 0, and far beyond any calendar.
DATE_PAST_MS = [0, -62135596800000 - 86400000]
DATE_FUTURE_MS = [1940000000000, 253402300800000 * 10]
