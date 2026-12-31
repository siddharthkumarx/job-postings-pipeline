"""Sentences by a fresh reviewer who tried to get past the rules, 31 December 2026 (D-029).

1,400 were written, and 546 that can shut somebody out or let him in got no mark. These tables hold
those that taught something; every sentence is made up. A sentence that can narrow or widen where
one may live needs a mark that asks for a reader ("!", "?", "-", "+"), or "=" with the right names.
"""

from __future__ import annotations

import re
from datetime import UTC, date, datetime
from typing import Any

import pytest

from jobpipe import where
from jobpipe.ingest import remote_places_table
from jobpipe.providers.ashby import Ashby
from jobpipe.providers.base import RunContext, to_postings
from jobpipe.providers.greenhouse import Greenhouse
from jobpipe.providers.lever import Lever

BOARD = "ashby/acme"


def marks(text: str) -> list[str]:
    """As the daily run does it: cut, the wide net, the marks; without the fingerprints."""
    kept = [s for s in where.sentences(text) if where.may_say_where(s)]
    found = where.marks(BOARD, kept)
    return [re.sub(r"(?<=^[-+?!$])[0-9a-f]{12}", "", mark) for mark in found]


def silent(texts: tuple[str, ...]) -> list[str]:
    """The texts that get no mark at all."""
    return [text for text in texts if not marks(text)]


def waved_through(texts: tuple[str, ...]) -> list[str]:
    """The texts without a mark that somebody has to read."""
    return [text for text in texts if not any(m[0] in "!?-+" for m in marks(text))]


def understood(texts: tuple[str, ...]) -> list[str]:
    """The texts of which the rules say that they were understood to the last word."""
    return [text for text in texts if any(mark[0] == "=" for mark in marks(text))]


# --- the whole day ------------------------------------------------------------------------------


def ashby(html: str, *places: str, number: str = "1") -> dict[str, Any]:
    first, *others = places or ("Remote - US",)
    return {
        "id": number,
        "title": "Data Engineer",
        "location": first,
        "secondaryLocations": [{"location": place} for place in others],
        "workplaceType": "Remote",
        "jobUrl": f"https://jobs.ashbyhq.com/acme/{number}",
        "descriptionHtml": html,
    }


def the_file(provider: Any, payload: Any) -> list[dict[str, Any]]:
    """The rows of the second file for one board's answer."""
    now = datetime(2026, 12, 30, tzinfo=UTC)
    ctx = RunContext(board="acme", run_date=date(2026, 12, 30), fetched_at=now, heard={})
    postings, errors = to_postings(provider, payload, ctx)
    assert errors == []
    heard = {(provider.name, "acme", key): found for key, found in (ctx.heard or {}).items()}
    rows: list[dict[str, Any]] = remote_places_table(postings, heard).to_pylist()
    return rows


@pytest.mark.parametrize("town", ["İstanbul", "Berlın", "VİRGİNİA"])
def test_one_letter_in_one_ad_does_not_cost_the_day(town: str) -> None:
    jobs = [ashby("<p>You must live in Ohio.</p>")]
    jobs += [ashby(f"<p>You must live in {town}.</p>", number="2")]
    assert len(the_file(Ashby(), {"jobs": jobs})) >= 1


@pytest.mark.parametrize("name", ["ashby", "lever"])
def test_a_less_than_sign_swallows_no_sentence(name: str) -> None:
    html = (
        "<p>Keep latency &lt; 50 ms.</p><p>You must live in Ohio or Utah.</p>"
        "<p><strong>Benefits</strong></p>"
    )
    if name == "ashby":
        [row] = the_file(Ashby(), {"jobs": [ashby(html)]})
    else:
        job = {"id": "1", "text": "Data Engineer", "categories": {"location": "Remote - US"}}
        job |= {"workplaceType": "remote", "hostedUrl": "https://jobs.lever.co/acme/1"}
        [row] = the_file(Lever(), [job | {"description": html}])
    assert row["marks"] == ["=US-OH|US-UT"]


def test_all_places_of_the_board_are_all_places() -> None:
    states = [
        *("Alabama", "Arizona", "California", "Colorado", "Connecticut", "Delaware", "Florida"),
        *("Hawaii", "Idaho", "Illinois", "Indiana", "Iowa", "Kansas", "Kentucky", "Louisiana"),
        *("Maine", "Maryland", "Massachusetts", "Michigan", "Minnesota", "Mississippi"),
        *("Missouri", "Nevada", "Ohio", "Oklahoma", "Oregon", "Pennsylvania", "Tennessee"),
        *("Texas", "Utah", "Virginia", "Wisconsin"),
    ]
    rows = the_file(Ashby(), {"jobs": [ashby("<p>A calm job.</p>", *states)]})
    assert not rows or rows[0]["places"] == states  # a job that is left out is held: fine too


