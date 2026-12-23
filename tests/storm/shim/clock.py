"""The storm's clock. The time is in a file; every process of a run starts from it, moves it
on by the seconds it really took plus every pause it asked for, and writes it back."""

from __future__ import annotations

import asyncio
import os
import selectors
import time as _time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

_FILE = Path(os.environ["STORM_CLOCK"])
_START = datetime.fromisoformat(_FILE.read_text().strip()).astimezone(UTC)
_REAL0 = _time.monotonic()
_extra = 0.0


def elapsed() -> float:
    return _time.monotonic() - _REAL0 + _extra


def advance(seconds: float) -> None:
    global _extra
    _extra += max(0.0, float(seconds))


def now() -> datetime:
    return _START + timedelta(seconds=elapsed())


def write_back() -> None:
    _FILE.write_text(now().isoformat())


class _Meta(type(datetime)):  # type: ignore[misc]
    def __instancecheck__(cls, obj: object) -> bool:
        return isinstance(obj, datetime)


class StormDatetime(datetime, metaclass=_Meta):
    """``datetime`` with the storm's now; everything it makes is a plain datetime."""

    def __new__(cls, *a: Any, **k: Any) -> Any:
        return datetime(*a, **k)

    @classmethod
    def now(cls, tz: Any = None) -> Any:
        t = now()
        return t.astimezone(tz) if tz else t.replace(tzinfo=None)

    @classmethod
    def utcnow(cls) -> Any:
        return now().replace(tzinfo=None)

    @classmethod
    def today(cls) -> Any:
        return now().replace(tzinfo=None)

    fromisoformat = staticmethod(datetime.fromisoformat)
    fromtimestamp = staticmethod(datetime.fromtimestamp)
    strptime = staticmethod(datetime.strptime)
    combine = staticmethod(datetime.combine)
    fromordinal = staticmethod(datetime.fromordinal)


class StormTime:
    """``time`` with the storm's clock: a sleep takes no real time."""

    def __getattr__(self, name: str) -> Any:
        return getattr(_time, name)

    @staticmethod
    def monotonic() -> float:
        return _REAL0 + elapsed()

    @staticmethod
    def perf_counter() -> float:
        return _REAL0 + elapsed()

    @staticmethod
    def time() -> float:
        return now().timestamp()

    @staticmethod
    def sleep(seconds: float) -> None:
        advance(seconds)


class _Selector(selectors.DefaultSelector):
    """When nothing is ready, the clock jumps to the next timer instead of waiting."""

    def select(self, timeout: float | None = None) -> Any:
        ready = super().select(0 if timeout is not None else 0.01)
        if not ready and timeout is not None and timeout > 0:
            advance(timeout)
        return ready


class StormLoop(asyncio.SelectorEventLoop):
    def __init__(self) -> None:
        super().__init__(_Selector())

    def time(self) -> float:
        return _REAL0 + elapsed()


class StormPolicy(asyncio.DefaultEventLoopPolicy):
    def new_event_loop(self) -> asyncio.AbstractEventLoop:
        return StormLoop()
