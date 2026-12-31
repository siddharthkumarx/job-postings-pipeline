"""The marks of an ad (jobpipe.where): what they say, and that no sentence gets out."""

from __future__ import annotations

import re

import pytest

from jobpipe import where

BOARD = "greenhouse/acme"


def mark(sentence: str) -> str:
    """The mark without its fingerprint; "" for none."""
    return re.sub(r"[0-9a-f]{12}", "", where.mark(BOARD, sentence) or "", count=1)


@pytest.mark.parametrize(
    ("sentence", "expected"),
    [
        # understood to the last word
        ("The role is based anywhere in Canada or the United States.", "=CA|US"),
        ("Employees must be based in the U.S.", "=US"),
        ("*Employees must be located in France or the UK*", "=FR|GB"),
        ("Applicants must live in one of the following states: NV, CO, or UT.",
         "=US-NV|US-CO|US-UT"),
        ("We are only accepting applications from people living in the following states: Ohio, "
         "New York, West Virginia, Washington.", "=US-OH|US-NY|US-WV|US-WA"),
        ("The job is only open to employees residing in the following U.S. states: OR, FL, WA.",
         "=US-OR|US-FL|US-WA"),
        ("Applicants must be located in the US and reside in Oregon.", "=US-OR"),
        ("The position is open to applicants living in Ontario or Alberta, Canada.",
         "=CA-Ontario|CA-Alberta"),
        ("Applicants must live in OK, AR, or LA.", "=US-OK|US-AR|US-LA"),
        ("The job is based in Brisbane, Australia.", "=T:AU:brisbane"),
        ("Employees must be located in Quincy, MA.", "=T:US-MA:?"),
        ("Employees must live within the continental United States", "=Z:Lower 48"),
        ("For this position we are hiring remote employees throughout Canada or the continental "
         "US.", "=CA|Z:Lower 48"),
        ("Employees must live full time in Utah, Idaho, or Maine.", "=US-UT|US-ID|US-ME"),
        # the right to work is no place to live
        ("Employees must be legally authorized to work in Canada or the United States.", "~CA|US"),
        ("You need to be authorized to work for every employer in the U.S.", "~US"),
        ("The job calls for U.S. citizenship.", "~US"),
        ("Every applicant has to be a U.S. Person.", "~US"),
        ("This position requires U.S. citizenship and residence in Texas or Ohio, and nowhere "
         "else.", "!=US|US-TX|US-OH"),
        ("You need to be authorized to work in the US and to live in Texas.", "!=US|US-TX"),
        # nothing but names
        ("Columbus, OH; and Indianapolis, IN.", "-=T:US-OH:columbus|T:US-IN:indianapolis"),
        ("United Kingdom", "-=GB"),
        ("Remote - Canada", "-=CA"),
        ("Job location: remote (Ohio preferred)", "+=US-OH"),
        ("Job location: remote, US (Ohio preferred)", "!=US|US-OH"),
        # one word that nobody foresaw, and a person has to look
        ("Spain, France or Italy (Squad)", "?=ES|FR|IT"),
        ("West (Oregon)", "?=US-OR"),
        ("Texas, Ohio and the like, or Utah", "?=US-TX|US-OH|US-UT"),
        # a wish
        ("Denver-based applicants are preferred.", "+=T:US-CO:denver"),
        ("The team has a strong preference for applicants in Texas.", "+=US-TX"),
        ("East Coast applicants preferred right now", "+=Z:East Coast"),
        ("Remote role, and Ohio or Utah based people are strongly preferred",
         "!=US-OH|US-UT"),
        ("Our team is remote, with a preference for applicants who live in Ohio or Utah",
         "+=US-OH|US-UT"),
        # a wish beside a condition, or with an opening that has a limit of its own
        ("You live in the Midwest, ideally close to Chicago", "!=Z:Midwest|T:US-IL:chicago"),
        ("Remote in Spain, ideally Madrid", "!=ES|T:ES:madrid"),
        ("The role is open to all of Europe, with Lisbon preferred", "!=R:Europe|T:PT:lisbon"),
        ("The role is remote in Texas (Austin preferred)", "!=US-TX|T:US-TX:austin"),
        ("We would prefer Utah and can also look elsewhere in the region", "!=US-UT"),
        ("Ideally you live in Ohio; Denver works too", "!=US-OH|T:US-CO:denver"),
        ("Preferably you live in Ohio, and near an airport", "!=US-OH"),
        ("People from Ohio, Utah, Iowa, Maine or Idaho are preferred for this remote role",
         "!=US-OH|US-UT|US-IA|US-ME|US-ID"),
        # a town and what lies around it: three states come together there
        ("You must live in the Washington, DC area.", "!=US-DC"),
        ("You must live in the greater New York or New Jersey area.", "!=US-NY|US-NJ"),
        ("You must live in Washington, DC.", "=US-DC"),
        ("You must be based in the Austin area.", "=T:US-TX:austin"),
        # somebody has to read these
        ("Applicants must be based in Nevada or anywhere in the US.", "!=US-NV|US"),
        ("Please note that we cannot hire in Hawaii this year.", "!=US-HI"),
        ("We do not consider applicants residing in Alaska (AK) or Iowa (IA).", "!=US-AK|US-IA"),
        ("To be considered you must live in the open sales territory.", "!="),
        ("Live within 45 minutes of a large airport", "!="),
        ("A hybrid role with two days a week in our Denver office.", "!=T:US-CO:denver"),
        ("The position is open to applicants based in Ireland or the US - West Coast.",
         "?=IE|US|Z:West Coast"),
        ("The role can be done remotely across EMEA (United Kingdom, Germany, Middle East).",
         "?=R:EMEA|GB|DE|R:Middle East"),
        ("For Colorado based applicants", "?=US-CO"),
        # plain words count whatever else the sentence speaks of
        ("Benefits: work from anywhere in the UK, with two offsites a year", "?=GB"),
        ("The pay for this in-person role in Chicago is $90,000.", "!=T:US-IL:chicago"),
        ("We're hiring a Support Lead on the West Coast of the US.", "?=Z:West Coast|US"),
        ("The team is seeking a Payroll Lead in Oregon to join the group", "?=US-OR"),
        ("They are looking for a Tax Lead in Quebec", "?=CA-Quebec"),
        ("We are only able to accept applications from those based in Portugal.", "!=PT"),
        ("Our pay is broad because we hire across Spain and Italy.", "?=ES|IT"),
        ("We look for one person to be in the Denver area for visits.", "?=T:US-CO:denver"),
        # the names look right, and a word turns the sentence
        ("Our people can be based anywhere, also outside of the U.S.", "!=US"),
        ("Based in the US, near a big airport", "!=US"),
        ("The role is based in the US, ET or CT", "!=US"),
        ("Remote role for people based in the Upper Mid West United States", "!=Z:Midwest|US"),
        ("The role is open to people based in North American or European time zones.",
         "!=R:North America|R:Europe"),
        ("The role is based in Smallville or remote in the US", "!=US"),
        ("The role is based in the US and reports to our Sales Director.", "?=US"),
        # no place of ours in it, and it can still shut somebody out
        ("You have to live in the Mountain or Pacific time zone", "!="),
        ("The job is remote and based in UTC-5 to UTC+1 for good reasons.", "!="),
        ("Home base in EST, please", "!="),
        ("Remote (Eastern Time)", "!="),
        ("Central time zone only", "!="),
        ("#LI-Hybrid", "!="),
        ("Apply today! #LI-XY1 #LI-Onsite", "!="),
        ("Hybrid working permitted by the rules of the house", "!="),
        ("Workplace style: hybrid", "!="),
        ("#LI-Remote, #LI-Onsite", "!="),
        ("You look forward to working in person from Smallville with us", "!="),
        ("The crew is glad to be on site at its Smallville building sites every day", "!="),
        ("The other days are worked remotely or on-site, as the team likes", "!="),
        ("Location-based requirements are told in the first call", "!="),
        ("We hire a pilot for the crew based out of our Smallville hangar and office", "!="),
        ("Pay for those working onsite at our Smallville, CA plant", "!=T:US-CA:?"),
        # the whole world in one line
        ("Job location: global", "-=W"),
        ("Location: 100% remote (worldwide)", "-=W"),
        ("Remote from anywhere in the world!", "-=W"),
        # the pay in other countries
        ("For applicants based in Canada, the salary range for this job is $140,000 - $160,000.",
         "$=CA"),
        ("Pay range for remote candidates in Canada: $90,000 to $110,000", "$=CA"),
        ("France | Remote: salary range", "$=FR"),
        ("Italy: €50,000 to €60,000 a year", "$=IT"),
        ("Tier B (rest of the US): $90,000 - $100,000", "$=US"),
        # a form that nobody filled in
        ("Based in: [OPEN - Europe", "?=R:Europe"),
    ],
)  # fmt: skip
def test_a_sentence_that_says_where(sentence: str, expected: str) -> None:
    assert mark(sentence) == expected


