import pytest

from jobpipe.extract import analyse, find_salary, remote_hint, seniority_hint, to_text


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("The base salary range is $120,000 - $150,000 per year.", (120000, 150000, "USD", "year")),
        ("Pay: $120K–$160K", (120000, 160000, "USD", "year")),
        ("Range $120-150K USD", (120000, 150000, "USD", "year")),
        ("$45 - $60 per hour", (45, 60, "USD", "hour")),
        ("$45.50/hr to $60/hr", (45.5, 60, "USD", "hour")),
        ("CA$90,000 to CA$110,000", (90000, 110000, "CAD", "year")),
        ("£50,000 - £65,000", (50000, 65000, "GBP", "year")),
        ("€60.000 – €80.000 per annum", (60000, 80000, "EUR", "year")),
        ("salary of $150,000 USD per year", (150000, 150000, "USD", "year")),
        ("We raised $50M - $100M", None),
        ("401(k) with 4% match", None),
        ("no numbers here", None),
    ],
)
def test_find_salary(text: str, expected: tuple[float, float, str, str] | None) -> None:
    s = find_salary(text)
    if expected is None:
        assert s is None
    else:
        assert s is not None
        assert (s.min, s.max, s.currency, s.period) == expected


def test_remote_hint_priority() -> None:
    assert remote_hint("Hybrid: 3 days a week in the office") == "hybrid"
    assert remote_hint("We are a remote-first company") == "remote"
    assert remote_hint("This role is on-site in Austin") == "onsite"
    assert remote_hint("Great benefits") is None


def test_seniority_hint() -> None:
    assert seniority_hint("5+ years of experience in Python") == "senior"
    assert seniority_hint("1 year of professional experience") == "junior"
    assert seniority_hint("3-5 years of relevant experience") == "mid"
    assert seniority_hint("10+ years experience") == "staff_principal"
    assert seniority_hint("founded 12 years ago") is None


def test_to_text_unescapes_greenhouse_html() -> None:
    assert to_text("&amp;lt;p&amp;gt;Hello&amp;lt;/p&amp;gt; world") == "Hello world"


def test_analyse_returns_no_text() -> None:
    facts = analyse("<p>Remote-first. $100,000 - $120,000. Email jane@example.com</p>")
    assert facts.salary is not None
    assert facts.remote_hint == "remote"
    assert facts.sha256 is not None and len(facts.sha256) == 64
    assert "jane" not in repr(facts)
    assert analyse(None).sha256 is None


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("€140.000.00 - €160.000.00", (140000, 160000, "EUR", "year")),
        ("$120,000.00 - $150,000.00 per year", (120000, 150000, "USD", "year")),
        ("€140.000,00 – €160.000,00", (140000, 160000, "EUR", "year")),
    ],
)
def test_find_salary_decimal_formats(text: str, expected: tuple[float, float, str, str]) -> None:
    s = find_salary(text)
    assert s is not None
    assert (s.min, s.max, s.currency, s.period) == expected


def test_analyse_never_raises_on_odd_numbers() -> None:
    for text in ("$1.2.3.4 - $5", "$999,999,999,999,999 - $1", "$.5 - $.6/hr", "$140.000.00"):
        analyse(text)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        # money that is no pay, before or after the pay
        ("Referral bonus $250 - $500. Base salary $150,000 - $180,000", (150000, 180000, "USD")),
        ("Home office stipend $500 - $900, base $140,000 - $170,000", (140000, 170000, "USD")),
        ("You will close deals from $50K to $150K. Pay: $120,000 - $140,000",
         (120000, 140000, "USD")),
        ("$10,000 sign-on bonus. Salary $90,000 - $100,000", (90000, 100000, "USD")),
        ("Annual bonus target $10,000 - $20,000", None),
        ("$10,000 a year learning stipend", None),
        ("A $1,000 - $2,000 monthly housing allowance", None),
        ("The proposal budget is between $1,000,000 and $2,000,000", None),
        ("quota of $900,000 - $1,200,000", None),
        # the same words around real pay
        ("$150,000 - $180,000 plus bonus and equity", (150000, 180000, "USD")),
        ("In addition to a bonus, the base salary range is $120,000 - $140,000",
         (120000, 140000, "USD")),
        ("Benefits include tuition reimbursement and a salary of $30,000 - $38,000",
         (30000, 38000, "USD")),
        ("Deal Desk Analyst $90,000 - $110,000", (90000, 110000, "USD")),
        ("Grant Writer $60,000 - $70,000", (60000, 70000, "USD")),
        # which money
        ("$40,000 - $60,000 MXN per month", None),
        ("HK$45,000 per month", None),
        ("R$ 9.000 per month", None),
        ("CAD $120,000 - $150,000", (120000, 150000, "CAD")),
        ("$120,000 - $150,000 CAD", (120000, 150000, "CAD")),
        ("S$ 90,000 - S$ 120,000", (90000, 120000, "SGD")),
        ("San Francisco, CA $120,000 - $150,000", (120000, 150000, "USD")),
        # without a unit: by the hour only when it can be
        ("$25 - $35", (25, 35, "USD")),
        ("$110 - $140 per hour", (110, 140, "USD")),
        ("$600 - $800", None),
        ("$142 - $178", None),
    ],
)  # fmt: skip
def test_only_pay_is_pay(text: str, expected: tuple[float, float, str] | None) -> None:
    s = find_salary(text)
    assert (None if s is None else (s.min, s.max, s.currency)) == expected