def test_nobody_s_name_and_number_stand_in_the_public_file() -> None:
    office = {"name": "HQ", "location": "c/o Jane Roe, 12 Elm Street, call 555 014 0199"}
    job = {
        "id": 7,
        "title": "Data Engineer",
        "location": {"name": "Remote - US"},
        "offices": [office],
        "absolute_url": "https://boards.greenhouse.io/acme/jobs/7",
        "content": "&lt;p&gt;A calm job.&lt;/p&gt;",
    }
    assert "Jane Roe" not in str(the_file(Greenhouse(), {"jobs": [job]}))


# --- silent: no mark at all, so the job is sold on its place alone ------------------------------


def test_a_condition_that_begins_with_a_noun_is_no_company_talk() -> None:
    assert silent((
        "Eligibility is limited to Ohio residents.",
        "Employment is limited to residents of Ohio.",
        "Residence in Ohio is a must.",
        "Ohio residency is required.",
        "Ohio and Utah are the only states for this job.",
        "Telework is allowed from Ohio, Utah and Iowa only.",
        "Payroll is set up for Ohio and Utah only.",
        "Colorado is excluded from this opening.",
        "California is off limits for this job.",
        "Alaska and Hawaii are not possible.",
        "Physical presence in the office is required.",
        "Travel to our Denver office is needed each week.",
        "Relocation to Denver is required.",
    )) == []  # fmt: skip


def test_where_the_company_can_hire_is_no_company_talk() -> None:
    assert silent((
        "We are only able to offer this job in Ohio and Indiana.",
        "We are unable to offer remote work in California.",
        "Our remote work policy is limited to Texas, Florida and Georgia.",
        "Our current remote locations are Texas, Utah and Ohio.",
        "We are not registered in Delaware, Hawaii or Alaska.",
        "We are set up for payroll in Colorado, Utah and Arizona only.",
        "We have approval to run payroll in 31 states.",
        "The company does not employ staff in Vermont.",
        "At this time our payroll covers 37 states.",
        "Our legal entity is in Germany, so we can only run payroll there.",
    )) == []  # fmt: skip


def test_whom_the_company_looks_for_is_no_company_talk() -> None:
    assert silent((
        "We are looking for someone in Ohio.",
        "We are looking for someone in Ohio, Utah or Iowa.",
        "We are looking for someone in Canada.",
        "That said, we need this person in Houston.",
        "Expect to come into our San Francisco office twice a week.",
        "The team meets in person every other Wednesday in Portland, at our studio.",
    )) == []  # fmt: skip


def test_employees_must_live_somewhere_and_come_in() -> None:
    places = ("Ohio", "Ohio, Utah or Iowa", "NC, SC or VA", "Denver", "Canada", "Ontario")
    texts = tuple(
        f"Employees must live in {place} and come to the office weekly." for place in places
    )
    assert silent(texts) == []


def test_what_employees_must_do_is_no_if() -> None:
    assert silent((
        "Employees must live near our Denver office.",
        "Employees must be based in Colorado and come to the Denver office weekly.",
        "Employees must reside in the state of Ohio and report to the office when asked.",
        "Employees must reside close to a company hub in Dallas, Denver or Miami.",
        "Employees are expected to be in the office three days per week.",
        "Team members must be in the office at least two days a week.",
        "Team members are required to live close to one of our hubs.",
        "Those hired for this job must be located near our headquarters.",
        "For candidates, living near the office is a must.",
    )) == []  # fmt: skip


def test_a_place_that_no_list_knows_asks_for_a_reader() -> None:
    assert silent((
        "This role is based in Tucson.",
        "You must be located in Bozeman.",
        "The position is located in Fort Collins.",
        "We need somebody based in Portland.",
        "This role is based in Jordan.",
        "You will be based in Hamburg.",
        "The role is based in Cork.",
        "The work location for this position is Fresno.",
        "Location: Tucson",
        "This job is open to people in King County.",
        "You must be based in the Carolinas.",
        "Located in the Research Triangle.",
        "We need a person who lives in South Florida.",
        "This role is based in Guam.",
        "Must be based in CEE.",
        "DMV area candidates only",
    )) == []  # fmt: skip


def test_two_letters_are_a_name() -> None:
    assert silent((
        "Candidates must be located in NC.",
        "You must be based in FL.",
        "This role is open to TX residents.",
        "TX residents only",
        "Remote in TX",
        "Location: Remote TX",
        "No CA applicants.",
        "Not open to CO residents.",
        "CO applicants cannot be considered.",
        "Remote, excluding CA",
        "N.C. or S.C. residents only.",
        "Must be located in N. Carolina or S. Carolina.",
        "We hire in DE, FR, NL and PL.",
    )) == []  # fmt: skip