@pytest.mark.parametrize(
    "sentence",
    [
        "We have offices in San Francisco, New York and London.",
        "Acme is headquartered in Toronto and backed by leading investors.",
        "Under the San Francisco Fair Chance Ordinance we consider applicants with arrest records.",
        "If you live in California, please read our privacy notice.",
        "Work with customers across Germany, Austria and Switzerland.",
        "Travel to customer sites in Texas once a quarter.",
        "401(k) with a company match for US employees",
        "Health savings account with contributions for eligible plans (US only)",
        "There is no relocation assistance for this job.",
        "If you live near our Denver office, you are expected to come in three days a week.",
        "You have run hybrid cloud environments before",
        "We sell hybrid storage and on-site support to banks",
        "#LI-Remote #LI-Hybrid",
        "Our team is spread over many time zones",
        "You are used to calls at odd hours in other time zones",
        "Support runs from 9 to 5, Pacific Time",
        "The retirement match is paid in USD in the US and in CAD in Canada",
        "A budget of US$500 for your desk",
        "Global teams and local roots",
        "Reply to every request within 24 hours of receipt.",
        "Fluent German and French are required for this job.",
        "Win new customers across Spain and find business opportunities in Italy.",
        "Five years of experience in data engineering",
        "",
    ],
)
def test_a_sentence_that_says_nothing_about_it(sentence: str) -> None:
    assert mark(sentence) == ""


