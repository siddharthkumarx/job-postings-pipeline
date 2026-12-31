"""Count every number of the public page, the README, status.json and the data files again.

It imports nothing from ``src/`` or ``dbt/``, asks no database, and reads only what is public:
the page with its data files, the files of the repository, and the stored daily files of the
Releases page. The rules are those of the documents (docs/decisions.md, docs/data-contracts.md);
the three tables it shares with the pipeline are published lists that are the definition of a
name: the roles and the levels (``dbt/seeds/role_taxonomy.csv``, ``seniority_rules.csv``) and the
companies (``seeds/boards.csv``).

    python scripts/recount.py                              # the live page and this checkout
    python scripts/recount.py --page site --assets DIR     # a page that was built here
    python scripts/recount.py --csv out.csv                # every number, one line each

Each number gets one verdict: ``same``, ``DIFFERS``, ``not checked`` (nothing public to count it
from, or no rule here knows it) or ``fixed`` (a rule, an address or a version, not a count).
The exit code is 1 when a number differs.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import re
import sys
import urllib.request
from bisect import bisect_right
from collections import Counter, defaultdict
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

PAGE = "https://jobs.steadydata.co/"
RELEASES = "https://github.com/siddharthkumarx/job-postings-pipeline/releases/download"
YEARLY = {"year": 1, "month": 12, "week": 52, "day": 260, "hour": 2080}
DATA_ROLES = ("data_engineer", "analytics_engineer", "data_analyst", "ml_engineer")
BANDS = ((7, "0-7"), (14, "8-14"), (30, "15-30"), (60, "31-60"), (90, "61-90"), (10**9, "91+"))
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
# The names the page gives to the values of the table.
NAMES = {
    "software_engineer": "Software engineer", "data_engineer": "Data engineer",
    "analytics_engineer": "Analytics engineer", "data_analyst": "Data analyst",
    "data_scientist": "Data scientist", "ml_engineer": "ML engineer",
    "devops_sre": "DevOps / SRE", "security": "Security", "product_manager": "Product manager",
    "design": "Design", "qa_test": "QA / test", "it_support": "IT support",
    "hardware_engineer": "Hardware engineer", "solutions_engineer": "Solutions engineer",
    "engineering_manager": "Engineering manager", "other_engineer": "Other engineering",
    "sales": "Sales", "marketing": "Marketing", "customer_success": "Customer success",
    "operations": "Operations", "finance": "Finance", "people_hr": "People / HR",
    "legal": "Legal", "other": "Other", "intern": "Intern", "junior": "Junior", "mid": "Mid",
    "senior": "Senior", "staff_principal": "Staff / principal", "manager": "Manager",
    "director": "Director", "vp_exec": "VP / exec", "greenhouse": "Greenhouse",
    "lever": "Lever", "ashby": "Ashby",
}  # fmt: skip


# ---- plain arithmetic ----------------------------------------------------------------------


def half_up(v: float, digits: int = 0) -> Decimal:
    """182.5 is 183, as a reader rounds; Python's own round() gives 182."""
    return Decimal(repr(v)).quantize(Decimal(1).scaleb(-digits), rounding=ROUND_HALF_UP)


def n0(v: float | None) -> str:
    return "–" if v is None else f"{half_up(v):,}"


def usd_k(v: float | None) -> str:
    return "–" if v is None else f"${half_up(v / 1000):,}k"


def pct(part: float, whole: float) -> str:
    return f"{half_up(100 * part / whole)}%" if whole else "–"


def quantile(values: list[float], q: float) -> float | None:
    if not values:
        return None
    v = sorted(values)
    at = q * (len(v) - 1)
    k = int(at)
    return v[k] if k + 1 == len(v) else v[k] + (v[k + 1] - v[k]) * (at - k)


def median(values: list[float]) -> float | None:
    return quantile(values, 0.5)


# ---- what is public ------------------------------------------------------------------------


def fetch(url: str) -> bytes:
    if not url.startswith("https://"):
        raise ValueError(f"only public addresses are read: {url}")
    req = urllib.request.Request(url, headers={"User-Agent": "recount"})  # noqa: S310
    with urllib.request.urlopen(req, timeout=120) as resp:  # noqa: S310
        return bytes(resp.read())


class Public:
    """The page and its files, from an address or from a folder; stored days from a folder,
    downloaded from the Releases page when they are not there yet."""

    def __init__(self, page: str, root: Path, assets: Path) -> None:
        self.page, self.root, self.assets = page, root, assets

    def of_page(self, name: str) -> bytes:
        if self.page.startswith("http"):
            return fetch(self.page.rstrip("/") + "/" + ("" if name == "index.html" else name))
        return (Path(self.page) / name).read_bytes()

    def asset(self, name: str) -> Path | None:
        path = self.assets / name
        if not path.exists():
            m = re.search(r"(\d{4}-\d\d)-\d\d", name)
            try:
                body = fetch(f"{RELEASES}/bronze-{m.group(1) if m else ''}/{name}")
            except OSError:
                return None
            self.assets.mkdir(parents=True, exist_ok=True)
            path.write_bytes(body)
        return path


# ---- the table, and the history counted from the stored days -------------------------------


def title_rules(
    root: Path, name: str, field: str
) -> list[tuple[str, re.Pattern[str], re.Pattern[str] | None]]:
    with (root / f"dbt/seeds/{name}.csv").open(encoding="utf-8") as fh:
        rows = sorted(csv.DictReader(fh), key=lambda r: int(r["priority"]))
    return [
        (r[field], re.compile(r["pattern"]),
         re.compile(r["exclude_pattern"]) if r["exclude_pattern"] else None)
        for r in rows
    ]  # fmt: skip


LEVEL_WORDS = frozenset(re.findall(r"\w+", """
    senior sr junior jr staff principal lead head of the and a for to in i ii iii iv vp
    director manager intern associate engineer engineering analyst specialist"""))  # fmt: skip


# Signs that no reader sees (soft hyphen, zero-width space and the like) are no part of a title.
UNSEEN = dict.fromkeys([0xAD, *range(0x200B, 0x2010), 0x2060, 0xFEFF])


def work_words(title: str) -> set[str]:
    return set(re.findall(r"[^\W\d_]+", title.lower())) - LEVEL_WORDS


def md5(text: str) -> str:
    return hashlib.md5(text.encode()).hexdigest()  # noqa: S324 - the key of the public table


class Job:
    """One id of one board: the days it was listed, and its fields whenever they changed."""

    __slots__ = ("board", "changes", "days", "key")

    def __init__(self, board: int, key: str) -> None:
        self.board, self.key = board, key
        self.days: list[int] = []
        self.changes: list[tuple[int, tuple[Any, ...]]] = []


FIELDS = ("title", "location_raw", "country_hint", "description_sha256", "published_at")
PAY = tuple(
    f"{x}_salary_{y}" for x in ("api", "desc") for y in ("min", "max", "currency", "period")
)


class History:
    """What was open, new and closed on every stored day, by the rules of D-011, D-023, D-025."""

    def __init__(self, public: Public, days: list[date], removed: set[tuple[str, str]],
                 tracked: set[tuple[str, str]], rules: list[Any]) -> None:  # fmt: skip
        self.days: list[date] = []
        self.rules = rules
        self.families: dict[str, str] = {}
        self.boards: dict[tuple[str, str], int] = {}
        self.status: list[dict[int, str]] = []  # per day: board -> believed status
        self.listed_n: list[int] = []
        self.listed_family: list[Counter[str]] = []
        jobs: dict[tuple[str, str, str], Job] = {}
        for d in days:
            log_file = public.asset(f"board_runs_{d}.parquet")
            ads_file = public.asset(f"postings_{d}.parquet")
            if log_file is None or ads_file is None:
                continue
            self.days.append(d)
            self._day(log_file, ads_file, jobs, removed)
        self._gone_boards(tracked)
        self._periods(jobs)

    def family(self, title: str) -> str:
        if title not in self.families:
            self.families[title] = next(
                (f for f, yes, no in self.rules
                 if yes.search(title) and not (no and no.search(title))), "other"
            )  # fmt: skip
        return self.families[title]

    def _day(self, log_file: Path, ads_file: Path, jobs: dict[tuple[str, str, str], Job],
             removed: set[tuple[str, str]]) -> None:  # fmt: skip
        k = len(self.days) - 1
        log = pq.read_table(log_file, columns=["provider", "board", "status", "postings"])
        status, ads = {}, {}
        for p, b, s, n in zip(*(log[c].to_pylist() for c in log.column_names), strict=True):
            if (p.lower(), b.lower()) in removed:
                continue
            at = self.boards.setdefault((p, b), len(self.boards))
            status[at], ads[at] = s, n
        self._doubt(status, ads)
        self.status.append(status)
        cols = ("provider", "board", "posting_id", *FIELDS, *PAY)
        table = pq.read_table(ads_file, columns=list(cols))
        n = 0
        fams: Counter[str] = Counter()
        for row in zip(*(table[c].to_pylist() for c in cols), strict=True):
            if (row[0].lower(), row[1].lower()) in removed:
                continue
            n += 1
            title = " ".join(row[3].translate(UNSEEN).split())
            family = self.families.get(title) or self.family(title)
            fams[family] += 1
            job = jobs.get(row[:3])
            if job is None:
                at = self.boards.setdefault((row[0], row[1]), len(self.boards))
                job = jobs[row[:3]] = Job(at, md5("|".join(row[:3])))
            elif job.days[-1] == k:
                n -= 1
                fams[family] -= 1
                continue
            job.days.append(k)
            api = row[8] is not None and row[11] is not None
            pay = row[8:12] if api else row[12:16] if row[12] is not None and row[15] else ()
            now = (title, (row[4] or "").strip(), row[5], row[6], row[7], pay, api)
            if not job.changes or job.changes[-1][1] != now:
                job.changes.append((k, now))
        self.listed_n.append(n)
        self.listed_family.append(fams)

    def _doubt(self, status: dict[int, str], ads: dict[int, int]) -> None:
        """D-025: more than a tenth of a provider's boards, and at least 5, at less than half of
        what they listed the read before: these lists count as failed reads."""
        if not hasattr(self, "_before"):
            self._before: dict[int, int] = {}
            self._doubted: dict[int, int] = {}
        provider = {at: p for (p, _), at in self.boards.items()}
        read, fell = Counter[str](), defaultdict(list)
        for at, s in status.items():
            before = self._before.get(at, 0)
            if s == "ok" and before > 0:
                read[provider[at]] += 1
                if ads[at] * 2 < before:
                    fell[provider[at]].append(at)
        for p, boards in fell.items():
            if len(boards) >= 5 and len(boards) > 0.1 * read[p]:
                for at in boards:
                    self._doubted.setdefault(at, self._before[at])
        for at, s in list(status.items()):
            if s != "ok":
                continue
            self._before[at] = ads[at]
            if at in self._doubted:
                if ads[at] * 2 >= self._doubted[at]:
                    del self._doubted[at]
                else:
                    status[at] = "error"

    def _gone_boards(self, tracked: set[tuple[str, str]]) -> None:
        """D-023: board -> [(gone from this day, back on this day or None)]."""
        self.gone: dict[int, list[tuple[int, int | None]]] = defaultdict(list)
        share = []
        provider = {at: p for (p, _), at in self.boards.items()}
        for st in self.status:
            asked, missing = Counter(provider[a] for a in st), Counter[str]()
            for a, s in st.items():
                missing[provider[a]] += s == "not_found"
            share.append({p: missing[p] / asked[p] for p in asked})
        for name, at in self.boards.items():
            first, times, gone = None, 0, None
            asked_last = None
            for k, st in enumerate(self.status):
                s = st.get(at)
                asked_last = k if s else asked_last
                if s == "ok":
                    if gone is not None:
                        self.gone[at].append((gone, k))
                    first, times, gone = None, 0, None
                elif s == "not_found":
                    first = k if first is None else first
                    times += 1
                if (gone is None and first is not None and times >= 2 and s
                        and (self.days[k] - self.days[first]).days >= 7
                        and share[k].get(name[0], 0) < 0.5):  # fmt: skip
                    gone = k
            if gone is not None:
                self.gone[at].append((gone, None))
            elif name not in tracked and asked_last is not None and asked_last + 1 < len(self.days):
                self.gone[at].append((asked_last + 1, None))

    def _periods(self, jobs: dict[tuple[str, str, str], Job]) -> None:
        """Spans of every job over the reads of its board, ids given anew or used again joined."""
        reads: dict[int, dict[int, int]] = defaultdict(dict)  # board -> day -> number of the read
        for k, st in enumerate(self.status):
            for at, s in st.items():
                if s == "ok":
                    reads[at][k] = len(reads[at]) + 1
        self.reads = reads
        parts: list[tuple[str, Job, list[int]]] = []
        for job in jobs.values():
            cuts = []
            for (_, a), (k, b) in zip(job.changes, job.changes[1:], strict=False):
                if (a[0] != b[0] and self.family(a[0]) != self.family(b[0]) and a[3] != b[3]
                        and None not in (a[3], b[3])
                        and b[4] is not None and (a[4] is None or b[4] > a[4])
                        and (a[1] != b[1] or not work_words(a[0]) & work_words(b[0]))):  # fmt: skip
                    cuts.append(k)
            for use, (lo, hi) in enumerate(zip([-1, *cuts], [*cuts, 10**9], strict=True)):
                days = [k for k in job.days if lo <= k < hi]
                key = job.key if use == 0 else md5(f"{job.key}|{use + 1}")
                parts.append((key, job, days))
        gone_at, came_at = defaultdict(list), defaultdict(list)
        for key, job, days in sorted(parts, key=lambda x: x[1].key):
            r = reads[job.board]
            for at, day, places in ((days[0], days[0], came_at), (days[-1], days[-1], gone_at)):
                now = self.fields(job, at)
                if now[3] is not None and day in r and not (places is came_at and r[day] == 1):
                    places[(job.board, now[0], now[1], now[3], r[day])].append(key)
        link: dict[str, tuple[int, str]] = {}
        for (board, title, place, sha, n), keys in came_at.items():
            for twin, key in enumerate(keys):
                for gap in (1, 2):
                    old = gone_at.get((board, title, place, sha, n - gap), [])
                    if twin < len(old):
                        link[key] = (gap, old[twin])
                        break
        best: dict[str, tuple[int, str]] = {}
        for key, (gap, old) in link.items():
            if old not in best or gap < best[old][0]:
                best[old] = (gap, key)
        root = {key: old for old, (_, key) in best.items()}
        together: dict[str, list[tuple[Job, list[int]]]] = defaultdict(list)
        for key, job, days in parts:
            seen = 0
            while key in root and seen < 1000:
                key, seen = root[key], seen + 1
            together[key].append((job, days))
        self.jobs = together
        self.first_seen: dict[str, int] = {}
        self.board_of: dict[str, int] = {}
        self.censored: set[str] = set()
        self.spans: dict[str, list[tuple[int, int, int | None, int | None]]] = {}
        for key, uses in together.items():
            board = uses[0][0].board
            r = reads[board]
            day_of = {n: k for k, n in r.items()}
            ns = sorted({r[k] for _, days in uses for k in days if k in r})
            if not ns:
                continue
            spans, start = [], ns[0]
            for a, b in zip(ns, [*ns[1:], None], strict=True):
                if b is None or b - a > 2:
                    second = day_of.get(a + 2)
                    missed = day_of[a + 1] if second is not None else None
                    spans.append((day_of[start], day_of[a], missed, second))
                    start = b if b is not None else start
            self.spans[key], self.board_of[key] = spans, board
            self.first_seen[key] = spans[0][0]
            if ns[0] == 1:
                self.censored.add(key)

    @staticmethod
    def fields(job: Job, k: int) -> tuple[Any, ...]:
        """What the ad said on its last listing on or before day ``k``."""
        at = bisect_right(job.changes, k, key=lambda c: c[0]) - 1
        return job.changes[max(at, 0)][1]

    def said(self, key: str, k: int) -> tuple[Any, ...]:
        """The fields of a job as listed last on or before day ``k``, under whatever id."""
        uses = [(max(d for d in days if d <= k), job)
                for job, days in self.jobs[key] if days[0] <= k]  # fmt: skip
        day, job = max(uses, key=lambda x: x[0])
        return self.fields(job, day)

    def is_gone(self, board: int, k: int) -> bool:
        return any(a <= k and (b is None or b > k) for a, b in self.gone.get(board, []))

    def open_on(self, k: int) -> list[str]:
        return [
            key for key, spans in self.spans.items()
            if any(a <= k and (c is None or c > k) for a, _, _, c in spans)
            and not self.is_gone(self.board_of[key], k)
        ]  # fmt: skip

    def quiet(self, provider: str) -> bool:
        """No board of the provider was doubted on the newest day or answered again on it."""
        name = {at: p for (p, _), at in self.boards.items()}
        now, before = self.status[-1], self.status[-2] if len(self.status) > 1 else {}
        return not any(name[b] == provider for b in self._doubted) and not any(
            s == "ok" and before.get(b, "ok") != "ok" and self.reads[b][len(self.days) - 1] > 1
            for b, s in now.items() if name[b] == provider
        )  # fmt: skip

    def new_on(self, k: int) -> list[str]:
        return [x for x, first in self.first_seen.items() if first == k and x not in self.censored]

    def closed_on(self, k: int) -> list[str]:
        return [x for x, spans in self.spans.items() if any(c == k for *_, c in spans)]


