"""Common provider interface and helpers."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from functools import lru_cache
from typing import Any, Protocol

from pydantic import ValidationError

from jobpipe.extract import analyse
from jobpipe.geo import parse_location
from jobpipe.models import Posting
from jobpipe.where import looks_remote, may_say_where, sentences


@dataclass(slots=True)
class ReconJob:
    """Minimal per-job view used by recon (no free text, no personal data)."""

    title: str
    locations: list[str] = field(default_factory=list)
    country_hints: list[str] = field(default_factory=list)
    workplace: str | None = None
    department: str | None = None


@dataclass(slots=True)
class RunContext:
    board: str
    run_date: date
    fetched_at: datetime
    # In memory only, for `where.py`: of each job that looks remote, by its id, the sentences of
    # the ad that may say where one lives. None: nobody asks.
    heard: dict[str, list[str]] | None = None


class Provider(Protocol):
    name: str
    host: str

    def board_url(self, token: str) -> str: ...

    def params(self) -> dict[str, str]: ...

    def ingest_params(self) -> dict[str, str]: ...

    def has_shape(self, payload: Any) -> bool:
        """Is this a job board at all? An error page sent as JSON with HTTP 200 is not: read as
        a board without postings it would close every role of that company."""
        ...

    def items(self, payload: Any) -> list[Any]:
        """The list of the board as it came, with whatever stands in it."""
        ...

    def jobs(self, payload: Any) -> list[dict[str, Any]]: ...

    def company_name(self, payload: Any) -> str | None: ...

    def recon_job(self, job: dict[str, Any]) -> ReconJob: ...

    def posting_fields(self, job: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
        """Allowlisted API fields for a Posting, and the description text (in memory only)."""
        ...

    def whole_ad(self, job: dict[str, Any]) -> str:
        """All of the ad's text, with its line breaks, as HTML (in memory only)."""
        ...