def test_us_is_a_country_in_capitals_only() -> None:
    assert where.names("Come and join us in la la land, or in the US or LA.") == (
        "US", "T:US-CA:los angeles",
    )  # fmt: skip
    assert where.names("WE WANT YOU TO JOIN US") == ("US",)  # a heading: a person will see it


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("New York, NY", ("T:US-NY:new york",)),
        ("New York or New Jersey", ("US-NY", "US-NJ")),
        ("Columbus, GA and Portland, ME", ("T:US-GA:columbus", "T:US-ME:?")),
        ("ON, BC or Alberta", ("CA-Ontario", "CA-BritishColumbia", "CA-Alberta")),
        ("Arlington, VA", ("T:US-VA:arlington, va",)),
        ("Texas, CA and Ohio", ("US-TX", "US-CA", "US-OH")),
        ("Washington, D.C., Maryland", ("US-DC", "US-MD")),
        ("New Mexico and Mexico", ("US-NM", "MX")),
    ],
)
def test_names(text: str, names: tuple[str, ...]) -> None:
    assert where.names(text) == names


def test_the_text_is_cut_into_lines_and_sentences() -> None:
    ad = (
        "&lt;p&gt;We are Acme Inc. in the U.S. and&amp;nbsp;grow. You must live in Ohio!&lt;/p&gt;"
        "&lt;ul&gt;&lt;li&gt;Lead a team&lt;/li&gt;&lt;li&gt;Remote (US)&lt;/li&gt;&lt;/ul&gt;"
        "&lt;style&gt;p {color: red}&lt;/style&gt;"
    )
    assert where.sentences(ad) == [
        "We are Acme Inc. in the U.S. and grow.", "You must live in Ohio!", "Lead a team",
        "Remote (US)",
    ]  # fmt: skip
    assert where.sentences("One line\nWork from Texas. Or not.") == [
        "One line", "Work from Texas.", "Or not.",
    ]  # fmt: skip
    assert where.sentences(None) == where.sentences("") == where.sentences("<p> </p>") == []