# ---- the page as a tree --------------------------------------------------------------------

VOID = {"meta", "link", "br", "img", "input", "hr", "line", "path", "rect", "stop"}


class Node:
    def __init__(self, tag: str, attrs: dict[str, str], up: Node | None) -> None:
        self.tag, self.attrs, self.up = tag, attrs, up
        self.kids: list[Node | str] = []

    def all(self, tag: str = "", cls: str = "") -> list[Node]:
        out = []
        for kid in self.kids:
            if isinstance(kid, Node):
                if (not tag or kid.tag == tag) and (not cls or cls in kid.classes):
                    out.append(kid)
                out += kid.all(tag, cls)
        return out

    def one(self, tag: str = "", cls: str = "") -> Node | None:
        return next(iter(self.all(tag, cls)), None)

    @property
    def classes(self) -> list[str]:
        return self.attrs.get("class", "").split()

    @property
    def text(self) -> str:
        parts = [k if isinstance(k, str) else k.text for k in self.kids]
        return " ".join("".join(parts).split())


class Tree(HTMLParser):
    def __init__(self, html: str) -> None:
        super().__init__(convert_charrefs=True)
        self.root = self.at = Node("page", {}, None)
        self.feed(html)

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {k: v or "" for k, v in attrs}, self.at)
        self.at.kids.append(node)
        if tag not in VOID:
            self.at = node

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.at.kids.append(Node(tag, {k: v or "" for k, v in attrs}, self.at))

    def handle_endtag(self, tag: str) -> None:
        node: Node | None = self.at
        while node is not None and node.tag != tag:
            node = node.up
        if node is not None and node.up is not None:
            self.at = node.up

    def handle_data(self, data: str) -> None:
        # A browser shows a title inside a drawing as its tooltip: a text of its own.
        self.at.kids.append(data)


# ---- comparing -----------------------------------------------------------------------------

FIXED = re.compile(
    r"SHA-256|HTTP \d+|CC BY-NC 4\.0|by-nc-4\.0|Noncommercial(?: License)?(?:%20| )1\.0\.0|"
    r"1080|©\s*\d+|Python 3\.\d+|WOFF2|D-\d{3}|10K<n<100K|#[0-9A-Fa-f]{6}\b|"
    # rules and promises: no counts
    r"counts 2,080 times|fewer than 20 salaries|07:41 UTC|within 24 hours|"
    r"at least 40% technical titles|"
    r"[Uu]p to 1,000 (?:real )?rows|within 48 hours|^\d\. "
)


class Report:
    def __init__(self) -> None:
        self.rows: list[tuple[str, str, str, str, str]] = []

    def add(self, where: str, label: str, shown: str, counted: str, verdict: str = "") -> None:
        verdict = verdict or ("same" if shown == counted else "DIFFERS")
        self.rows.append((where, label, shown, counted, verdict))

    def numbers(self, where: str, label: str, shown: str, counted: str) -> None:
        """Compare number by number, so that a wrong one in a long sentence stands alone."""
        a, b = NUMBER.findall(shown), NUMBER.findall(counted)
        if len(a) != len(b):
            self.add(where, label, shown, counted)
            return
        for x, y in zip(a, b, strict=True):
            self.add(where, label, x, y)

    def text(self, where: str, text: str, known: Iterable[tuple[str, Callable[..., Any]]]) -> None:
        """Every number of a free text: explained by a pattern, fixed, or not checked.

        A pattern holds one group per number; its function gives the numbers counted again."""
        left = text
        for pattern, count in known:
            for m in list(re.finditer(pattern, left)):
                want = count(*m.groups()) if count.__code__.co_argcount else count()
                want = want if isinstance(want, list | tuple) else [want]
                for x, y in zip(m.groups(), want, strict=True):
                    label = " ".join(m.group(0).split())[:70]
                    if y is None:
                        self.add(where, label, x, "", "not checked")
                    else:
                        self.add(where, label, x, str(y))
                left = left.replace(m.group(0), " " * 3, 1)
        for m in FIXED.finditer(left):
            self.add(where, m.group(0), m.group(0), "", "fixed")
        left = FIXED.sub(" ", left)
        for m in NUMBER.finditer(left):
            around = " ".join(left[max(0, m.start() - 35) : m.end() + 35].split())
            self.add(where, around, m.group(0), "", "not checked")


class Counted:
    """Everything the page can show, counted once from the table and the history."""

    def __init__(self, table: dict[str, dict[str, Any]], history: History, st: dict[str, Any],
                 runs: list[dict[str, Any]], manifest: dict[str, Any], boards: Counter[str],
                 rules_id: str) -> None:  # fmt: skip
        self.h, self.st, self.runs, self.manifest = history, st, runs, manifest
        self.taxonomy, self.tracked = rules_id, boards
        self.files: dict[str, int] = {}  # month -> bytes of its file
        self.rows_in_files = 0
        self.day = history.days[-1]
        k = self.k = len(history.days) - 1
        self.table = table
        self.open = [r for r in table.values() if r["is_open"]]
        self.us = [r for r in self.open if r["country_code"] == "US"]
        self.data = [r for r in self.open if r["role_family"] in DATA_ROLES]
        status = history.status[k]
        self.boards = len(status)
        self.boards_ok = sum(s == "ok" for s in status.values())
        self.unread = self.boards - self.boards_ok
        self.boards_gone = sum(history.is_gone(b, k) for b in status)
        by_key = set(history.open_on(k))
        ok_boards = {b for b, s in status.items() if s == "ok"}
        listed = {x for x in by_key if any(days and days[-1] == k for _, days in history.jobs[x])}
        self.listed = len(listed)
        self.missing_once = sum(
            x not in listed and history.board_of[x] in ok_boards for x in by_key
        )
        self.on_unread = len(by_key) - self.listed - self.missing_once
        # two job boards of one company are one company
        self.companies_open = len({r["company_name"] for r in self.open})
        self.new, self.closed = history.new_on(k), history.closed_on(k)
        self.history_open = by_key
        self.unread_there = sum(s != "ok" and not history.is_gone(b, k) for b, s in status.items())
        self._since_the_run_before()

    def _since_the_run_before(self) -> None:
        """Every way for a role to come into the count or to leave it since the run before."""
        h, k = self.h, self.k
        before = set(h.open_on(k - 1)) if k else set()
        came, left = self.history_open - before, before - self.history_open
        was_gone = {x for x in came if k and h.is_gone(h.board_of[x], k - 1)}
        first = {x for x in came if h.first_seen[x] == k and x in h.censored} - was_gone
        self.open_before = len(before)
        self.on_returned, self.on_first_read = len(was_gone), len(first)
        self.reopened = len(came - was_gone - first - set(self.new))
        self.on_gone = sum(h.is_gone(h.board_of[x], k) for x in left - set(self.closed))

    def repeated(self) -> int:
        """Open ads that repeat the company, title and place of another open ad."""
        same = Counter((r["company_name"], r["title"], r["location_raw"]) for r in self.open)
        return sum(n - 1 for n in same.values())

    def without_a_run(self) -> list[date]:
        have, first = set(self.h.days), self.h.days[0]
        return [
            d for n in range((self.day - first).days) if (d := first + timedelta(n)) not in have
        ]

    def hiring_on(self, provider: str) -> int:
        return len({r["company_name"] for r in self.open if r["provider"] == provider})

    @staticmethod
    def mid(r: dict[str, Any]) -> float | None:
        lo, hi = r["salary_min_usd_annual"], r["salary_max_usd_annual"]
        return None if lo is None else (lo + hi) / 2

    def pay(self, rows: Iterable[dict[str, Any]]) -> list[float]:
        return [m for r in rows if (m := self.mid(r)) is not None and r["country_code"] == "US"]

    def count(self, rows: Iterable[dict[str, Any]], field: str) -> Counter[Any]:
        return Counter(r[field] for r in rows)

    def ages(self, earlier: bool = False) -> list[int]:
        """Days since the job board's own publish date, of the open roles that have one, or
        (``earlier``) since the day the role was first seen when that is before it."""
        out = []
        for r in self.open:
            if r["published_at"] is not None:
                since = r["published_at"].astimezone(UTC).date()
                age = (self.day - (min(since, r["first_seen"]) if earlier else since)).days
                if age >= 0:
                    out.append(age)
        return out

    def days_open(self) -> list[int]:
        return [
            r["days_open"] for r in self.table.values()
            if r["closed_on"] is not None and not r["left_censored"]
        ]  # fmt: skip

    # -- the runs --------------------------------------------------------------------------

    def ledger(self) -> dict[str, Any]:
        best: dict[str, int] = {}
        worth = {"published": 2, "held": 1}
        for r in self.runs:
            w = worth.get(r["status"], 0)
            best[r["run_date"]] = max(best.get(r["run_date"], 0), w)
        first, last = min(best), max(best)
        due = (date.fromisoformat(last) - date.fromisoformat(first)).days + 1
        published = sum(v == 2 for v in best.values())
        return {
            "first_run": first, "last_run": last, "days_running": due,
            "last_status": {2: "published", 1: "held", 0: "failed"}[best[last]],
            "last_published": max((d for d, v in best.items() if v == 2), default=None),
            "runs_published": published, "missed_runs": due - published,
            "runs_held": sum(v == 1 for v in best.values()),
            "runs_failed": sum(v == 0 for v in best.values()),
            "attempts": len(self.runs),
            "failed_attempts": sum(r["status"] == "failed" for r in self.runs),
            "held_attempts": sum(r["status"] == "held" for r in self.runs),
        }  # fmt: skip

    def delays(self) -> dict[str, Any]:
        """Hours after 07:41 UTC of each day's first published start, over the last 14 days; a
        day whose first run was started by hand says nothing about the scheduler."""
        starts: dict[date, list[datetime]] = defaultdict(list)
        hand: set[datetime] = set()
        for r in self.runs:
            if r.get("kind", "daily") == "daily" and r["status"] == "published":
                at = datetime.fromisoformat(r["started_at"]).astimezone(UTC)
                starts[date.fromisoformat(r["run_date"])].append(at)
                if r.get("event", "schedule") != "schedule":
                    hand.add(at)
        end = max(
            date.fromisoformat(r["run_date"])
            for r in self.runs
            if r.get("kind", "daily") == "daily"
        )
        hours, delivered, by_hand = [], 0, 0
        for back in range(14):
            d = end - timedelta(days=back)
            due = datetime(d.year, d.month, d.day, 7, 41, tzinfo=UTC)
            delivered += d in starts
            after = sorted(s for s in starts.get(d, []) if s >= due and s.date() == d)
            if after and after[0] in hand:
                by_hand += 1
            elif after:
                hours.append((after[0] - due).total_seconds() / 3600)
        first = min(date.fromisoformat(r["run_date"]) for r in self.runs)
        return {
            "days": min(14, (end - first).days + 1), "delivered": delivered,
            "runs": len(hours), "by_hand": by_hand,
            "min": f"{half_up(min(hours), 1)}" if hours else "",
            "median": f"{half_up(median(hours) or 0, 1)}" if hours else "",
            "max": f"{half_up(max(hours), 1)}" if hours else "",
        }  # fmt: skip


def names(counts: Counter[Any] | dict[str, int]) -> dict[str, int]:
    return {NAMES.get(k, str(k)): n for k, n in counts.items()}


# ---- the page ------------------------------------------------------------------------------