def s(value: Any) -> str | None:
    """Clean optional string."""
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def parse_ts(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    try:
        if isinstance(value, int | float):  # epoch milliseconds (Lever)
            return datetime.fromtimestamp(value / 1000, tz=UTC)
        dt = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
        # Same instant in UTC: a year outside 1-9999 fails here, not when the day is written.
        return dt.astimezone(UTC) if dt.tzinfo else dt.replace(tzinfo=UTC)
    except (ValueError, OverflowError, OSError):
        return None


OLDEST_DATE = datetime(2000, 1, 1, tzinfo=UTC)  # no job board of today is older


def possible_date(value: datetime | None, run_date: date) -> datetime | None:
    """A publish or update date that can be true: not before 2000 and not after tomorrow
    (one day covers every time zone). Anything else is a default such as 1970-01-01 or a
    planned date, and an age worked out from it would be a wrong number."""
    if value is None or value < OLDEST_DATE:
        return None
    return value if value.date() <= run_date + timedelta(days=1) else None


def api_salary(
    low: Any, high: Any, currency: Any, period: str | None
) -> dict[str, float | str | int | None]:
    """The provider's pay fields as one range, or all empty when they cannot be a salary.

    "From" and "to" in the wrong order are put right. A zero, a negative number, a missing
    unit or a currency that is not a three-letter code is no salary: the fields stay empty
    (so a range in the description can still count) and the posting itself is kept."""
    empty: dict[str, float | str | int | None] = dict.fromkeys(
        (
            "api_salary_min",
            "api_salary_max",
            "api_salary_currency",
            "api_salary_period",
            "api_salary_ranges",
        )
    )
    try:
        a = float(low)
        b = float(high) if high not in (None, "", 0) else a
    except (TypeError, ValueError):
        return empty
    code = str(currency or "").strip().upper()
    if not (0 < a < float("inf") and 0 < b < float("inf")) or period is None:
        return empty
    if not re.fullmatch(r"[A-Z]{3}", code):
        return empty
    return {
        "api_salary_min": min(a, b),
        "api_salary_max": max(a, b),
        "api_salary_currency": code,
        "api_salary_period": period,
        "api_salary_ranges": 1,
    }


# Countries that write their own money with a "$". There a "$" alone can be either.
OWN_DOLLAR = frozenset({"AR", "AU", "BR", "CA", "CL", "CO", "HK", "MX", "NZ", "SG", "TW", "UY"})


@lru_cache(maxsize=50_000)
def _own_dollar(location: str | None, country_hint: str | None) -> bool:
    """ "$750,000 - $1,350,000" for a job in Mexico City is in pesos, and "$120,000" in Toronto
    can be in either dollar: read as US dollars it would be a wrong number."""
    return parse_location(location, country_hint).country_code in OWN_DOLLAR


MIN_LISTED_SHARE = 0.9  # of the number of jobs that the answer itself names


def answer_problem(provider: Provider, payload: Any) -> str | None:
    """Why an answer cannot be a complete job board, None when it can. Every job it lacks
    would be counted as closed."""
    if not provider.has_shape(payload):
        return "the answer is JSON but not a job board"
    meta = payload.get("meta") if isinstance(payload, dict) else None
    total = meta.get("total") if isinstance(meta, dict) else None
    listed = len(provider.items(payload))
    if isinstance(total, int) and listed < total * MIN_LISTED_SHARE:
        return f"the answer names {total} jobs but lists {listed}"
    return None


# A place that is written like an address can name a person; the marks' file is public.
_SOMEBODY = re.compile(r"@|\b(?:c/o|attn|care of)\b|(?:\d[\s().-]*){7}", re.IGNORECASE)


def _all_places(named: object, kept: list[str]) -> bool:
    """False when a posting keeps fewer places than its board names (it keeps 25, and 200 letters
    of each): the 26th can be the state that somebody lives in."""
    places = (
        {str(place).strip() for place in named or ()} - {""} if isinstance(named, list) else set()
    )
    return places <= set(kept) and not any(_SOMEBODY.search(place) for place in kept)


def _listen(
    provider: Provider, job: dict[str, Any], posting: Posting, named: object,
    heard: dict[str, list[str]],
) -> None:  # fmt: skip
    """Note what the ad of a remote job may say about where one lives. An ad that cannot be read,
    and a job whose places are not all there, is not noted: a reader of the marks then knows that
    nobody has looked."""
    try:
        if looks_remote(posting.title, posting.locations_all, posting.workplace_type_raw):
            ad = provider.whole_ad(job)
            if ad.strip() and _all_places(named, posting.locations_all):
                heard[posting.posting_id] = [s for s in sentences(ad) if may_say_where(s)]
    except Exception:  # the job itself is sound, and it stays
        heard.pop(posting.posting_id, None)


def to_postings(
    provider: Provider, payload: Any, ctx: RunContext
) -> tuple[list[Posting], list[str]]:
    """Build validated Postings; returns (postings, error messages for invalid jobs)."""
    postings: list[Posting] = []
    errors: list[str] = []
    seen: set[str] = set()
    errors += ["not a job" for item in provider.items(payload) if not isinstance(item, dict)]
    for job in provider.jobs(payload):
        try:
            fields, description = provider.posting_fields(job)
            facts = analyse(description)
        except Exception as exc:  # one malformed job must not drop the board
            errors.append(f"{job.get('id')}: {type(exc).__name__}: {exc}"[:200])
            continue
        description = None  # never kept beyond this point
        for name in ("published_at", "updated_at"):
            fields[name] = possible_date(fields.get(name), ctx.run_date)
        sal = facts.salary
        if sal and sal.bare_dollar and _own_dollar(fields.get("location_raw"),
                                                   fields.get("country_hint")):  # fmt: skip
            sal = None
        fields.update(
            board=ctx.board,
            run_date=ctx.run_date,
            fetched_at=ctx.fetched_at,
            desc_salary_min=sal.min if sal else None,
            desc_salary_max=sal.max if sal else None,
            desc_salary_currency=sal.currency if sal else None,
            desc_salary_period=sal.period if sal else None,
            desc_salary_ranges=facts.salary_ranges if sal else None,
            desc_remote_hint=facts.remote_hint,
            desc_seniority_hint=facts.seniority_hint,
            description_sha256=facts.sha256,
            description_chars=facts.chars,
        )
        try:
            posting = Posting(provider=provider.name, **fields)  # type: ignore[arg-type]
        except ValidationError as exc:
            first = exc.errors()[0]
            errors.append(f"{fields.get('posting_id')}: {first['loc']} {first['msg']}"[:200])
            continue
        if posting.posting_id in seen:
            continue
        seen.add(posting.posting_id)
        postings.append(posting)
        if ctx.heard is not None:
            _listen(provider, job, posting, fields.get("locations_all"), ctx.heard)
    return postings, errors