def test_a_sentence_whose_end_nobody_has_seen_is_never_harmless() -> None:
    long = "The role is based in the US" + ", where we build good tools" * 40 + ", but not in Ohio."
    assert len(long) > where.MAX_SENTENCE
    assert mark(long) == "!=US"
    assert mark("The role is based in the US, where we build good tools") == "?=US"


@pytest.mark.parametrize(
    "sentence",
    [
        "Must live in Maryland, Virginia or Washington.",  # the state, or the city next door
        "Must be based in New York or Washington.",
        "Open to candidates in Georgia or Armenia.",  # two countries, or a state and a country
        "This job is located in Georgia or Serbia.",
        "This role is open to candidates in CA, DE or IL.",  # three states, or three countries
    ],
)
def test_a_name_with_two_meanings_is_never_understood(sentence: str) -> None:
    kind = where.mark(BOARD, sentence)
    assert kind is not None
    assert kind[0] in "!?"


def test_the_same_names_among_others_have_one_meaning() -> None:
    assert mark("Must live in Oregon or Washington.") == "=US-OR|US-WA"
    assert mark("Must live in Georgia or Alabama.") == "=US-GA|US-AL"
    assert mark("Open to candidates in CA, NY or IL.") == "=US-CA|US-NY|US-IL"


def test_a_line_below_a_heading_keeps_the_heading() -> None:
    ad = "<p>We hire in:</p><ul><li>TX</li><li>FL</li></ul><p>You will build good software.</p>"
    assert where.sentences(ad) == [
        "We hire in:",
        "We hire in: TX",
        "We hire in: FL",
        "We hire in: You will build good software.",
    ]
    lines = "<b>Location</b><br>{}<br>About us<br>Pay<br>HR"
    assert where.sentences(lines.format("Smallville")) == [
        "Location",
        "Location: Smallville",
        "About us",
        "Pay",
        "HR",
    ]
    # a name that our lists know needs no help
    assert where.sentences(lines.format("Ohio")) == ["Location", "Ohio", "About us", "Pay", "HR"]


def test_signs_that_look_alike_are_one() -> None:
    assert where.sentences("on\u2011site, hy\u00adbrid") == ["on-site, hybrid"]
    assert where.sentences("Remote \U0001f1e8\U0001f1e6") == ["Remote Canada"]
    (line,) = where.sentences("\u0130stanbul, Berl\u0131n")
    assert where.names(line) == where.names("Istanbul, Berlin") != ()
    assert where.names("\u0130stanbul") == ()  # and no fault, whoever asks
    assert where.sentences("W. Virginia or S Carolina") == ["West Virginia or South Carolina"]


def test_no_address_is_kept_and_its_sentence_is() -> None:
    ad = "<p>Write to jane.doe+jobs@acme.example.com if you live in Texas. We meet @ home.</p>"
    kept = where.sentences(ad)
    assert kept == ["Write to if you live in Texas.", "We meet @ home."]
    assert where.marks(BOARD, kept)
    assert where.may_say_where("You must live in Texas.")
    assert not where.may_say_where("You will build great software.")


def test_the_fingerprint_knows_the_board_and_not_the_numbers() -> None:
    three, four = ("In our office 3 days a week.", "In our  office 4 days a week.")
    assert where.fingerprint(BOARD, three) == where.fingerprint(BOARD, four)
    assert where.fingerprint(BOARD, three) != where.fingerprint("lever/acme", three)
    assert re.fullmatch(r"[0-9a-f]{12}", where.fingerprint(BOARD, three))


SECRET = "Only quokkas from Perth may apply, zebras from Kenya must not, says Jane Doe of Acme."
CODES = (
    set(where.NAMES.values())
    | set(where._CAPITALS.values())
    | {f"US-{state}" for state in where.US_STATES}
    | {f"T:US-{state}:{name}" for state in where.US_STATES for name in (*where.NAMES, "?")}
)