def chart_rows(fig: Node) -> list[tuple[str, str]]:
    out = []
    for li in fig.all("li"):
        label = li.one(cls="bar-label") or li.one(cls="col-label")
        value = li.one(cls="bar-value") or li.one(cls="col-value")
        if label and value:
            tag = label.one(cls="tag-look")
            name = label.text.removesuffix(tag.text).strip() if tag else label.text
            out.append((name, value.text))
    return out


class Page:
    """Goes over the page once; what no rule here knows is reported as not checked."""

    def __init__(self, html: str, c: Counted, out: Report) -> None:
        self.c, self.out = c, out
        self.root = Tree(html).root
        self.done: set[int] = set()
        self.listed: set[str] = set()
        self.tiles()
        for fig in self.root.all("figure"):
            self.figure(fig)
        for table in self.root.all("table"):
            self.table(table)
        self.folds(self.root, "page, list", "tr")
        self.whole()
        self.late()
        self.sentences()

    def mark(self, node: Node) -> None:
        self.done.add(id(node))
        for kid in node.all():
            self.done.add(id(kid))

    def rows(self, where: str, shown: list[tuple[str, str]], counted: dict[str, str]) -> None:
        for name, value in shown:
            if name not in counted:
                self.out.add(where, name, value, "", "not checked")
            elif NUMBER.search(value):
                self.out.numbers(where, name, value, counted[name])
            else:
                self.out.add(where, name, value, counted[name])
        for name in counted.keys() - {n for n, _ in shown}:
            if NUMBER.search(counted[name]) and counted[name] not in ("0", "0%"):
                self.out.add(where, f"{name} is left out", "", counted[name])

    def whole(self) -> None:
        """A number that is gone: every tile and every chart stands on the page."""
        tiles = [li.text for li in self.root.all("li", "kpi")]
        charts = [cap.text for cap in self.root.all("figcaption")]
        c = self.c
        enough: dict[str, Any] = {
            "pay by role": self.pay_by("role_family"),
            "pay by level": self.pay_by("seniority"),
            "days open": c.days_open(),
            "age": c.ages(),
        }
        for what, want, have in (("tile", MUST_TILES, tiles), ("chart", MUST_CHARTS, charts)):
            for name, words in want.items():
                if not enough.get(name, True):
                    continue
                there = any(re.match(words, x.lower()) for x in have)
                self.out.add(f"page, {what}s", name, "there" if there else "missing", "there")

    def late(self) -> None:
        """The sentence that a script shows when the next run is not in: its hour and its days."""
        note = next((p for p in self.root.all("p") if p.attrs.get("data-due")), None)
        if note is None:
            return
        due = datetime.combine(self.c.day + timedelta(days=1), datetime.min.time(), UTC)
        due += timedelta(hours=9, minutes=41)  # two hours after the time of the schedule
        self.out.add("page, late note", "from when it shows", note.attrs["data-due"],
                     f"{due:%Y-%m-%dT%H:%M:%SZ}")  # fmt: skip
        known = [
            (rf"The run of {DAY} is not in", the_day(self.c.day + timedelta(days=1))),
            (rf"the numbers of {DAY}", the_day(self.c.day)),
        ]
        for name in ("data-late", "data-old"):
            self.out.text("page, late note", note.attrs.get(name, ""), known)

    def drawn(self, where: str, title: str, fig: Node) -> None:
        """Does a bar say what its number says? Lengths against the largest number of the chart,
        ranges against the scale above them, and the words shown at a touch."""
        bars = []
        for li in fig.all("li"):
            bar = li.one("span", "bar") or li.one("span", "col")
            value = li.one(cls="bar-value") or li.one(cls="col-value")
            size = re.search(r"([\d.]+)%", bar.attrs.get("style", "")) if bar else None
            number = NUMBER.search(value.text) if value else None
            if bar and value and size and number:
                bars.append((float(size.group(1)), float(number.group(0).replace(",", "")),
                             value.text, bar.attrs.get("title", "")))  # fmt: skip
        top = max((v for _, v, _, _ in bars), default=0) or 1
        wrong = said = 0
        for size, v, text, tip in bars:
            rounded = 100 / top if text.endswith("%") else 0.06  # "29%" was drawn from 28.91%
            wrong += abs(size - max(0.5, 100 * v / top)) > max(rounded, 0.51 if v == 0 else 0)
            said += NUMBER.findall(tip.rpartition(": ")[2]) != NUMBER.findall(text)
        if bars:
            self.out.add(where, f"{len(bars)} bars, another length than their number", str(wrong),
                         "0")  # fmt: skip
            self.out.add(where, f"{len(bars)} bars, another number at a touch", str(said), "0")
        self.scale(where, title, fig)

    def scale(self, where: str, title: str, fig: Node) -> None:
        ticks = [
            (float(s.group(1)), float(k.group(1)))
            for x in fig.all(cls="range-ticks") for y in x.all("span")
            if (s := re.search(r"left:([\d.]+)%", y.attrs.get("style", "")))
            and (k := re.fullmatch(r"\$(\d+)k", y.text))
        ]  # fmt: skip
        if len(ticks) < 2:
            return
        (x0, k0), (x1, k1) = ticks[0], ticks[-1]
        per = (x1 - x0) / (k1 - k0)
        pay = self.pay_by("seniority" if re.search(r"by (seniority|level)", title.lower())
                          else "role_family")  # fmt: skip
        wrong = n = 0
        for li in fig.all("li"):
            name, box = li.one(cls="bar-label"), li.one(cls="range-track")
            if name is None or box is None:
                continue
            have = pay.get(name.text)
            q = [usd_k(quantile(have, x)) for x in (0.25, 0.75, 0.5)] if have else []
            shown = re.findall(r"\$\d+k", box.attrs.get("title", ""))
            if q:  # the page names the three in one order or the other
                low_to_high = [q[0], q[2], q[1]]
                shown.sort(key=lambda x: int(x[1:-1]))
                self.out.add(where, f"{name.text}, at a touch", " ".join(shown),
                             " ".join(low_to_high))  # fmt: skip
            left = [re.findall(r"([\d.]+)%", s.attrs.get("style", "")) for s in box.all("span")]
            at = [float(left[0][0]), float(left[0][0]) + float(left[0][1]), float(left[1][0])]
            for x, k in zip(at, q, strict=False):
                n += 1
                wrong += abs(x - (x0 + per * (float(k[1:-1]) - k0))) > 0.6 * per + 0.2
        self.out.add(where, f"{n} marks at another place than their amount", str(wrong), "0")

    def tiles(self) -> None:
        for li in self.root.all("li", "kpi"):
            label, value, sub = (li.one(cls=x) for x in ("label", "value", "sub"))
            assert label is not None and value is not None
            words = f"{label.text}: {value.text}" + (f" ({sub.text})" if sub else "")
            self.out.text("page, tiles", words, TILES(self.c))
            self.mark(li)

    def figure(self, fig: Node) -> None:
        cap = fig.one("figcaption")
        title = cap.text if cap else ""
        where = f"page, chart '{re.sub(r' *[(].*', '', title)}'"
        svg = fig.one("svg")
        if svg is not None:
            self.lines(where, title, fig, svg)
        else:
            counted = self.bars(title)
            if counted is None:
                for name, value in chart_rows(fig):
                    self.out.add(where, name, value, "", "not checked")
            else:
                self.rows(where, chart_rows(fig), counted)
        self.folds(fig, where, "li")
        self.drawn(where, title, fig)
        for ticks in fig.all(cls="range-ticks"):
            self.out.add(where, "scale", ticks.text, "", "fixed")
        if cap and NUMBER.search(title):
            self.out.text(where, title, CAPTIONS(self.c))
        self.mark(fig)

    def folds(self, node: Node, where: str, row: str) -> None:
        """ "Show 14 more": as many rows as the fold holds."""
        for fold in node.all("details", "more"):
            summary = fold.one("summary")
            if summary is not None and id(summary) not in self.done:
                rows = sum(1 for x in fold.all(row) if not x.one("th"))
                self.out.numbers(where, summary.text, summary.text, f"Show {rows} more")
                self.done.add(id(summary))

    def bars(self, title: str) -> dict[str, str] | None:
        c = self.c
        t = title.lower()
        if t.startswith("open roles by role family"):
            return {k: n0(v) for k, v in names(c.count(c.open, "role_family")).items()}
        if t.startswith("open roles by job board") or t.startswith("open roles by job-board"):
            live = Counter(r["provider"] for r in c.open)
            if "job board" in t:  # the old page: "cos" were the boards on the list
                return {NAMES[p]: f"{n0(live[p])} · {n0(n)} cos" for p, n in c.tracked.items()}
            return {NAMES[p]: f"{n0(live[p])} {n0(c.hiring_on(p))} companies" for p in c.tracked}
        if t.startswith("open data roles by"):
            return {k: n0(v) for k, v in names(c.count(c.data, "seniority")).items()}
        if t.startswith("open data roles") and "states" not in t:
            have = c.count(c.data, "role_family")
            return {NAMES[f]: n0(have[f]) for f in DATA_ROLES}
        if "top states" in t or "ten states" in t:
            states = Counter(r["state_code"] for r in c.data
                             if r["country_code"] == "US" and r["state_code"])  # fmt: skip
            top = sorted(states.items(), key=lambda x: (-x[1], x[0]))[:10]
            return {s: n0(n) for s, n in top}
        if t.startswith(("annual usd salary", "us salaries by")):
            field = "seniority" if re.search(r"by (seniority|level)", t) else "role_family"
            return {k: f"{usd_k(median(v))} n={n0(len(v))}" for k, v in self.pay_by(field).items()}
        if t.startswith(("days open", "days that closed roles")):
            return self.shares(c.days_open(), "0%")
        if t.startswith(("age of open roles", "age of the open roles")):
            counts = Counter(band(a) for a in c.ages("of the open" in t))
            return {b: n0(counts[b]) for _, b in BANDS if counts[b]}
        return None

    @staticmethod
    def shares(days: list[int], none: str) -> dict[str, str]:
        counts = Counter(band(d) for d in days)
        return {b: pct(counts[b], len(days)) if days else none for _, b in BANDS}

    def pay_by(self, field: str) -> dict[str, list[float]]:
        groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
        for r in self.c.table.values():
            groups[NAMES[r[field]]].append(r)
        paid = {k: self.c.pay(rows) for k, rows in groups.items()}
        return {k: v for k, v in paid.items() if len(v) >= 20}

    def series(self, title: str) -> dict[str, list[int]] | None:
        h = self.c.h
        t = title.lower()
        if t.startswith("postings listed per run"):
            return {"Listed": h.listed_n}
        if t.startswith("new vs closed") or t.startswith("new and closed"):
            return {
                "New roles": [len(h.new_on(k)) for k in range(len(h.days))],
                "Closed roles": [len(h.closed_on(k)) for k in range(len(h.days))],
            }
        family = next((f for f in DATA_ROLES if t.startswith(NAMES[f].lower() + ":")), None)
        listed = [x[family] for x in h.listed_family] if family else []
        return {NAMES[family]: listed, "Listed": listed} if family else None

    def lines(self, where: str, title: str, fig: Node, svg: Node) -> None:
        series = self.series(title)
        days = [d.isoformat() for d in self.c.h.days]
        for tip in svg.all("title"):
            m = re.fullmatch(r"(.+) · (\S+): ([\d,]+)", tip.text)
            if series is None or not m or m.group(1) not in series or m.group(2) not in days:
                self.out.add(where, tip.text, tip.text, "", "not checked")
                continue
            self.out.add(where, f"{m.group(1)}, {m.group(2)}", m.group(3),
                         n0(series[m.group(1)][days.index(m.group(2))]))  # fmt: skip
        dots: dict[str, list[tuple[float, float, float]]] = defaultdict(list)
        for dot in svg.all("circle"):
            m = re.fullmatch(r"(.+) · (\S+): ([\d,]+)", dot.text)
            if m:
                dots[m.group(1)].append((date.fromisoformat(m.group(2)).toordinal(),
                    float(m.group(3).replace(",", "")), float(dot.attrs["cy"])))  # fmt: skip
        points = [x for v in dots.values() for x in v]
        if points:
            most = max(v for _, v, _ in points) or 1
            box = re.findall(r"[\d.]+", svg.attrs.get("viewbox", "0 0 640 200"))
            high = float(box[3])
            wrong = sum(abs(y - (high - 10 - (high - 20) * v / most)) > 0.06 for _, v, y in points)
            self.out.add(where, f"{len(points)} points at another height than their number",
                         str(wrong), "0")  # fmt: skip
        drawn = series or {}
        if len({id(v) for v in drawn.values()}) == 1:  # one line under one of two names
            name = next((x for x in drawn if x in dots), "Listed")
            drawn = {name: next(iter(drawn.values()))}
        for name, have in drawn.items():
            first = 1 if name.startswith("New") else 2 if name.startswith("Closed") else 0
            old = "vs" in title  # the page before D-032 drew the days nobody could count
            self.out.add(where, f"{name}, days drawn", str(len(dots[name])),
                         str(len(have) if old else max(0, len(have) - first)))  # fmt: skip
        values = series or {}
        for end in fig.all(cls="end-label"):
            words, _, on = end.text.partition(" on ")
            if on:
                self.out.add(where, f"{words}, its day", on, days[-1])
            m = re.fullmatch(r"(.+?) ([\d,]+)", words)
            if m and m.group(1) in values:
                self.out.add(where, f"{m.group(1)}, newest", m.group(2), n0(values[m.group(1)][-1]))
            else:
                self.out.add(where, end.text, end.text, "", "not checked")
        for axis in fig.all(cls="axis-row"):
            most = max((x for v in values.values() for x in v), default=0)
            # new roles are counted from the second run on
            from_ = days[1] if axis.text.startswith(days[1]) and len(values) > 1 else days[0]
            want = f"{from_} max {n0(most)} {days[-1]}"
            self.out.add(where, "axis", axis.text, want, "" if series else "not checked")

    def table(self, table: Node) -> None:
        head = [th.text for th in (table.one("thead") or table).all("th")]
        box: Node | None = table
        while box is not None and box.tag != "details":
            box = box.up
        summary = box.one("summary") if box else None
        cap = table.one("caption")
        title = cap.text if cap else summary.text if summary else ""
        rows = [[x.text for x in tr.kids if isinstance(x, Node)]
                for tr in (table.one("tbody") or table).all("tr")]  # fmt: skip
        folded = summary is not None and summary.text.startswith("Show ")
        where = f"page, table '{'companies' if folded else title.removeprefix('Table: ')}'"
        counted = self.cells(head, title)
        for row in rows:
            want = counted.get(row[0]) if counted else None
            if want is None:
                self.out.add(where, " | ".join(row)[:80], " ".join(row[1:]), "", "not checked")
                continue
            for name, x, y in zip(head[1:], row[1:], want, strict=True):
                self.out.add(where, f"{row[0]}, {name}", x, y)
        there = {r[0] for r in rows}
        if head[0] == "Company":  # one list in two tables
            self.listed |= there
            there = self.listed
        later = [x for x in self.root.all("table") if id(x) not in self.done and x is not table]
        more = [x for x in later if (th := x.one("th")) and th.text == head[0] == "Company"]
        if counted is not None and "older" not in title.lower() and not more:
            for name in counted.keys() - there:
                self.out.add(where, f"{name} is left out", "", " ".join(counted[name]))
        self.mark(table)
        if cap and NUMBER.search(title):
            self.out.text(where, title, CAPTIONS(self.c))
        elif summary and not folded and NUMBER.search(summary.text):
            self.out.text(where, summary.text, CAPTIONS(self.c))
        if summary and not folded:
            self.mark(summary)

    def cells(self, head: list[str], title: str) -> dict[str, list[str]] | None:
        """First cell of a row -> the other cells, counted again."""
        c, h = self.c, self.c.h
        days = [d.isoformat() for d in h.days]
        if head[0] == "Run date" and len(head) == 2:
            return {d: [n0(n)] for d, n in zip(days, h.listed_n, strict=True)}
        if head[0] == "Run date" and len(head) == 5:
            family = {name: f for f, name in NAMES.items()}
            return {d: [n0(n[family[x]]) for x in head[1:]]
                    for d, n in zip(days, h.listed_family, strict=True)}  # fmt: skip
        if head[0] == "Run date":
            # nobody can know a new role on the first run or a closed one before the third
            return {
                d: [n0(len(h.new_on(k)) if k > 0 else None),
                    n0(len(h.closed_on(k)) if k > 1 else None)]
                for k, d in enumerate(days)
            }  # fmt: skip
        if head[:2] == ["Role", "Open"] or head[:2] == ["Role", "Open roles"]:
            out = {}
            for f in DATA_ROLES:
                rows = [r for r in c.data if r["role_family"] == f]
                if rows:
                    away = sum(r["remote_type"] == "remote" for r in rows)
                    share = pct(away, len(rows))
                    cells = {"Remote share": share, "Remote": share, "Open": n0(len(rows))}
                    pay = usd_k(median(c.pay(rows)))
                    out[NAMES[f]] = [
                        cells.get(x.replace("Open roles", "Open"), pay) for x in head[1:]
                    ]
            return out
        if "p25" in head or "Lower quarter" in " ".join(head):
            field = "seniority" if head[0] in ("Level", "Seniority") else "role_family"
            return {
                k: [usd_k(quantile(v, q)) for q in (0.25, 0.5, 0.75)] + [n0(len(v))]
                for k, v in self.pay_by(field).items()
            }
        if head[0] == "Company":
            return self.companies(head)
        return None

    def companies(self, head: list[str]) -> dict[str, list[str]]:
        c = self.c
        live = Counter((r["company_name"], r["provider"]) for r in c.open)
        us = Counter((r["company_name"], r["provider"]) for r in c.us)
        top = sorted(live, key=lambda x: (-live[x], *x))[:25]
        cells = {
            x: {
                "Board": NAMES[x[1]],
                "Job board": NAMES[x[1]],
                "Open roles": n0(live[x]),
                "US roles": n0(us[x]),
                "In the US": n0(us[x]),
            }
            for x in top
        }
        return {x[0]: [cells[x][name] for name in head[1:]] for x in top}

    def sentences(self) -> None:
        """Every text that is left: the smallest blocks that hold it, one by one."""
        blocks = {"p", "li", "h1", "h2", "h3", "summary", "figcaption", "caption", "dt", "dd",
                  "a", "span", "title", "div", "td"}  # fmt: skip
        known = SENTENCES(self.c)

        def walk(node: Node) -> None:
            if id(node) in self.done or node.tag in ("script", "style", "head"):
                return
            inner = [k for k in node.kids if isinstance(k, Node)]
            whole = node.tag in ("p", "h1", "h2", "h3", "li", "summary", "td")
            loose = any(isinstance(k, str) and NUMBER.search(k) for k in node.kids)
            if node.tag in blocks and (whole or loose):
                if NUMBER.search(node.text):
                    self.out.text("page, text", node.text, known)
                return
            for kid in inner:
                walk(kid)

        walk(self.root)
        for meta in self.root.all("meta"):
            what = meta.attrs.get("name") or meta.attrs.get("property") or ""
            if what.endswith(("description", "title")):
                self.out.text(f"page, {what}", meta.attrs.get("content", ""), known)


