"""Numbers and dates as a reader expects them, for the page, the README and the pictures."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from typing import SupportsFloat


def half_up(v: SupportsFloat, digits: int = 0) -> Decimal:
    """Round as people do: a half goes up. Python's own ``round`` and ``format`` turn a half to
    the even neighbour, so a median of $182,500 stood on the page as $182k."""
    step = Decimal(1).scaleb(-digits)
    return Decimal(str(v)).quantize(step, rounding=ROUND_HALF_UP)


def whole(v: SupportsFloat | None) -> str:
    return "–" if v is None else f"{half_up(v):,}"


def usd_k(v: SupportsFloat | None) -> str:
    return "–" if v is None else f"${half_up(Decimal(str(v)) / 1000):,}k"


def percent(v: SupportsFloat | None, digits: int = 0) -> str:
    return "–" if v is None else f"{half_up(Decimal(str(v)) * 100, digits)}%"


def day_month(d: date) -> str:
    return f"{d.day} {d:%B}"


def long_day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


def listed(parts: Sequence[str]) -> str:
    """a, b and c"""
    return parts[0] if len(parts) == 1 else ", ".join(parts[:-1]) + " and " + parts[-1]


def days_listed(days: Sequence[date]) -> str:
    """ "1, 10 and 14 December 2026"; with several months "30 November and 1 December 2026"."""
    days = sorted(days)
    out: list[str] = []
    for d, after in zip(days, [*days[1:], None], strict=True):
        if after and (after.year, after.month) == (d.year, d.month):
            out.append(str(d.day))
        elif after and after.year == d.year:
            out.append(day_month(d))
        else:
            out.append(long_day(d))
    return listed(out)


def count(n: int, one: str, many: str = "") -> str:
    return f"{n:,} {one if n == 1 else many or one + 's'}"