def test_a_job_that_is_not_remote_says_so_in_many_ways() -> None:
    assert silent((
        "This is not a remote job.",
        "No remote work.",
        "Remote is not an option for this job.",
        "Remote work is not offered.",
        "This is an in person role.",
        "The team works in person.",
        "You'll come to the office every day.",
        "Three days a week are spent on site.",
        "In-office Monday to Thursday",
        "RTO: 3 days",
        "50% remote",
        "Partially remote",
        "Temporarily remote.",
        "Remote work is possible after a probation period of 90 days.",
        "New hires work from the office until they have finished training.",
        "This position is remote until our new office opens in the spring.",
        "All employees are required to work from the office on Tuesdays and Thursdays.",
        "This position reports to the Reno office.",
        "This is an on\u2011site role.",
    )) == []  # fmt: skip


def test_a_line_of_pay_or_law_can_hold_a_condition() -> None:
    assert silent((
        "The pay range for this remote role in Texas is $90,000 to $110,000.",
        "Salary: $100,000 for residents of Texas, where this job is based.",
        "Pay range is $90,000-$110,000 and the job sits in Austin.",
        "Base pay: $120,000 - $140,000, open to Colorado and Utah residents.",
        "OTE $200k, based in Florida.",
        "Pay for this Ohio-only job: $30 per hour",
        "Due to our E-Verify registration, staff live in Texas, Georgia or Arizona.",
        "For GDPR reasons this role sits in the EU.",
        "Because of data protection rules the work is done from inside the EU.",
        "A relocation package to Seattle is part of the offer.",
        "You must be able to reach Boston within 2 hours of a call.",
    )) == []  # fmt: skip


def test_what_is_not_looked_at_leaves_a_trace() -> None:
    assert silent((
        "Open to residents of Texas and Florida only; questions go to jobs@acme.example.",
        "Only people in Ohio may apply, write to jobs@acme.example.",
        "On site @ our Denver office",
        "We hire in:\nTX\nFL\nGA",
        "Locations:\nTX\nFL",
        "Excluded:\nCA\nNY",
        "Proximity to a major hub airport is required.",
    )) == []  # fmt: skip


def test_other_words_for_the_same_condition() -> None:
    assert silent((
        "Residents of CO, CA and WA need not apply.",
        "This work may not be performed from California.",
        "Every state except California is fine.",
        "Out-of-state applicants will not be considered.",
        "In-state candidates only.",
        "Californians need not apply.",
        "Eligibility depends on your state of residence.",
        "Your time zone has to be CST or EST.",
        "Pay range for Texas, the only state for this opening: $60,000 to $70,000",
    )) == []  # fmt: skip


# --- marked, and let through under the job's own country -----------------------------------------


def test_two_letters_behind_a_country_are_no_rest() -> None:
    assert waved_through((
        "Location: US-TX", "Location: US - TX", "US-CA-Remote", "Remote, US-NY", "Remote US - TX",
        "Remote (US - TX)", "Remote / US / TX", "Remote - USA - CA",
    )) == []  # fmt: skip


def test_a_province_behind_canada_is_no_rest() -> None:
    assert waved_through((
        "Location: Canada (BC)", "Location: Canada - ON", "Remote, Canada - QC", "Canada BC",
    )) == []  # fmt: skip


def test_a_line_that_calls_the_job_hybrid_is_no_line_of_names() -> None:
    assert waved_through((
        "Location: US (Hybrid)", "Hybrid - US", "On-site, US", "US - In-office", "US HQ",
        "United States | Onsite", "United States, Hybrid, Full-time", "US hybrid position",
        "Location: US office", "Remote or hybrid, US",
    )) == []  # fmt: skip


def test_the_own_country_with_a_limit_asks_for_a_reader() -> None:
    assert waved_through((
        "We are able to hire in 38 US states.",
        "We hire in most US states.",
        "This job can be done from most US states, with a handful of exclusions.",
        "Remote US (exclusions apply)",
        "US remote, but not in every state.",
        "US remote (a handful of states are off the list).",
        "Remote in the US, as long as your state is on our payroll list.",
        "Remote in the US for residents of a state where we are registered.",
        "Remote in the US, no CA residents.",
        "Location: Remote, US (not CO)",
        "This role is remote in the US for the first six months.",
        "The job is remote in the United States until the new office opens.",
        "The role is US remote for now.",
        "This role is remote in the US, with weekly visits to our office.",
        "This role is remote in the US and comes to the office on Mondays.",
        "US role, remote on Mondays and Fridays.",
        "Position in the US, work from home possible after training.",
        "This is a remote US position based at our plant.",
    )) == []  # fmt: skip