MUST_TILES = {
    "open roles": r"open roles \d",
    "companies": r"companies (?:hiring|with open roles|tracked) \d",
    "share in the US": r"open roles in the us \d",
    "US roles with salary": r"us roles with (?:salary|pay) \d",
    "open data roles": r"open data roles \d",
    "daily runs": r"daily runs delivered \d",
}
MUST_CHARTS = {
    "listed per run": r"postings listed per run",
    "new and closed": r"new (?:and|vs) closed",
    "role families": r"open roles by role family",
    "job boards": r"open roles by job.board",
    "data roles": r"open data roles (?!by)",
    "data roles by level": r"open data roles by (?:level|seniority)",
    "states": r"open us data roles|.*top states",
    "pay by role": r"us salaries by role|annual usd salary, us roles",
    "pay by level": r"(?:us salaries|annual usd salary) by (?:level|seniority)",
    "days open": r"days (?:open|that closed)",
    "age": r"age of ",
    **{NAMES[f]: rf"{NAMES[f].lower()}: " for f in DATA_ROLES},
}


def band(days: int) -> str:
    return next(name for top, name in BANDS if days <= top)


def TILES(c: Counted) -> list[tuple[str, Callable[..., Any]]]:  # noqa: N802
    run = c.ledger()
    paid = sum(c.mid(r) is not None for r in c.us)
    away = sum(r["remote_type"] == "remote" for r in c.open)
    return [
        (r"Companies tracked: ([\d,]+)", lambda: n0(c.boards)),
        (r"([\d,]+) boards read in the latest run", lambda: n0(c.boards_ok)),
        (r"Companies with open roles: ([\d,]+)", lambda: n0(c.companies_open)),
        (r"Companies hiring: ([\d,]+)", lambda: n0(c.companies_open)),
        (r"([\d,]+) of ([\d,]+) job boards read",
         lambda: [n0(c.boards_ok), n0(c.boards - c.boards_gone)]),
        (r"\(on (\d+) (\w+) (\d{4})\)", lambda *_: long_day(c.day).split()),
        (r"Open roles: ([\d,]+)", lambda: n0(len(c.open))),
        (r"latest run (\d{4}-\d\d-\d\d)", lambda: c.day.isoformat()),
        (r"Open roles in the US: (\d+%)", lambda: pct(len(c.us), len(c.open))),
        (r"Remote: (\d+%)", lambda: pct(away, len(c.open))),
        (r"Open data roles: ([\d,]+)", lambda: n0(len(c.data))),
        (r"US roles with (?:salary|pay): (\d+%)", lambda: pct(paid, len(c.us))),
        (r"Daily runs delivered: ([\d,]+) of ([\d,]+)",
         lambda: [n0(run["runs_published"]), n0(run["days_running"])]),
        (r"missed runs: ([\d,]+)", lambda: n0(run["missed_runs"])),
        (r"([\d,]+) days? without", lambda: n0(run["missed_runs"])),
    ]  # fmt: skip


def CAPTIONS(c: Counted) -> list[tuple[str, Callable[..., Any]]]:  # noqa: N802
    closed, ages = c.days_open(), c.ages()
    dated = sum(r["published_at"] is not None for r in c.open)
    return [
        (r"Days open for closed roles \(median ([\d.]+) days, n=([\d,]+)\)",
         lambda: [n0(median([float(x) for x in closed])), n0(len(closed))]),
        (r"Age of open roles by provider publish date \(median ([\d.]+) days, n=([\d,]+)",
         lambda: [n0(median([float(x) for x in ages])), n0(len(ages))]),
        (r"roles were open \(median ([\d.]+) days, ([\d,]+) roles\)",
         lambda: [n0(median([float(x) for x in closed])), n0(len(closed))]),
        (r"\(median ([\d.]+), ([\d,]+) roles with a date\)",
         lambda: [n0(median([float(x) for x in c.ages(True)])), n0(len(c.ages(True)))]),
        (r"n=([\d,]+) with a publish date", lambda: n0(dated)),
        (r"\b(25)th-(75)th percentile", lambda: ["25", "75"]),
        (r"Top (25) companies", lambda: "25"),
        *SENTENCES(c),
    ]  # fmt: skip


def long_day(d: date) -> str:
    return f"{d.day} {d:%B %Y}"


DAY = r"(\d{1,2} [A-Z][a-z]+(?: \d{4})?)"


def the_day(d: date) -> Callable[[str], str]:
    """The day in the form in which the page writes it, with or without the year."""
    return lambda shown: long_day(d) if re.search(r"\d{4}", shown) else long_day(d)[:-5]


def lost_days(c: Counted, only_last: bool) -> Callable[[str], str]:
    """ "1, 10 and 14 December 2026": the days between the first run and the last without one."""

    def count(_: str) -> str:
        days = c.without_a_run()
        if only_last:
            days = [d for d in days if d > c.h.days[-2]]
        texts, year = [], days[-1].year if days else 0
        for n, d in enumerate(days):
            last = n + 1 == len(days) or days[n + 1].month != d.month
            texts.append(f"{d.day} {d:%B}" if last else str(d.day))
            if n + 1 == len(days) or days[n + 1].year != d.year:
                texts[-1] += f" {d.year}"
        return " and ".join([x for x in (", ".join(texts[:-1]), *texts[-1:]) if x]) if year else ""

    return count