def test_no_word_of_a_sentence_gets_out() -> None:
    (only,) = where.marks(BOARD, [SECRET, SECRET])
    assert re.fullmatch(r"[?!+-][0-9a-f]{12}=T:AU:perth\|KE", only)
    for sentence in (
        "Employees must be based in Berlin or Texas",
        "Hybrid in Toronto",
        "Remote, UK only",
        "You must live near our office and report to Jane Doe, MD, or to John Roe, PA.",
        "Based in Smallville, KS or Remote; ask for Jane Q. Doe, CA",
    ):
        (m,) = where.marks(BOARD, [sentence])
        head = re.match(r"[=~]|[?!+-][0-9a-f]{12}=", m)
        assert head
        assert set(m[head.end() :].split("|")) <= CODES, m


@pytest.mark.parametrize(
    ("text", "codes"),
    [
        ("Jane Doe, MD", ("T:US-MD:?",)),
        ("Jane Doe, PA and John Roe, MA", ("T:US-PA:?", "T:US-MA:?")),
        ("Smallville, KS", ("T:US-KS:?",)),
    ],
)
def test_a_name_that_no_list_knows_is_not_told(text: str, codes: tuple[str, ...]) -> None:
    assert where.names(text) == codes


def test_nothing_is_remembered() -> None:
    where.marks(BOARD, [SECRET])
    where.forget()
    assert where.mark.cache_info().currsize == where._spans.cache_info().currsize == 0


def test_a_long_sentence_costs_no_time() -> None:
    import time

    start = time.monotonic()
    for text in ("a " * 5_000, "remote " * 3_000, "Texas, " * 3_000, "must be able to " * 2_000):
        where.mark(BOARD, text)
        where.sentences(f"<p>{text}</p>")
        where.may_say_where(text)
    assert time.monotonic() - start < 5


@pytest.mark.parametrize("joint", [*"-./&()'’", "a-", "a.", "(a", "- ", "a/b "])
def test_a_ruled_line_costs_no_time(joint: str) -> None:
    """Dots and dashes that lead from a word to the next one: with two ways to cut them, one such
    line held up the whole run for hours."""
    import time

    start = time.process_time()
    for head in (
        "This role ",
        "You ",
        "Hiring ",
        "Must be ",
        "Not able ",
        "Authorized ",
        "Any ",
        "",
    ):
        for tail in ("", "Remote", "Texas"):
            where.mark(BOARD, head + joint * 300 + tail)
    assert time.process_time() - start < 5


@pytest.mark.parametrize(
    "piece", ["<", "<p ", "&lt;", "<!--", '<a href="', "<p>", "&amp;", "U.S. "]
)
def test_broken_markup_costs_no_time(piece: str) -> None:
    import time

    start = time.process_time()
    where.sentences(piece * 30_000)
    assert time.process_time() - start < 5


def test_a_line_break_in_the_source_of_a_page_cuts_no_sentence() -> None:
    assert where.sentences("<p>You must live in\nUtah.</p>\n<p>Pay</p>") == [
        "You must live in Utah.",
        "Pay",
    ]
    assert where.sentences("Remote, US\nPay: good") == ["Remote, US", "Pay: good"]


def test_a_sign_for_less_than_swallows_nothing() -> None:
    ad = "<p>Travel: <10% of the time</p><p>You live in Utah.</p><p>Size > 5</p>"
    assert where.sentences(ad) == ["Travel: <10% of the time", "You live in Utah.", "Size > 5"]


def test_an_ad_that_cannot_be_read_to_its_end_is_an_error() -> None:
    assert where.sentences("<style>p {}</style>You live in Utah.") == ["You live in Utah."]
    for ad in ("Remote. <script>You must live in Utah.", "a" * (where.MAX_AD + 1)):
        with pytest.raises(ValueError, match=r"without an end|characters"):
            where.sentences(ad)


@pytest.mark.parametrize(
    ("title", "places", "workplace", "expected"),
    [
        ("Engineer", ["New York", "Remote - US"], None, True),
        ("Engineer (Remote)", ["New York"], None, True),
        ("Engineer", ["Ohio"], "Remote", True),
        ("Engineer", ["Anywhere"], None, True),
        ("Engineer", ["Ohio"], "OnSite", False),
        ("Engineer", [], None, False),
    ],
)
def test_looks_remote(title: str, places: list[str], workplace: str | None, expected: bool) -> None:
    assert where.looks_remote(title, places, workplace) is expected