def test_another_own_country_with_a_limit_asks_for_a_reader() -> None:
    assert waved_through((
        "We hire in most Canadian provinces.",
        "Remote in Canada, no QC residents.",
        "Remote in Canada for the first six months.",
    )) == []  # fmt: skip


def test_a_line_of_pay_does_not_hide_a_smaller_place() -> None:
    assert waved_through((
        "US base salary: $100,000 to $120,000, for those in the Boston area.",
        "US pay band: $95,000 - $115,000 (Colorado and Utah residents).",
    )) == []  # fmt: skip


def test_a_wish_does_not_hide_a_condition() -> None:
    texts = (
        "Texas or Ohio preferred, the two states where we run payroll.",
        "Denver preferred, since the crew meets there every Thursday.",
        "Preferably Boston, as the lab work is done there by hand.",
        "Chicago preferred, other places need a manager's approval.",
        "Preferred location: Seattle, with visits to the office each week",
        "Boston preferred (team days are every week).",
        "New York preferred, else a flight away from it.",
        "Ideally in Colorado, as you come in every week.",
    )
    assert [text for text in texts if not marks(text) or marks(text)[0][0] == "+"] == []


def test_a_right_to_work_does_not_hide_a_condition() -> None:
    texts = (
        "US citizens who can get to a secure facility twice a week",
        "US work authorization, and a home in a state where we have a payroll",
        "Authorization to work in the US and to come in to the lab three times a week",
        "Right to work in the US and daily presence at the plant.",
        "Eligible to work in the US, with visits to the site every week.",
        "US citizens, home in one of the 12 states on our list",
    )
    assert [text for text in texts if marks(text) == ["~US"]] == []


# --- "understood to the last word", and wrong ----------------------------------------------------


def test_where_the_staff_lives_is_not_understood_as_a_condition() -> None:
    assert understood((
        "Employees are based in the US, Canada and Germany.",
        "Our people work remotely from the US and Canada.",
        "People who work for us are located in the US, Canada and the UK.",
        "Our people live in Ohio, Texas and Utah.",
        "You will be working for people based in Japan.",
        "The people you work for are located in Germany.",
    )) == []  # fmt: skip


def test_a_heading_over_a_notice_is_not_understood_as_a_condition() -> None:
    assert understood((
        "Candidates based in California, Colorado and New York:\nThe pay is $100,000 a year.",
        "Are you currently residing in California, Colorado or New York?\nThe pay is as follows.",
        "Residing in Colorado?\nThen the pay range is $100,000 to $120,000.",
        "Note for candidates located in Colorado",
        "Please note for remote candidates in California, Colorado and Washington:",
        "Is this position open to candidates in the US and Canada?\nNot yet.",
        "Located in Canada?\nYou will be employed by a partner of ours.",
    )) == []  # fmt: skip


def test_or_remote_is_not_lost() -> None:
    assert understood((
        "This position is located in Texas or fully remote.",
        "This role can be based in Ohio or remote.",
        "The position is remote or based in Colorado.",
        "The job can be performed anywhere or in Ohio.",
        "This job is open to people in the US, Canada, or anywhere.",
        "The position is open to candidates in New York, Washington or remote.",
    )) == []  # fmt: skip


def test_other_sentences_that_only_look_understood() -> None:
    assert understood((
        "You will work from one of our locations in Texas or Ohio.",
        "This is a full-time position at our location in Ohio.",
        "This is a remote position working in US time.",
        "Remote, working in EU time",
        "Candidates residing in Texas are hired full time.",
        "Employees residing in Colorado must be full-time.",
        "Employees working in California must live in California.",
        "Applicants who live in Texas can be hired as contract employees.",
        "This role is available in Canada as a contract position.",
        "This position may be open to candidates in the US and Canada.",
    )) == []  # fmt: skip


def test_west_virginia_is_not_virginia() -> None:
    assert "US-VA" not in str(marks("Open to W. Virginia or Ohio residents only."))


# --- the fingerprint ------------------------------------------------------------------------------


def test_a_note_for_one_long_sentence_does_not_count_for_another() -> None:
    long = "We hire across the country " + "and we care about good tools " * 24
    one = where.mark(BOARD, long + "in these states: Texas, Ohio.")
    other = where.mark(BOARD, long + "in every state but Texas and Ohio.")
    assert one != other


def test_a_note_for_fifty_states_does_not_count_for_thirty_eight() -> None:
    one, other = (f"We can hire in {number} US states." for number in (50, 38))
    assert where.fingerprint(BOARD, one) != where.fingerprint(BOARD, other)