def SENTENCES(c: Counted) -> list[tuple[str, Callable[..., Any]]]:  # noqa: N802
    run, late = c.ledger(), c.delays()
    away = sum(r["remote_type"] == "remote" for r in c.open)
    ing = c.manifest
    spot = ing.get("spot_check") or {}
    http = ing.get("http") or {}
    asked = sum(h.get("requests", 0) for h in http.values()) if http else None
    top_new, top_closed = company_tops(c.new, c), company_tops(c.closed, c)
    pay_edits, title_edits = edits(c)
    held = held_back(c)
    before = c.h.days[-2].isoformat() if len(c.h.days) > 1 else ""
    alive = c.boards - c.boards_gone
    day = c.day.isoformat()
    first = c.h.days[0]
    days_there = f"{first.isoformat()}"
    checks = next((r.get("dbt") or {} for r in reversed(c.runs) if r["status"] == "published"), {})
    sizes = {f"{date.fromisoformat(m + '-01'):%B %Y}": n for m, n in c.files.items()}

    def tops(have: list[tuple[str, int]]) -> Callable[..., Any]:
        def count(shown: str) -> str:
            want = {name: n for name, n in have}
            n = len(re.findall(r" \(\d[\d,]*\)", shown))
            top = sorted(want.items(), key=lambda x: (-x[1], x[0]))[:n]
            return ", ".join(f"{a} ({b})" for a, b in top)

        return count

    return [
        (r"([\d,]+) open = ([\d,]+) listed today \+ ([\d,]+) missing once "
         r"\(closed after a (2)nd miss\) \+ ([\d,]+) on ([\d,]+) boards? not read(?: today)?",
         lambda: [n0(len(c.open)), n0(c.listed), n0(c.missing_once), "2", n0(c.on_unread),
                  n0(c.unread)]),
        (r"([\d,]+) open = ([\d,]+) listed \+ ([\d,]+) missing once "
         r"\(closed after a (2)nd miss\) \+ ([\d,]+) on ([\d,]+) boards? not read",
         lambda: [n0(len(c.open)), n0(c.listed), n0(c.missing_once), "2", n0(c.on_unread),
                  n0(c.unread_there)]),
        # -- the page of D-032 and D-033
        (rf"next run is due on {DAY}", the_day(c.day + timedelta(days=1))),
        (rf"the ones closed since {DAY}", the_day(first)),
        (rf"after the first run \({DAY}\)", the_day(first)),
        (r"history is ([\d,]+) days long", lambda: n0((c.day - first).days)),
        (r"The ([\d,]+) open roles:", lambda: n0(len(c.open))),
        (rf"Since the run before: ([\d,]+) open on {DAY}(.*?) = ([\d,]+) open on {DAY}",
         lambda *_: [n0(c.open_before), long_day(c.h.days[-2])[:-5], balance(c), n0(len(c.open)),
                     long_day(c.day)[:-5]]),
        (r"(\d+%) of the open roles are remote", lambda: pct(away, len(c.open))),
        (r"([\d,]+) open ads repeat", lambda: n0(c.repeated())),
        (r"([\d,]+) of the ([\d,]+) job boards on the list no longer exist",
         lambda: [n0(c.boards_gone), n0(c.boards)]),
        (rf"([\d,]+) job boards? could not be read on {DAY}",
         lambda *_: [n0(c.unread_there), long_day(c.day)[:-5]]),
        (r"([\d,]+) roles? left the count", lambda: n0(c.on_gone)),
        (r"no run of (.+?): the new", lost_days(c, only_last=False)),
        (r"no numbers of (.+?): the new", lost_days(c, only_last=False)),
        (rf"seen since {DAY}", the_day(first)),
        (r"the list has ([\d,]+) job boards", lambda: n0(c.boards)),
        (r"(\d+) public (?:job-board )?APIs", lambda: str(len(c.tracked))),
        (r"100K<n<(1)M", lambda: "1" if 100_000 < c.rows_in_files < 1_000_000 else "0"),
        (r"[Oo]ver the last (\d+) days it started ([\d,]+) runs? ([\d.]+) to ([\d.]+) hours late "
         r"\(median ([\d.]+) hours\), and (\d+) were started by hand",
         lambda: [str(late["days"]), n0(late["runs"]), late["min"], late["max"], late["median"],
                  str(late["by_hand"])]),
        (r"[Oo]ver the last (\d+) days it started ([\d.]+) to ([\d.]+) hours late "
         r"\(median ([\d.]+) hours\)",
         lambda: [str(late["days"]), late["min"], late["max"], late["median"]]),
        (r"no run of (.+?), so the new", lost_days(c, only_last=True)),
        (r"those of ([\d,]+) days", lambda: n0((c.day - c.h.days[-2]).days)),
        (rf"There are ([\d,]+)% (more|fewer) open roles than on {DAY}",
         lambda *_: [f"{half_up(100 * abs(len(c.open) - c.open_before) / c.open_before)}",
                     "more" if len(c.open) > c.open_before else "fewer",
                     long_day(c.h.days[-2])[:-5]]),
        (rf"([\d,]+) job boards? answered again after a time without an answer \(the longest "
         rf"since {DAY}\)", lambda *_: back_again(c)),
        (r"rules of (\d{4}-\d\d-\d\d)", lambda: c.taxonomy),
        (r"The ([\d,]+) companies with the most open roles",
         lambda: n0(min(25, len({(r["company_name"], r["provider"]) for r in c.open})))),
        (r"Jobs seen in (\w+ \d{4}) \(Parquet, ([\d.]+) MB\)",
         lambda month, _: [month, str(half_up(sizes[month] / 1e6, 1)) if month in sizes else None]),
        # -- the README, the card and the pictures of D-032
        (r"([\d,]+) of ([\d,]+) company job boards (?:were )?read",
         lambda: [n0(c.boards_ok), n0(alive)]),
        (r"([\d,]+) of ([\d,]+) job boards read", lambda: [n0(c.boards_ok), n0(alive)]),
        (r"([\d,]+) more of the ([\d,]+) on the list no longer exist",
         lambda: [n0(c.boards_gone), n0(c.boards)]),
        (r"a list of ([\d,]+) company job boards, ([\d,]+) on Greenhouse, ([\d,]+) on Ashby and "
         r"([\d,]+) on Lever; ([\d,]+) of them no longer exist",
         lambda: [n0(c.boards), *(n0(c.tracked[p]) for p in ("greenhouse", "ashby", "lever")),
                  n0(c.boards_gone)]),
        (r"the ([\d,]+) were chosen by a documented rule", lambda: n0(c.boards)),
        (r"([\d,]+) (?:separate )?(?:company )?job boards(?:;|\.)", lambda: n0(alive)),
        (r"([\d,]+) (?:job )?boards(?: ·|,| in) about (\d+) min(?:utes, once)?",
         lambda: [n0(c.boards_ok), n0(minutes(c))]),
        (r"source \((3) job boards\)", lambda: str(len(c.tracked))),
        (r"^(3) job boards$", lambda: str(len(c.tracked))),
        (r"on ([\d,]+) sources in one run", lambda: n0(c.boards_ok)),
        (r"^([\d,]+) US tech companies$", lambda: n0(c.companies_open)),
        (r"the pay of ([\d,]+) listed jobs? was left empty", lambda: n0(held)),
        (r"passed all ([\d,]+) automatic data checks", lambda: n0(checks.get("pass"))),
        (r"([\d,]+) data tests run on every build", lambda: n0(checks.get("pass"))),
        (r"Data for ([\d,]+) of ([\d,]+) days",
         lambda: [n0(run["runs_published"]), n0(run["days_running"])]),
        (r"([\d,]+) of ([\d,]+) days have data",
         lambda: [n0(run["runs_published"]), n0(run["days_running"])]),
        (r"([\d,]+) runs so far, ([\d,]+) held or failed",
         lambda: [n0(run["attempts"]), n0(run["held_attempts"] + run["failed_attempts"])]),
        (r"the latest (\d+) of ([\d,]+); ([\d,]+) held or failed so far",
         lambda *_: [str(min(14, run["attempts"])), n0(run["attempts"]),
                     n0(run["held_attempts"] + run["failed_attempts"])]),
        (r"^([\d,]+) of ([\d,]+)$", lambda: [n0(c.boards_ok), n0(alive)]),
        (r"([\d,]+) requests on (\d{4}-\d\d-\d\d)",
         lambda: [n0(asked) if asked else None, day]),
        (r"seen since (\d{4}-\d\d-\d\d)", lambda: days_there),
        (r"Latest run,? (\d{4}-\d\d-\d\d)", lambda: run["last_run"]),
        (r"([\d,]+) company job boards \(([\d,]+)", lambda: [None, None]),
        (r"\*\*([\d,]+) open roles\*\*, ([\d,]+) of ([\d,]+) company job boards read",
         lambda: [n0(len(c.open)), n0(c.boards_ok), n0(c.boards)]),
        (r"([\d,]+) of ([\d,]+) (?:company )?job boards (?:were )?read",
         lambda: [n0(c.boards_ok), n0(c.boards)]),
        (r"[Dd]aily runs delivered(?: so far)?:? ([\d,]+) of ([\d,]+)",
         lambda: [n0(run["runs_published"]), n0(run["days_running"])]),
        (r"Remote share of open roles: (\d+%)", lambda: pct(away, len(c.open))),
        (r"([\d,]+) open roles at ([\d,]+) US tech companies",
         lambda: [n0(len(c.open)), n0(c.companies_open)]),
        (r"\bat ([\d,]+) US tech companies", lambda: n0(c.companies_open)),
        (r"across ([\d,]+) (?:companies|company job boards)", lambda: n0(alive)),
        (r"about (\d+) minutes", lambda: n0(minutes(c))),
        (r"counts ([\d,]+) open roles", lambda: n0(len(c.open))),
        (r"\*\*([\d,]+) open roles\*\*", lambda: n0(len(c.open))),
        (r"\*\*([\d,]+) new roles\*\*", lambda: n0(len(c.new))),
        (r"\*\*([\d,]+) roles closed\*\*", lambda: n0(len(c.closed))),
        (r"new roles\*\* opened, most at (.+?)\.$", tops(top_new)),
        (r"opened, most at (.+?)\.$", tops(top_new)),
        (r"most at (.+?)\.$", tops(top_closed)),
        (r"\*\*([\d,]+) salary ranges\*\* and \*\*([\d,]+) job titles\*\*",
         lambda: [n0(pay_edits), n0(title_edits)]),
        (r"re-reads (\d+) random jobs", lambda: str(spot.get("sample", "")) or None),
        (r"(\d+) of (\d+) matched",
         lambda: [str(spot[x]) if spot.get("checked") else None for x in ("matched", "checked")]),
        (r"([\d,]+) salary figures", lambda: n0(held)),
        (r"([\d,]+) malformed job ads",
         lambda: n0(ing["invalid_postings"]) if "invalid_postings" in ing else None),
        (r"\(([\d,]+) requests", lambda: n0(asked) if asked else None),
        (r"\(([\d,]+) on Greenhouse, ([\d,]+) on Ashby, ([\d,]+) on Lever\)",
         lambda: [n0(c.tracked[p]) for p in ("greenhouse", "ashby", "lever")]),
        (r"([\d,]+) companies on Greenhouse, ([\d,]+) on Ashby and ([\d,]+) on Lever",
         lambda: [n0(c.tracked[p]) for p in ("greenhouse", "ashby", "lever")]),
        (r"over the last (\d+) days, ([\d.]+) to ([\d.]+) hours late \(median ([\d.]+) hours\)",
         lambda: [str(late["days"]), late["min"], late["max"], late["median"]]),
        (r"(\d+) of those (\d+) days were delivered",
         lambda: [str(late["delivered"]), str(late["days"])]),
        (r"\btaxonomy (\d{4}-\d\d-\d\d)", lambda: c.taxonomy),
        (r"[Cc]ompared with the run of (\d{4}-\d\d-\d\d)", lambda: before),
        (r"with the run of (\d{4}-\d\d-\d\d)", lambda: before),
        (r"(?:\b(?:run of|run was on|run, on|run \(|roles on|value \(|Numbers of|numbers of|"
         r"those of|companies on|read on|On|on)|·) ?(\d{4}-\d\d-\d\d)", lambda: day),
        (r"^(\d{4}-\d\d-\d\d)$", lambda: day),
        # a day named in words anywhere else is the day of the numbers
        (rf"\b{DAY}\b", the_day(c.day)),
    ]  # fmt: skip


def back_again(c: Counted) -> list[str]:
    """Boards read on the newest day but not on the day before it, though read earlier: how many,
    and the oldest of their last reads."""
    h, k = c.h, c.k
    back = [
        b
        for b, s in h.status[k].items()
        if s == "ok" and h.status[k - 1].get(b, "ok") != "ok" and min(h.reads[b]) < k
    ]
    last = [max(d for d in h.reads[b] if d < k) for b in back]
    return [n0(len(last)), long_day(h.days[min(last)])[:-5] if last else ""]


def balance(c: Counted) -> str:
    """The middle of "61,613 open on 30 December + 300 new ... = 61,416 open"."""
    parts = [(len(c.new), "new", "+"), (len(c.closed), "closed", "−"),
             (c.reopened, "listed again after they had closed", "+"),
             (c.on_first_read, "on job boards read for the first time", "+"),
             (c.on_gone, "on job boards that no longer exist", "−"),
             (c.on_returned, "on job boards that are back", "+")]  # fmt: skip
    return "".join(
        f" {sign} {n0(n)} {what}" for n, what, sign in parts if n or what in ("new", "closed")
    )


def minutes(c: Counted) -> float:
    last = next(r for r in reversed(c.runs) if r["status"] == "published")
    return float(last["duration_s"]) / 60


def company_tops(keys: list[str], c: Counted) -> list[tuple[str, int]]:
    seen = Counter(c.table[k]["company_name"] for k in keys if k in c.table)
    return sorted(seen.items(), key=lambda x: (-x[1], x[0]))


def edits(c: Counted) -> tuple[int, int]:
    """Pay and titles that differ from the last listing before the newest day. A range that was
    read differently from a text that did not change is not an edit of the company."""
    h, k = c.h, c.k
    pay = titles = 0
    for uses in h.jobs.values():
        days = sorted((d, job) for job, ds in uses for d in ds[-2:])
        if len(days) < 2 or days[-1][0] != k:
            continue
        now, old = (h.fields(job, d) for d, job in (days[-1], days[-2]))
        titles += now[0] != old[0]
        if (now[5][:2] or None) != (old[5][:2] or None) and (now[6] or now[3] != old[3]):
            pay += 1
    return pay, titles


def held_back(c: Counted) -> int:
    """Roles listed in the run whose ad names a pay that the table leaves empty."""
    n = 0
    for key, uses in c.h.jobs.items():
        for job, days in uses:
            if days and days[-1] == c.k and c.h.fields(job, c.k)[5] and key in c.table:
                n += c.table[key]["salary_min"] is None
    return n


# ---- status.json, badges, summaries, README ------------------------------------------------


def check_status(st: dict[str, Any], c: Counted, out: Report) -> None:
    want = c.ledger() | {
        "jobs_tracked": len(c.open), "rows_today": c.listed, "companies_tracked": c.boards,
        "companies_hiring": c.companies_open, "boards_gone": c.boards_gone,
        "boards_read": c.boards_ok,
    }  # fmt: skip
    for name in sorted((want.keys() | {"schedule", "updated_at"}) - st.keys()):
        out.add("status.json", name, "no such key", "a key")
    for name, value in st.items():
        if name in want:
            out.add("status.json", name, str(value), str(want[name]))
        elif name == "schedule":
            on_time = any((r.get("slot") or {}).get("by") == "trigger" for r in c.runs)
            for k, v in value.items():
                if k in ("slots", "on_time", "late", "held", "missed", "pending") and not on_time:
                    out.add("status.json, schedule", k, str(v), "0")
                elif isinstance(v, int | str) and str(v):
                    verdict = "not checked" if on_time else "fixed"
                    out.add("status.json, schedule", k, str(v), "", verdict)
        else:
            newest = max(r.get("finished_at", "") for r in c.runs)
            ok = str(value)[:16] == newest[:16]
            out.add("status.json", name, str(value), newest, "same" if ok else "not checked")


def check_badges(root: Path, c: Counted, out: Report) -> None:
    run = c.ledger()
    want = {
        "days-running": str(run["days_running"]),
        "last-run": f"{run['last_run']} {run['last_status']}",
        "missed-runs": str(run["missed_runs"]),
        "jobs-tracked": n0(len(c.open)),
        "rows-today": n0(c.listed),
    }
    for path in sorted((root / "public/badges").glob("*.json")):
        badge = json.loads(path.read_text())
        counted = want.get(path.stem)
        out.add(f"badge {path.stem}", badge["label"], badge["message"], counted or "",
                "" if counted else "not checked")  # fmt: skip


def weekly(c: Counted, places: dict[tuple[str, str], str | None]) -> dict[str, Any]:
    """Open roles on the last run of each week, by role and by state; new and closed in it."""
    h = c.h
    monday = [d - timedelta(days=d.weekday()) for d in h.days]
    last = {m: k for k, m in enumerate(monday)}
    by_family: dict[tuple[str, str], list[int]] = defaultdict(lambda: [0, 0, 0])
    by_state: Counter[tuple[str, str]] = Counter()
    unplaced: Counter[str] = Counter()
    for m, k in last.items():
        for key in h.open_on(k):
            said = h.said(key, k)
            by_family[(m.isoformat(), h.family(said[0]))][0] += 1
            place = (said[1], said[2] or "")
            if place not in places:
                unplaced[m.isoformat()] += 1
            elif places[place]:
                by_state[(m.isoformat(), places[place] or "")] += 1
    for r in c.table.values():
        for field, at in (("first_seen", 1), ("closed_on", 2)):
            d = r[field]
            if d is None or (field == "first_seen" and r["left_censored"]):
                continue
            by_family[((d - timedelta(days=d.weekday())).isoformat(), r["role_family"])][at] += 1
    return {"family": by_family, "state": by_state, "unplaced": unplaced}


FLOWS = ("open_roles", "new_roles", "closed_roles")