def test_a_dollar_alone_is_marked() -> None:
    """Which dollar it is depends on the country (docs/decisions.md D-025)."""
    marked = {
        t: s is not None and s.bare_dollar
        for t in ("$90,000 - $110,000", "US$90,000 - US$110,000", "USD 90,000", "CA$90,000")
        for s in [find_salary(t + " per year")]
    }
    assert list(marked.values()) == [True, False, False, False]


PAY_BETWEEN = [
    # both ends count, with and without a unit of time
    ("The base salary is between $112,000 and $176,000.", (112000, 176000, "year")),
    ("Pay is between $112,000 and $176,000 per year", (112000, 176000, "year")),
    ("Between $112,000 and $176,000 per year plus equity", (112000, 176000, "year")),
    ("The base pay for this role will be between $95,000 AND $120,000", (95000, 120000, "year")),
    ("The compensation range is between US$90k and US$120k", (90000, 120000, "year")),
    ("In Ohio, the salary is between US $90,000 and US $110,000", (90000, 110000, "year")),
    ("This role pays between $28 and $35 an hour", (28, 35, "hour")),
    ("Pay is between $45 per hour and $60 per hour", (45, 60, "hour")),
    ("Salary between USD 100,000 and USD 140,000", (100000, 140000, "year")),
    ("salary between $90 and $120k", (90000, 120000, "year")),
    ("Salary between approx. $98,000 and $120,000 a year", (98000, 120000, "year")),
    ("You will earn between £45,000 & £55,000 a year", (45000, 55000, "year")),
    ("We pay between $120K and $150K DOE.", (120000, 150000, "year")),
    # "A - B" is read as before, whatever stands in front of it
    ("between $112,000 - $176,000 per year", (112000, 176000, "year")),
    ("Our creators earn between $20,000 and $60,000 a year. Salary: $100,000 - $120,000.",
     (100000, 120000, "year")),
    ("On-target earnings between $200,000 and $240,000 (base salary $120,000 - $140,000)",
     (120000, 140000, "year")),
    ("Salary: $120,000 per year. Commission: between $40,000 and $60,000 a year",
     (120000, 120000, "year")),
    ("Clinics lose between $50,000 and $150,000 per year. Salary $130,000 per year.",
     (130000, 130000, "year")),
    ("Deals between $5 and $10 million. Salary: $90,000 a year", (90000, 90000, "year")),
]  # fmt: skip
NO_PAY_BETWEEN = [
    # money that is not the pay, and never one of its ends alone
    "You manage a budget of between $50,000 and $150,000 a year",
    "Our customers spend between $20,000 and $60,000 per year with us",
    "Companies pay between $10,000 and $30,000 a year for our service",
    "Stores with sales between $20,000 and $50,000 trust us",
    "Our payroll tool fits firms with wages between $50,000 and $90,000",
    "Handle claims paid between $10,000 and $40,000",
    "A bonus between $10,000 and $20,000 per year",
    "Compensation: equity between $50,000 and $100,000",
    "Relocation package between $10,000 and $20,000",
    "You earn a commission between $20,000 and $30,000",
    "Raise conversion rates for orders between $20 and $80",
    "Companies that raised between $100,000 and $300,000",
    # a unit that we do not know, or one that stands before the amount
    "Monthly pay is between $10,000 and $14,000",
    "Daily rate between $50 and $90",
    "Pay is between $60 and $90 per visit",
    "Pay between $20 and $25 per 30-minute lesson",
    "Pay is between $10,000 per month and $14,000",
    "Compensation between $40,000 and $60,000 for a 6-month contract",
    # another money, and a range that cannot be one
    "Salary between $40,000 and $60,000 MXN",
    "Salary between $20,000 and $900,000",
]


@pytest.mark.parametrize(("text", "expected"), PAY_BETWEEN)
def test_between_a_and_b_is_a_range(text: str, expected: tuple[float, float, str]) -> None:
    s = find_salary(text)
    assert s is not None
    assert (s.min, s.max, s.period) == expected


@pytest.mark.parametrize("text", NO_PAY_BETWEEN)
def test_between_a_and_b_is_not_always_the_pay(text: str) -> None:
    assert find_salary(text) is None