def check_summaries(root: Path, c: Counted, out: Report) -> None:
    def read(name: str) -> list[dict[str, str]]:
        path = root / "public/summary" / name
        return list(csv.DictReader(io.StringIO(path.read_text()))) if path.exists() else []

    def whole(name: str, fields: tuple[str, ...], want: Iterable[Any]) -> None:
        """No row is left out and none stands there twice."""
        have = Counter(tuple(r[f] for f in fields) for r in read(name))
        keys = {k if isinstance(k, tuple) else (k,) for k in want}
        for key in sorted(keys - have.keys()):
            out.add(f"summary/{name}", " ".join(key), "no row", "a row")
        twice = sum(n > 1 for n in have.values())
        out.add(f"summary/{name}", "rows that stand there twice", str(twice), "0")

    def keys_of(name: str, have: Iterable[str], want: Iterable[str]) -> None:
        for key in sorted(set(want) - set(have)):
            out.add(f"summary/{name}", key, "no such key", "a key")

    def compare(name: str, label: str, shown: dict[str, str], want: dict[str, Any]) -> None:
        for field, y in want.items():
            x = shown.get(field, "")
            y = "" if y is None else y
            same = x == str(y) or (x and str(y) and abs(float(x) - float(y)) < 1e-6)
            out.add(
                f"summary/{name}", f"{label}, {field}", x, str(y), "same" if same else "DIFFERS"
            )

    places: dict[tuple[str, str], str | None] = {}
    for key, uses in c.h.jobs.items():
        if key in c.table:
            said = c.h.fields(max(uses, key=lambda u: u[1][-1])[0], c.k)
            r = c.table[key]
            places[(said[1], said[2] or "")] = (
                r["state_code"] if r["country_code"] == "US" else None
            )
    weeks = weekly(c, places)
    some = {k for k, v in weeks["family"].items() if any(v)}
    whole("weekly_open_roles_by_family.csv", ("week_start", "role_family"), some)
    whole("data_roles_weekly.csv", ("week_start", "role_family"),
          (k for k in some if k[1] in DATA_ROLES))  # fmt: skip
    whole("weekly_open_roles_by_state.csv", ("week_start", "state_code"), weeks["state"])
    for r in read("weekly_open_roles_by_family.csv"):
        want = weeks["family"].get((r["week_start"], r["role_family"]), [0, 0, 0])
        compare("weekly_open_roles_by_family.csv", f"{r['week_start']} {r['role_family']}", r,
                dict(zip(FLOWS, want, strict=True)))  # fmt: skip
    for r in read("data_roles_weekly.csv"):
        want = weeks["family"].get((r["week_start"], r["role_family"]), [0, 0, 0])
        compare("data_roles_weekly.csv", f"{r['week_start']} {r['role_family']}", r,
                dict(zip(FLOWS, want, strict=True)))  # fmt: skip
    for r in read("weekly_open_roles_by_state.csv"):
        # Places that no newer ad of the table has cannot be read here: that many may be missing.
        week = r["week_start"]
        want_n, spare = weeks["state"].get((week, r["state_code"]), 0), weeks["unplaced"][week]
        name = "weekly_open_roles_by_state.csv"
        label = f"{week} {r['state_code']}"
        if want_n < int(r["open_roles"]) <= want_n + spare:
            out.add(f"summary/{name}", label, r["open_roles"], str(want_n), "not checked")
        else:
            out.add(f"summary/{name}", label, r["open_roles"], str(want_n))

    groups: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for r in c.table.values():
        if r["country_code"] == "US":
            for f in (r["role_family"], "all"):
                for s in (r["seniority"], "all"):
                    groups[(f, s)].append(r)
    whole("salary_bands.csv", ("role_family", "seniority"), groups)
    for r in read("salary_bands.csv"):
        have = groups.get((r["role_family"], r["seniority"]), [])
        pay = c.pay(have)
        q = [quantile(pay, x) for x in (0.25, 0.5, 0.75)]
        compare("salary_bands.csv", f"{r['role_family']} {r['seniority']}", r, {
            "postings_with_salary": len(pay),
            **{k: None if v is None else half_up(v) for k, v in
               zip(("p25_usd", "median_usd", "p75_usd"), q, strict=True)},
            "share_with_salary": half_up(len(pay) / len(have), 4) if have else 0,
        })  # fmt: skip
    spans: dict[str, list[float]] = defaultdict(list)
    for r in c.table.values():
        if r["closed_on"] is not None and not r["left_censored"]:
            spans["all"].append(r["days_open"])
            spans[r["role_family"]].append(r["days_open"])
    whole("days_open_bands.csv", ("role_family", "band"), ((f, b) for f in spans for _, b in BANDS))
    for r in read("days_open_bands.csv"):
        have_d = spans.get(r["role_family"], [])
        n = sum(band(int(d)) == r["band"] for d in have_d)
        compare("days_open_bands.csv", f"{r['role_family']} {r['band']}", r, {
            "closed_postings": n, "share": half_up(n / len(have_d), 4) if have_d else 0,
            "median_days_open": median(have_d),
        })  # fmt: skip
    parts = ("role_family", "seniority", "remote_type")
    whole("data_roles_current.csv", parts, {tuple(r[f] for f in parts) for r in c.data})
    for r in read("data_roles_current.csv"):
        have = [x for x in c.data
                if (x["role_family"], x["seniority"], x["remote_type"])
                == (r["role_family"], r["seniority"], r["remote_type"])]  # fmt: skip
        pay = {"": [m for x in have if (m := c.mid(x)) is not None], "_us": c.pay(have)}
        compare("data_roles_current.csv",
                f"{r['role_family']} {r['seniority']} {r['remote_type']}", r, {
            "open_roles": len(have),
            **{f"with_salary{us}": len(v) for us, v in pay.items() if f"with_salary{us}" in r},
            **{f"median_salary{us}_usd": None if not v else half_up(median(v) or 0)
               for us, v in pay.items() if f"median_salary{us}_usd" in r},
        })  # fmt: skip
    live = Counter((r["company_name"], r["provider"]) for r in c.open)
    us = Counter((r["company_name"], r["provider"]) for r in c.us)
    first = sorted(live, key=lambda x: (-live[x], *x))[:100]
    whole("top_companies_open_roles.csv", ("company_name", "provider"), first)
    for r in read("top_companies_open_roles.csv"):
        at = (r["company_name"], r["provider"])
        compare("top_companies_open_roles.csv", r["company_name"], r,
                {"open_postings": live[at], "open_us_postings": us[at]})  # fmt: skip
    by_p, us_p = Counter(r["provider"] for r in c.open), Counter(r["provider"] for r in c.us)
    whole("providers.csv", ("provider",), c.tracked)
    for r in read("providers.csv"):
        p = r["provider"]
        compare("providers.csv", p, r, {
            "companies": c.tracked[p], "open_postings": by_p[p], "open_us_postings": us_p[p],
            **({"companies_hiring": c.hiring_on(p)} if "companies_hiring" in r else {}),
        })  # fmt: skip
    mix = c.count(c.open, "remote_type")
    whole("remote_mix.csv", ("remote_type",), mix)
    for r in read("remote_mix.csv"):
        compare("remote_mix.csv", r["remote_type"], r, {"open_roles": mix[r["remote_type"]]})
    tops = {
        "most_new": dict(company_tops(c.new, c)),
        "most_closed": dict(company_tops(c.closed, c)),
    }
    pay_edits, title_edits = edits(c)
    totals = {"new_total": len(c.new), "closed_total": len(c.closed),
              "salary_changed": pay_edits, "title_changed": title_edits}  # fmt: skip
    best = {("most_new", x) for x, _ in company_tops(c.new, c)[:3]}
    best |= {("most_closed", x) for x, _ in company_tops(c.closed, c)[:2]}
    whole("changes_today.csv", ("kind", "company"), best | {(x, "") for x in totals})
    for r in read("changes_today.csv"):
        if r["kind"] in totals:
            compare("changes_today.csv", r["kind"], r, {"count": totals[r["kind"]]})
        elif r["kind"] in tops:
            compare("changes_today.csv", f"{r['kind']} {r['company']}", r,
                    {"count": tops[r["kind"]].get(r["company"], 0)})  # fmt: skip
    path = root / "public/summary/open_roles.json"
    if path.exists():
        want = {"run_date": c.day.isoformat(), "open_roles": len(c.open), "listed_today": c.listed,
                "missing_once": c.missing_once, "on_unread_boards": c.on_unread,
                "boards": c.boards, "boards_read": c.boards_ok, "boards_unread": c.unread,
                "boards_gone": c.boards_gone, "companies_hiring": c.companies_open}  # fmt: skip
        shown_o = json.loads(path.read_text())
        keys_of("open_roles.json", shown_o, want)
        for name, value in shown_o.items():
            out.add("summary/open_roles.json", name, str(value), str(want.get(name, "")),
                    "" if name in want else "not checked")  # fmt: skip
    path = root / "public/summary/day.json"
    if path.exists():
        check_day(json.loads(path.read_text()), c, out)
    path = root / "public/summary/data_roles.json"
    if path.exists():
        lines = json.loads(path.read_text())
        keys_of("data_roles.json", (r["role_family"] for r in lines),
                {r["role_family"] for r in c.data})  # fmt: skip
        for r in lines:
            rows_ = [x for x in c.data if x["role_family"] == r["role_family"]]
            mid = median(c.pay(rows_))
            shown = {k: "" if v is None else str(v) for k, v in r.items()}
            compare("data_roles.json", r["role_family"], shown, {
                "open_roles": len(rows_),
                "median_salary_usd": None if mid is None else half_up(mid)})  # fmt: skip
    path = root / "public/summary/quality.json"
    if path.exists():
        on_day = [c.table[x] for x in c.history_open
                  if x in c.table and any(d and d[-1] == c.k for _, d in c.h.jobs[x])]  # fmt: skip
        paid = sum(bool(c.h.said(x, c.k)[5]) for x in c.history_open
                   if any(d and d[-1] == c.k for _, d in c.h.jobs[x]))  # fmt: skip
        want_q = {"postings_today": c.listed, "salaries_held_back": held_back(c),
                  "salaries_found": paid,
                  "country_unknown": sum(r["country_code"] is None for r in on_day),
                  "role_other": sum(r["role_family"] == "other" for r in on_day),
                  "companies_with_postings": len({r["company_id"] for r in on_day})}  # fmt: skip
        shown_q = json.loads(path.read_text())
        keys_of("quality.json", shown_q, want_q)
        for name, value in shown_q.items():
            out.add("summary/quality.json", name, str(value), str(want_q.get(name, "")),
                    "" if name in want_q else "not checked")  # fmt: skip


def check_day(shown: dict[str, Any], c: Counted, out: Report) -> None:
    """summary/day.json: what the sentences about a bad day are written from."""
    h, k = c.h, c.k
    want: dict[str, Any] = {
        "run_date": c.day.isoformat(), "run_before": h.days[-2].isoformat() if k else None,
        "runs": len(h.days), "days_without_a_run": [d.isoformat() for d in c.without_a_run()],
        "open": len(c.open), "open_before": c.open_before if k else None,
        "new": len(c.new) if k else None, "closed": len(c.closed) if k > 1 else None,
        "reopened": c.reopened, "on_first_read_boards": c.on_first_read,
        "on_gone_boards": c.on_gone, "on_returned_boards": c.on_returned,
    }  # fmt: skip
    for name, value in want.items():
        out.add("summary/day.json", name, str(shown.get(name)), str(value))
    provider = {at: p for (p, _), at in h.boards.items()}
    for p, x in shown["providers"].items():
        there = {b: s for b, s in h.status[k].items()
                 if provider[b] == p and not h.is_gone(b, k)}  # fmt: skip
        gone = c.tracked[p] - len(there)
        for name, n in (("boards", len(there)), ("gone", gone),
                        ("read", sum(s == "ok" for s in there.values()))):  # fmt: skip
            out.add("summary/day.json", f"{p}, {name}", str(x[name]), str(n))
        for name in ("doubted", "read_again", "unread_since"):
            quiet = x[name] in (0, None)
            out.add("summary/day.json", f"{p}, {name}", str(x[name]), "0 or none",
                    "same" if quiet and h.quiet(p) else "not checked")  # fmt: skip


WORK_NAMES = {"remote": "Remote", "hybrid": "Hybrid", "onsite": "On-site", "unknown": "Not stated"}


def place_of(r: dict[str, Any]) -> str:
    """ "Austin, TX", or the state alone, or what the ad says."""
    if r["city"] and r["state_code"]:
        return f"{r['city']}, {r['state_code']}"
    return str(r["state_code"] or r["location_raw"] or "")


def short(shown: str, whole: str) -> str:
    """The counted text, cut where the shown one is cut with "…"."""
    whole = whole.replace("|", "/")
    cut = shown.rstrip("…").rstrip()
    return shown if shown.endswith("…") and len(cut) >= 12 and whole.startswith(cut) else whole


def real_value(name: str, shown: str, value: Any) -> str:
    """The value of the table as the README's dictionary writes it."""
    if value is None:
        return "empty while the job is open" if name.startswith("clos") else "empty"
    if name == "job_url":
        return f"[link]({value})"
    if name in ("posting_key", "company_id"):
        return f"`{value[:12]}…`"
    if isinstance(value, bool):
        return str(value).lower()
    if isinstance(value, float):
        return f"{value:.0f}" if value == int(value) else str(value)
    if isinstance(value, datetime):
        value = str(value.astimezone(UTC))
    return short(shown, str(value))


def check_rows(root: Path, c: Counted, text: str, out: Report) -> str:
    """The real rows of the README's table and the real job of its dictionary, field by field;
    returns the text without them."""
    by_url: dict[str, dict[str, Any]] = {r["job_url"]: r for r in c.open}
    best = sample_rows(c)[:5]
    path = root / "public/summary/sample_postings.csv"
    if path.exists():
        where = "summary/sample_postings.csv"
        rows = list(csv.DictReader(io.StringIO(path.read_text(encoding="utf-8"))))
        out.add(where, "rows", str(len(rows)), str(len(best)))
        for shown, r in zip(rows, best, strict=False):
            want = r | {"location": place_of(r)}
            for name, value in shown.items():
                out.add(where, f"{r['company_name']}, {name}", value, str(want[name]))
    left, shown_rows, fields = [], 0, 0
    path = root / "public/summary/example_posting.json"
    job = json.loads(path.read_text()) if path.exists() else {}
    real = c.table.get(job.get("posting_key", ""), {})
    for name, value in job.items():
        have = real.get(name)
        if isinstance(have, datetime):
            have, value = have.astimezone(UTC), datetime.fromisoformat(value).astimezone(UTC)
        out.add("summary/example_posting.json", name, str(value), str(have))
    for line in text.splitlines():
        url = re.search(r"\]\((https?://[^)\s]+)\)", line)
        cells = [x.strip() for x in re.split(r"(?<!\\)\|", line)[1:-1]]
        if line.startswith("| `") and len(cells) >= 3:
            name = cells[0].strip("`")
            if name in real:
                fields += 1
                want_v = real_value(name, cells[-1], real[name])
                out.add("README, dictionary", name, cells[-1], want_v)
            continue
        if line.startswith("|") and url and len(cells) == 6 and url.group(1) in by_url:
            r = by_url[url.group(1)]
            shown_rows += 1
            title = cells[1][1:].partition("](")[0]
            lo, hi = r["salary_min_usd_annual"], r["salary_max_usd_annual"]
            pay = f"${n0(lo)}" if lo == hi else f"${n0(lo)} to ${n0(hi)}"
            for name, x, y in (
                ("company", cells[0], r["company_name"]),
                ("title", title, short(title, r["title"])),
                ("place", cells[2], short(cells[2], place_of(r))),
                ("work type", cells[3], WORK_NAMES[r["remote_type"]]), ("pay", cells[4], pay),
                ("first seen", cells[5], r["first_seen"].isoformat()),
            ):  # fmt: skip
                out.add("README, real rows", f"{r['company_name']}, {name}", x, y)
            continue
        left.append(line)
    if real:
        out.add("README, dictionary", "fields of the table", str(fields), str(len(real)))
    for r in best[:shown_rows]:
        there = r["job_url"] in text
        out.add("README, real rows", f"{r['company_name']}: the best paid data role of one of the "
                "companies with the most open roles", str(there), "True")  # fmt: skip
    text = "\n".join(left)
    m = re.search(r"Here are (\d+) real rows", text)
    if m:
        out.add("README, real rows", m.group(0), m.group(1), str(shown_rows))
        text = text.replace(m.group(0), "")
    return text


def sample_rows(c: Counted) -> list[dict[str, Any]]:
    """One role per company with the most open roles: its best paid US data role, mid or senior."""
    live = Counter(r["company_id"] for r in c.open)
    best: dict[str, dict[str, Any]] = {}
    for r in c.data:
        if (r["country_code"] == "US" and r["salary_min_usd_annual"] is not None
                and r["seniority"] in ("mid", "senior")):  # fmt: skip
            old = best.get(r["company_name"])
            if old is None or (-r["salary_max_usd_annual"], r["posting_key"]) < (
                -old["salary_max_usd_annual"], old["posting_key"]
            ):  # fmt: skip
                best[r["company_name"]] = r
    return sorted(best.values(), key=lambda r: (-live[r["company_id"]], r["company_name"]))


def check_text(name: str, text: str, c: Counted, out: Report) -> None:
    text = re.sub(r"\]\([^)]*\)", "]", text)  # link targets
    text = re.sub(r"```.*?```|`[^`\n]*`", " ", text, flags=re.S)
    roles = c.count(c.data, "role_family")
    known = [
        (r"data roles[^:]*: ml engineer ([\d,]+), data engineer ([\d,]+), data analyst ([\d,]+), "
         r"analytics engineer ([\d,]+)",
         lambda: [n0(roles[x]) for x in
                  ("ml_engineer", "data_engineer", "data_analyst", "analytics_engineer")]),
        *SENTENCES(c),
    ]  # fmt: skip
    for line in text.splitlines():
        if NUMBER.search(line):
            if re.match(r"- \*\*\d{4}-\d\d-\d\d: ", line):
                for m in NUMBER.finditer(line):
                    out.add(name, "text of docs/incidents.md: " + line[4:60], m.group(0), "",
                            "not checked")  # fmt: skip
            else:
                out.text(name, line, known)


PICTURES = ("hero.svg", "hero-square.svg", "pipeline.svg", "maintenance-loop.svg",
            "data-roles.svg", "dbt-lineage.svg", "dashboard.png")  # fmt: skip


def check_pictures(root: Path, c: Counted, out: Report) -> None:
    roles = c.count(c.data, "role_family")
    pay_of = {f: usd_k(median(c.pay(r for r in c.data if r["role_family"] == f)))
              for f in DATA_ROLES}  # fmt: skip
    if not (root / "assets").is_dir():
        return
    models = Counter(
        p.parent.name for p in (root / "dbt/models").rglob("*.*") if p.suffix in (".sql", ".py")
    )
    sources = (root / "dbt/models/staging/_sources.yml").read_text(encoding="utf-8")
    inputs = str(len(list((root / "dbt/seeds").glob("*.csv")))
                 + len(re.findall(r"^      - name:", sources, flags=re.M)))  # fmt: skip

    def said(name: str, *_: str) -> list[str]:
        f = next(x for x in DATA_ROLES if NAMES[x] == name)
        return [name, n0(roles[f]), pay_of[f]]

    known = [
        (r"(Data engineer|Analytics engineer|Data analyst|ML engineer) ([\d,]+) "
         r"\(median US salary (\$\d+k)\)", said),
        (r"dbt project in (\d+) layers", lambda: "4"),
        (r"tables, in (\d+) layers", lambda: "4"),
        (r"(\d+) inputs in raw inputs, then (\d+) models in cleaned, then (\d+) models in history, "
         r"then (\d+) models in published",
         lambda: [inputs, *(str(models[x]) for x in ("staging", "intermediate", "marts"))]),
        *SENTENCES(c),
    ]  # fmt: skip
    rows = sample_rows(c)
    past = root / "docs/incidents.md"
    incidents = " ".join(past.read_text(encoding="utf-8").split()) if past.exists() else ""
    for name in PICTURES:
        out.add("assets", name, "there" if (root / "assets" / name).exists() else "missing",
                "there")  # fmt: skip
    for path in sorted((root / "assets").glob("*.svg")):
        tree = Tree(re.sub(r"<style.*?</style>", "", path.read_text(encoding="utf-8"), flags=re.S))
        texts = [t.text for t in tree.root.all() if t.tag in ("text", "title", "desc") and t.text]
        if path.stem == "data-roles":
            want = [f"{NAMES[f]} {n0(roles[f])}" for f in DATA_ROLES]
            drawn = [t for t in texts if t]
            for f, line in zip(DATA_ROLES, want, strict=True):
                at = drawn.index(NAMES[f]) if NAMES[f] in drawn else -1
                if at >= 0:
                    out.add("data-roles.svg", f"{NAMES[f]}, open", drawn[at + 1], line.split()[-1])
                    out.add("data-roles.svg", f"{NAMES[f]}, pay", drawn[at + 2], pay_of[f])
                    drawn[at + 1] = drawn[at + 2] = ""
            texts = drawn
        for n, t in enumerate(texts):
            pay = re.fullmatch(r"\$(\d+)k–(\d+)k", t)
            who = next((r for r in rows if r["company_name"] in texts[max(0, n - 2) : n]), None)
            if pay and who:
                lo, hi = (usd_k(who[f"salary_{x}_usd_annual"]) for x in ("min", "max"))
                out.add(path.name, f"{who['company_name']}, pay", t, f"{lo}–{hi[1:]}")
            elif path.stem == "dbt-lineage" and re.fullmatch(r"\d+", t):
                want_n = {"Raw inputs": inputs, "Cleaned": models["staging"],
                          "History": models["intermediate"],
                          "Published": models["marts"]}  # fmt: skip
                layer = texts[n - 1]
                out.add(path.name, f"{layer}, {texts[n + 1]}", t, str(want_n.get(layer, "")),
                        "" if layer in want_n else "not checked")  # fmt: skip
            elif NUMBER.fullmatch(t) and texts[n + 1 : n + 2] and "open roles" in texts[n + 1]:
                out.add(path.name, f"{t} {texts[n + 1]}", t, n0(len(c.open)))
            elif NUMBER.search(t):
                for said_ in re.split(r"(?<=[.!?]) ", t):
                    story = re.sub(r"^Incident (\d{4}-\d\d-\d\d): ", "", said_)
                    if story in incidents:
                        what = "text of docs/incidents.md: " + story[:60]
                        out.add(path.name, what, story, "", "not checked")
                    else:
                        out.text(path.name, said_, known)
    for name, what in (
        ("dashboard.png", "a picture of the page, made on Mondays"),
        ("social-preview.png", "the picture of a link to the repository"),
    ):
        if (root / "assets" / name).exists():
            out.add(name, f"{what}: no program reads it here", "", "", "not checked")
    if (root / "media").is_dir():
        out.add("media", "the video shows the numbers of the day on which it was made", "", "",
                "not checked")  # fmt: skip


def check_feed(public: Public, index: dict[str, Any], bodies: dict[str, bytes], c: Counted,
               out: Report) -> None:  # fmt: skip
    run = c.ledger()
    want = {"first_run": run["first_run"], "last_published": run["last_published"],
            "jobs_tracked": len(c.open), "rows_today": c.listed, "companies_tracked": c.boards,
            "companies_hiring": c.companies_open, "boards_gone": c.boards_gone,
            "boards_read": c.boards_ok}  # fmt: skip
    for name in sorted((want.keys() | {"license", "files"}) - index.keys()):
        out.add("data/index.json", name, "no such key", "a key")
    for name, value in index.items():
        if name in want:
            out.add("data/index.json", name, str(value), str(want[name]))
        elif name == "files":
            for f in value:
                body = bodies[f["name"]]
                out.add("data/index.json", f"{f['name']}, size", str(f["size"]), str(len(body)))
                sha = hashlib.sha256(body).hexdigest()
                out.add("data/index.json", f"{f['name']}, sha256", f["sha256"][:12], sha[:12])
                rows = pq.read_table(io.BytesIO(body), columns=["first_seen", "last_seen"])
                m = re.search(r"(\d{4})-(\d\d)", f["name"])
                assert m is not None
                start = date(int(m.group(1)), int(m.group(2)), 1)
                end = (start + timedelta(days=32)).replace(day=1)
                spans = zip(
                    rows["first_seen"].to_pylist(), rows["last_seen"].to_pylist(), strict=True
                )
                there = sum(a < end and b >= start for a, b in spans)
                mine = sum(r["first_seen"] < end and r["last_seen"] >= start
                           for r in c.table.values())  # fmt: skip
                out.add("data/index.json", f"{f['name']}, rows of the month", str(rows.num_rows),
                        str(there if there != mine else mine))  # fmt: skip
        elif NUMBER.search(str(value)):
            out.add("data/index.json", name, str(value), "", "fixed")


def check_table(c: Counted, out: Report) -> None:
    """The table itself against the stored days: which roles are open, since when, until when."""
    h, k = c.h, c.k
    mine = {x for x in h.spans}
    theirs = set(c.table)
    # The files of the page go back four months: older closed jobs are not in them.
    out.add("table", "jobs in the files that no stored day has", str(len(theirs - mine)), "0")
    out.add("table", "open jobs that the files lack", str(len(c.history_open - theirs)), "0")
    is_open = {r["posting_key"] for r in c.open}
    out.add("table", "open in the files, not open by the stored days",
            str(len(is_open - c.history_open)), "0")  # fmt: skip
    out.add("table", "open by the stored days, not open in the files",
            str(len(c.history_open - is_open)), "0")  # fmt: skip
    wrong: Counter[str] = Counter()
    for x in mine & theirs:
        r, spans = c.table[x], h.spans[x]
        first, last, gone, sure = spans[0][0], spans[-1][1], spans[-1][2], spans[-1][3]
        day = lambda i: None if i is None else h.days[i]  # noqa: E731
        wrong["first_seen"] += r["first_seen"] != day(first)
        wrong["last_seen"] += r["last_seen"] != day(last)
        wrong["closed_on"] += r["closed_on"] != day(gone)
        wrong["close_confirmed_on"] += r["close_confirmed_on"] != day(sure)
        wrong["left_censored"] += r["left_censored"] != (x in h.censored)
        said = h.said(x, k)
        wrong["title"] += r["title"] != said[0]
        wrong["role_family"] += r["role_family"] != h.family(said[0])
        end = h.days[-1] if r["is_open"] else r["last_seen"]
        wrong["days_open"] += r["days_open"] != (end - r["first_seen"]).days + 1
        if r["salary_min"] is not None:
            f = YEARLY[r["salary_period"]]
            wrong["yearly pay"] += any(
                abs(r[f"salary_{x}"] * f - r[f"salary_{x}_annual"]) > 0.01 for x in ("min", "max")
            )
            if r["salary_currency"] == "USD":
                wrong["pay in dollars"] += (
                    abs(r["salary_min_annual"] - r["salary_min_usd_annual"]) > 0.51
                    or abs(r["salary_max_annual"] - r["salary_max_usd_annual"]) > 0.51
                )
    for name, n in wrong.items():
        out.add("table", f"jobs with another {name}", str(n), "0")


def check_pay(public: Public, c: Counted, out: Report) -> None:
    """Pay in other currencies: the ECB rate of the day the role was first seen, or of the last
    day before it that has one."""
    file = public.asset(f"fx_{c.day}.parquet")
    paid = [r for r in c.table.values() if r["salary_min_usd_annual"] is not None]
    wild = sum(not 10_000 <= r[f"salary_{x}_usd_annual"] <= 2_000_000
               for r in paid for x in ("min", "max"))  # fmt: skip
    out.add("table", "yearly pay below $10,000 or above $2,000,000", str(wild), "0")
    turned = sum(r["salary_min_usd_annual"] > r["salary_max_usd_annual"] for r in paid)
    out.add("table", "pay whose lower end is above its upper end", str(turned), "0")
    foreign = [r for r in paid if r["salary_currency"] != "USD"]
    if file is None:
        out.add("table", "pay in other currencies", str(len(foreign)), "", "not checked")
        return
    rates: dict[str, dict[date, float]] = defaultdict(dict)
    for r in pq.read_table(file).to_pylist():
        rates[r["currency"]][r["rate_date"]] = r["usd_per_unit"]
    wrong_day = wrong_sum = 0
    for r in foreign:
        have = rates[r["salary_currency"]]
        day = max((d for d in have if d <= r["first_seen"]), default=None)
        wrong_day += day != r["fx_rate_date"]
        rate = have.get(r["fx_rate_date"], 0.0)
        wrong_sum += any(abs(r[f"salary_{x}_annual"] * rate - r[f"salary_{x}_usd_annual"]) > 0.51
                         for x in ("min", "max"))  # fmt: skip
    label = f"pay in other currencies ({len(foreign):,} jobs)"
    out.add("table", f"{label}, rate of another day", str(wrong_day), "0")
    out.add("table", f"{label}, wrong amount in dollars", str(wrong_sum), "0")


STATE_NAMES = """
    alabama:AL alaska:AK arizona:AZ arkansas:AR california:CA colorado:CO connecticut:CT
    delaware:DE florida:FL georgia:GA hawaii:HI idaho:ID illinois:IL indiana:IN iowa:IA kansas:KS
    kentucky:KY louisiana:LA maine:ME maryland:MD massachusetts:MA michigan:MI minnesota:MN
    mississippi:MS missouri:MO montana:MT nebraska:NE nevada:NV new-hampshire:NH new-jersey:NJ
    new-mexico:NM new-york:NY north-carolina:NC north-dakota:ND ohio:OH oklahoma:OK oregon:OR
    pennsylvania:PA rhode-island:RI south-carolina:SC south-dakota:SD tennessee:TN texas:TX
    utah:UT vermont:VT virginia:VA washington:WA west-virginia:WV wisconsin:WI wyoming:WY
    district-of-columbia:DC"""
STATES = dict(re.findall(r"([a-z-]+):([A-Z]{2})", STATE_NAMES))
# "Amsterdam, NH" is Noord-Holland and "Munich, DE" is Germany: cities of the ads that stand
# with a code which is a US state as well.
ABROAD = {"amsterdam", "buenos aires", "montreal", "munich", "ottawa", "stuttgart", "tel-aviv",
          "toronto"}  # fmt: skip
HOW = re.compile(r"^(?:hybrid|on-?site|in[- ]office)\s*-\s*", re.I)
US = {"us", "usa", "u.s.", "united states", "united states of america"}
CITY_NAMES = {"new york city": "New York", "nyc": "New York", "washington dc": "Washington",
              "washington d.c.": "Washington"}  # fmt: skip
WORK = (
    ("hybrid", r"hybrid"),
    ("remote", r"remote"),
    ("onsite", r"on-?site|office|in[- ]person"),
)
PLACE_WORK = (("hybrid", r"hybrid"), ("remote", r"remote|anywhere|work from home|wfh"))
KINDS = (
    ("intern", r"intern"),
    ("part_time", r"part"),
    ("contract", r"contract|freelance|consult"),
    ("temporary", r"temp|seasonal|fixed"),
    ("full_time", r"full|perm|regular|salaried"),
)
TITLE_REMOTE = re.compile(
    r"\([^()]*\bremote\b[^()]*\)|(\s[-–—]|,) ?(us |uk )?remote\s*($|\()|\bremote$", re.I
)
NOT_REMOTE = re.compile(
    r"hybrid|on-?site|remote[- ]eligible|remote (pilot|sensing|vehicle|handling)|\bor \w+ remote",
    re.I,
)


def first_kind(text: str | None, kinds: Iterable[tuple[str, str]], none: str) -> str:
    return next((k for k, words in kinds if text and re.search(words, text.lower())), none)


def us_place(text: str, hint: str | None) -> tuple[str, str] | None:
    """ "Austin, TX" and "Austin, Texas, United States": the state and the city, where the place
    says it in this plain way. None for every other way to write a place."""
    parts = [x.strip() for x in HOW.sub("", text).split(",")]
    if parts[0].lower() in ABROAD or re.search(r" or |^hybrid$", parts[0], re.I):
        return None
    if len(parts) == 3 and parts[2].lower() in US:
        parts = parts[:2]
    if len(parts) != 2 or not re.fullmatch(r"[A-Za-z .'-]+", parts[0]):
        return None
    if hint and hint.lower() not in US:
        return None
    code = STATES.get(parts[1].lower().replace(" ", "-"))
    if parts[1] in STATES.values():
        code = parts[1]
    if code is None or parts[1].lower() in ("new york", "washington") or parts[1] == "LA":
        return None  # "San Francisco, New York": a state or a second city, nobody can say here
    return code, CITY_NAMES.get(parts[0].lower(), parts[0])


RAW = ("provider", "board", "posting_id", "title", "department", "location_raw", "country_hint",
       "workplace_type_raw", "employment_type", "job_url", "desc_remote_hint",
       "desc_seniority_hint", *PAY)  # fmt: skip


def check_fields(public: Public, c: Counted, levels: list[Any], company: dict[Any, str],
                 out: Report) -> None:  # fmt: skip
    """The fields of every job once more from the ad as it was stored on its last day."""
    wrong: Counter[str] = Counter()
    seen: Counter[str] = Counter()
    last: dict[date, dict[tuple[str, str, str], dict[str, Any]]] = defaultdict(dict)
    for r in c.table.values():
        last[r["last_seen"]][(r["provider"], r["board"], r["posting_id"])] = r

    def look(name: str, shown: Any, want: Any) -> None:
        seen[name] += 1
        wrong[name] += shown != want

    for d, jobs in sorted(last.items()):
        file = public.asset(f"postings_{d}.parquet")
        if file is None:
            continue
        ads = pq.read_table(file, columns=list(RAW))
        ads = ads.filter(pc.is_in(ads["posting_id"], value_set=pa.array([k[2] for k in jobs])))
        for ad in ads.to_pylist():
            r = jobs.get((ad["provider"], ad["board"], ad["posting_id"]))
            if r is None:
                continue
            title = " ".join(ad["title"].translate(UNSEEN).split())
            place = (ad["location_raw"] or "").strip()
            look("link", r["job_url"], ad["job_url"])
            look("department", r["department"], (ad["department"] or "").strip() or None)
            look("place text", r["location_raw"], place or None)
            look("employment type", r["employment_type"],
                 first_kind(ad["employment_type"], KINDS, "unknown"))  # fmt: skip
            if (r["provider"], r["board"]) in company:
                look("company name", r["company_name"], company[(r["provider"], r["board"])])
            level = next(
                (x for x, yes, no in levels if yes.search(title) and not (no and no.search(title))),
                None,
            )
            look("level", r["seniority"], level or ad["desc_seniority_hint"] or "mid")
            # who says so first: the board, the place, the title, the text, a named city
            says = first_kind(ad["workplace_type_raw"], WORK, "") or first_kind(
                place, PLACE_WORK, ""
            )
            if not says and TITLE_REMOTE.search(title) and not NOT_REMOTE.search(title):
                says = "remote"
            says = says or ad["desc_remote_hint"] or ("onsite" if r["city"] else "unknown")
            look("remote or not", r["remote_type"], says)
            where = us_place(place, ad["country_hint"])
            if where and "remote" not in place.lower():
                look("US state and city", ("US", r["state_code"], r["city"]), ("US", *where))
                look("country", r["country_code"], "US")
            kind = next((x for x in ("api", "desc") if ad[f"{x}_salary_min"] is not None
                         and ad[f"{x}_salary_period"] is not None), "")  # fmt: skip
            if r["salary_min"] is not None:
                lo, hi, money, per = (ad.get(f"{kind}_salary_{x}")
                                      for x in ("min", "max", "currency", "period"))  # fmt: skip
                look("pay as in the ad", tuple(r[f"salary_{x}"] for x in ("min", "max", "currency",
                     "period")), (lo, lo if hi is None else hi, money, per))  # fmt: skip
            elif kind:
                f = YEARLY[ad[f"{kind}_salary_period"]]
                ends = [ad[f"{kind}_salary_{x}"] for x in ("min", "max")]
                ends = [x * f for x in ends if x is not None]
                fine = ad[f"{kind}_salary_currency"] == "USD" and all(
                    10_000 <= x <= 2_000_000 for x in ends
                )
                look("pay left empty without a reason", fine, False)
    for name in sorted(seen):
        out.add("table, against the ads", f"{name} ({seen[name]:,} jobs), another one in the files",
                str(wrong[name]), "0")  # fmt: skip
    texts = [r["location_raw"] or "" for r in c.table.values()]
    rest = sum(us_place(x, None) is None or "remote" in x.lower() for x in texts)
    out.add("table, against the ads", "jobs whose place is written in another way than "
            "'Austin, TX': country, state and city", str(rest), "", "not checked")  # fmt: skip


# ---- what must be there --------------------------------------------------------------------

SUMMARIES = {
    "weekly_open_roles_by_family.csv", "weekly_open_roles_by_state.csv", "data_roles_weekly.csv",
    "data_roles_current.csv", "salary_bands.csv", "days_open_bands.csv", "providers.csv",
    "top_companies_open_roles.csv", "remote_mix.csv", "changes_today.csv", "sample_postings.csv",
    "open_roles.json", "day.json", "data_roles.json", "quality.json", "example_posting.json",
}  # fmt: skip
BADGES = {"days-running", "last-run", "missed-runs", "jobs-tracked", "rows-today"}


def check_presence(public: Public, root: Path, index: dict[str, Any], c: Counted,
                   out: Report) -> None:  # fmt: skip
    """A number that is gone is as wrong as a false one: files, badges and links that lack."""

    def there(where: str, want: Iterable[str], have: Iterable[str]) -> None:
        have = set(have)
        for name in sorted(want):
            out.add(where, name, "there" if name in have else "missing", "there")

    there("public/summary", SUMMARIES, (p.name for p in (root / "public/summary").glob("*")))
    there("public/badges", BADGES, (p.stem for p in (root / "public/badges").glob("*.json")))
    # a file for the month of the newest run and for the three before it, from the first run on
    first, month, want = c.h.days[0], c.day.replace(day=1), []
    while len(want) < 4 and month >= first.replace(day=1):
        want.append(f"job_postings_{month:%Y-%m}.parquet")
        month = (month - timedelta(days=1)).replace(day=1)
    there("data/index.json, files", want, (f["name"] for f in index["files"]))
    for name in ("README.md", "docs/dataset-card.md"):
        file = root / name
        if not file.exists():
            continue
        links = set(re.findall(r"\]\(([^)#:\s]+)(?:#[^)]*)?\)", file.read_text(encoding="utf-8")))
        there(f"{name}, links to files of the repository", links,
              (x for x in links if (file.parent / x).exists()))  # fmt: skip
    if not public.page.startswith("http"):
        html = public.of_page("index.html").decode()
        links = set(re.findall(r'(?:href|src)="([^"#:]+)"', html))
        there("page, links to its own files", links,
              (x for x in links if (Path(public.page) / x).exists()))  # fmt: skip
        anchors = set(re.findall(r'href="#([^"]+)"', html))
        there("page, jumps", anchors, re.findall(r'\bid="([^"]+)"', html))


# ---- all of it -----------------------------------------------------------------------------


def stored_days(first: date, last: date, assets: Path, runs: list[dict[str, Any]]) -> list[date]:
    ran = {date.fromisoformat(r["run_date"]) for r in runs}
    have = {date.fromisoformat(p.stem[-10:]) for p in assets.glob("board_runs_*.parquet")}
    return sorted(d for d in ran | have if first <= d <= last)


def recount(page: str, root: Path, assets: Path) -> tuple[Report, Counted]:
    public = Public(page, root, assets)
    out = Report()
    index = json.loads(public.of_page("data/index.json"))
    bodies = {f["name"]: public.of_page(f"data/{f['name']}") for f in index["files"]}
    table: dict[str, dict[str, Any]] = {}
    for name in sorted(bodies, reverse=True):  # the newest file first: all say the same
        for r in pq.read_table(io.BytesIO(bodies[name])).to_pylist():
            table.setdefault(r["posting_key"], r)
    runs = [json.loads(x) for x in (root / "public/runs.jsonl").read_text().splitlines() if x]
    st = json.loads((root / "public/status.json").read_text())
    last = date.fromisoformat(index["last_published"])

    def boards(name: str) -> list[dict[str, str]]:
        path = root / "seeds" / name
        if not path.exists():
            return []
        return list(csv.DictReader(path.read_text(encoding="utf-8").splitlines()))

    removed = {(r["provider"].strip().lower(), r["board"].strip().lower())
               for r in boards("removed.csv") if r.get("provider")}  # fmt: skip
    tracked = {(r["provider"], r["board"]) for r in boards("boards.csv")}
    days = stored_days(date.fromisoformat(index["first_run"]), last, assets, runs)
    families = title_rules(root, "role_taxonomy", "role_family")
    history = History(public, days, removed, tracked, families)
    manifest_file = public.asset(f"manifest_{last}.json")
    manifest = json.loads(manifest_file.read_text()) if manifest_file else {}
    with (root / "dbt/seeds/role_taxonomy.csv").open(encoding="utf-8") as fh:
        version = next(csv.DictReader(fh))["taxonomy_version"]
    asked = Counter(p for (p, _), at in history.boards.items() if at in history.status[-1])
    c = Counted(table, history, st, runs, manifest, asked, version)
    c.files = {name[-15:-8]: len(body) for name, body in bodies.items()}
    c.rows_in_files = sum(pq.read_metadata(io.BytesIO(b)).num_rows for b in bodies.values())
    check_table(c, out)
    check_pay(public, c, out)
    company = {(r["provider"], r["board"]): r["company"] for r in boards("boards.csv")
               if r.get("company")}  # fmt: skip
    check_fields(public, c, title_rules(root, "seniority_rules", "seniority"), company, out)
    check_presence(public, root, index, c, out)
    Page(public.of_page("index.html").decode(), c, out)
    check_status(st, c, out)
    check_feed(public, index, bodies, c, out)
    check_badges(root, c, out)
    check_summaries(root, c, out)
    for name in ("README.md", "docs/dataset-card.md"):
        if (root / name).exists():
            text = (root / name).read_text(encoding="utf-8")
            if name == "README.md":
                text = check_rows(root, c, text, out)
            check_text(name, text, c, out)
    check_pictures(root, c, out)
    return out, c


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawTextHelpFormatter)
    p.add_argument("--page", default=PAGE, help="address or folder of the page")
    p.add_argument("--root", type=Path, default=Path("."), help="checkout with README and public/")
    p.add_argument("--assets", type=Path, default=Path("data/recount"),
                   help="folder of the stored daily files; missing ones are loaded")  # fmt: skip
    p.add_argument("--csv", type=Path, help="write every number and its verdict here")
    p.add_argument("--all", action="store_true", help="print the numbers that agree as well")
    a = p.parse_args(argv)
    out, _ = recount(a.page, a.root, a.assets)
    if a.csv:
        a.csv.parent.mkdir(parents=True, exist_ok=True)
        with a.csv.open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(("where", "label", "shown", "counted", "verdict"))
            w.writerows(out.rows)
    for where, label, shown, counted, verdict in out.rows:
        if a.all or verdict in ("DIFFERS", "not checked"):
            print(f"{verdict:12s} {where} | {label} | shown {shown!r} | counted {counted!r}")
    totals = Counter(r[4] for r in out.rows)
    print(", ".join(f"{n} {v}" for v, n in totals.most_common()))
    return 1 if totals["DIFFERS"] else 0


if __name__ == "__main__":
    sys.exit(main())
