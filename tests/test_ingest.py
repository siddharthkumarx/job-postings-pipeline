from datetime import date
from pathlib import Path

import httpx
import pyarrow.parquet as pq
import pytest

from jobpipe import ingest
from jobpipe.geo import US_STATES
from jobpipe.http import HostPolicy, PoliteClient
from jobpipe.where import fingerprint

GH = {
    "jobs": [
        {
            "id": 1,
            "title": "Senior Data Engineer",
            "absolute_url": "https://boards.greenhouse.io/acme/jobs/1",
            "location": {"name": "New York, NY"},
            "updated_at": "2026-11-01T10:00:00-04:00",
            "first_published": "2026-10-01T10:00:00-04:00",
            "requisition_id": "R1",
            "company_name": "Acme",
            "metadata": [{"id": 9, "name": "Recruiter", "value": "Jane Doe"}],
            "departments": [{"id": 1, "name": "Data"}],
            "offices": [],
            "content": "&lt;p&gt;Hybrid. Pay $150,000 - $190,000. Contact jane@acme.com&lt;/p&gt;",
        },
        {"id": 2, "title": "", "absolute_url": "https://x.example/2"},  # invalid: empty title
    ]
}
LEVER = [
    {
        "id": "abc",
        "text": "Analytics Engineer",
        "hostedUrl": "https://jobs.lever.co/beta/abc",
        "categories": {"location": "Remote - US", "commitment": "Full-time", "team": "Data"},
        "country": "US",
        "workplaceType": "remote",
        "createdAt": 1761955200000,
        "salaryRange": {"currency": "USD", "interval": "per-year-salary", "min": 1, "max": 2},
        "descriptionPlain": "5+ years of experience",
    }
]


def handler(req: httpx.Request) -> httpx.Response:
    if req.url.host == "boards-api.greenhouse.io" and req.url.path.endswith("/jobs/1"):
        return httpx.Response(200, json=GH["jobs"][0])  # single-posting spot check
    if req.url.host == "api.lever.co" and req.url.path.endswith("/abc"):
        return httpx.Response(200, json={**LEVER[0], "text": "Renamed"})  # a mismatch
    if req.url.host == "boards-api.greenhouse.io":
        assert req.url.params["content"] == "true"
        return httpx.Response(200, json=GH)
    if req.url.host == "api.lever.co":
        return httpx.Response(200, json=LEVER)
    return httpx.Response(404)


def test_ingest_writes_bronze_without_free_text(tmp_path: Path) -> None:
    boards = tmp_path / "boards.csv"
    boards.write_text(
        "provider,board,company\ngreenhouse,acme,Acme\nlever,beta,Beta\nashby,gone,Gone\n"
    )

    async def nosleep(_: float) -> None:
        return None

    client = PoliteClient(
        transport=httpx.MockTransport(handler),
        default_policy=HostPolicy(concurrency=2, min_interval_s=0),
        sleep=nosleep,
    )
    d = date(2026, 11, 4)
    m = ingest.run(d, boards_csv=boards, data_dir=tmp_path, client=client)
    assert m["postings"] == 2
    assert m["invalid_postings"] == 1
    assert m["board_status"] == {"ashby:not_found": 1, "greenhouse:ok": 1, "lever:ok": 1}

    t = pq.read_table(ingest.partition_path(tmp_path, "postings", d)).to_pylist()
    gh = next(r for r in t if r["provider"] == "greenhouse")
    assert gh["desc_salary_min"] == 150000 and gh["desc_remote_hint"] == "hybrid"
    assert gh["department"] == "Data" and gh["location_raw"] == "New York, NY"
    lv = next(r for r in t if r["provider"] == "lever")
    assert lv["api_salary_period"] == "year" and lv["desc_seniority_hint"] == "senior"
    blob = repr(t)  # every decoded value (Parquet bytes are compressed)
    for forbidden in ("Jane", "jane@acme.com", "Contact", "5+ years", "Recruiter"):
        assert forbidden not in blob

    assert m["spot_check"]["checked"] == 2
    assert m["spot_check"]["matched"] == 1 and m["spot_check"]["mismatched"] == 1
    runs = pq.read_table(ingest.partition_path(tmp_path, "board_runs", d)).to_pylist()
    assert {r["status"] for r in runs} == {"ok", "not_found"}


def test_parse_failure_fails_the_board_not_the_run(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    boards = tmp_path / "boards.csv"
    boards.write_text("provider,board,company\ngreenhouse,acme,Acme\nlever,beta,Beta\n")
    real = ingest.to_postings

    def flaky(provider, payload, ctx):  # type: ignore[no-untyped-def]
        if provider.name == "greenhouse":
            raise ValueError("could not convert string to float: '140.000.00'")
        return real(provider, payload, ctx)

    monkeypatch.setattr(ingest, "to_postings", flaky)

    async def nosleep(_: float) -> None:
        return None

    client = PoliteClient(
        transport=httpx.MockTransport(handler),
        default_policy=HostPolicy(concurrency=2, min_interval_s=0),
        sleep=nosleep,
    )
    m = ingest.run(date(2026, 11, 4), boards_csv=boards, data_dir=tmp_path, client=client)
    assert m["board_status"] == {"greenhouse:error": 1, "lever:ok": 1}
    assert m["postings"] == 1


REMOTE = {
    "greenhouse": {
        "jobs": [
            {
                "id": 7,
                "title": "Support Engineer",
                "absolute_url": "https://boards.greenhouse.io/acme/jobs/7",
                "location": {"name": "Remote - US"},
                "offices": [{"id": 1, "name": "Austin", "location": "Austin, TX"}],
                "content": "&lt;p&gt;Hello.&lt;/p&gt;&lt;ul&gt;&lt;li&gt;Applicants must live in "
                "Texas.&lt;/li&gt;&lt;/ul&gt;&lt;p&gt;Ask jane@acme.com in Ohio&lt;/p&gt;",
            },
            {
                "id": 8,
                "title": "Office Manager",
                "absolute_url": "https://boards.greenhouse.io/acme/jobs/8",
                "location": {"name": "Austin, TX"},
                "content": "&lt;p&gt;Applicants must live in Texas.&lt;/p&gt;",
            },
            {
                "id": 9,
                "title": "Support Engineer, nights",
                "absolute_url": "https://boards.greenhouse.io/acme/jobs/9",
                "location": {"name": "Remote"},
                "content": "",
            },
        ]
    },
    "lever": [
        {
            "id": "abc",
            "text": "Analytics Engineer",
            "hostedUrl": "https://jobs.lever.co/beta/abc",
            "categories": {"location": "Remote - US", "allLocations": ["Remote - US", "Toronto"]},
            "workplaceType": "remote",
            "descriptionBody": "<div>What you do.</div>",
            "descriptionPlain": "What you do.",
            "lists": [{"text": "You", "content": "<li>Applicants must live in Ohio</li>"}],
            "additional": "<div>The job calls for U.S. citizenship.</div>",
        }
    ],
    "ashby": {
        "jobs": [
            {
                "id": "u",
                "title": "Designer",
                "location": "Berlin",
                "secondaryLocations": [{"location": "Remote - Spain"}],
                "isRemote": True,
                "workplaceType": "Remote",
                "jobUrl": "https://jobs.ashbyhq.com/gamma/u",
                "descriptionHtml": "<p>The role is only open to people living in Germany.</p>",
                "descriptionPlain": "One line that has lost its breaks",
            }
        ]
    },
}


def _remote_run(tmp_path: Path) -> dict[str, object]:
    boards = tmp_path / "boards.csv"
    boards.write_text(
        "provider,board,company\ngreenhouse,acme,Acme\nlever,beta,Beta\nashby,gamma,Gamma\n"
    )

    def answer(req: httpx.Request) -> httpx.Response:
        name = {"boards-api.greenhouse.io": "greenhouse", "api.lever.co": "lever"}
        return httpx.Response(200, json=REMOTE[name.get(req.url.host, "ashby")])

    async def nosleep(_: float) -> None:
        return None

    client = PoliteClient(
        transport=httpx.MockTransport(answer),
        default_policy=HostPolicy(concurrency=2, min_interval_s=0),
        sleep=nosleep,
    )
    return ingest.run(date(2026, 12, 31), boards_csv=boards, data_dir=tmp_path, client=client)


def test_remote_ads_leave_marks_and_places_and_no_sentence(tmp_path: Path) -> None:
    m = _remote_run(tmp_path)
    assert m["postings"] == 5
    assert m["remote_places"] == {"ads_heard": 3, "rows": 3}
    path = ingest.partition_path(tmp_path, "remote_places", date(2026, 12, 31))
    rows = {r["posting_id"]: r for r in pq.read_table(path).to_pylist()}
    # Job 8 is not remote; job 9 has no text, so nobody can say what its ad says.
    # The sentence with an address stays, and the address does not.
    ask = fingerprint("greenhouse/acme", "Ask in Ohio")
    assert {i: (r["places"], r["marks"]) for i, r in rows.items()} == {
        "7": (["Remote - US", "Austin, TX"], ["=US-TX", f"?{ask}=US-OH"]),
        "abc": (["Remote - US", "Toronto"], ["=US-OH", "~US"]),
        "u": (["Berlin", "Remote - Spain"], ["=DE"]),
    }
    blob = repr(rows) + repr(pq.read_table(ingest.partition_path(
        tmp_path, "postings", date(2026, 12, 31))).to_pylist())  # fmt: skip
    for forbidden in ("must", "only open", "citizenship", "What you do", "jane"):
        assert forbidden not in blob


def test_marks_that_fail_cost_the_marks_and_not_the_day(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_: object) -> list[str]:
        raise ValueError("a bug in the rules")

    monkeypatch.setattr(ingest, "marks", broken)
    m = _remote_run(tmp_path)
    assert m["postings"] == 5
    assert m["remote_places"] == {"error": "ValueError: a bug in the rules"}
    assert not ingest.partition_path(tmp_path, "remote_places", date(2026, 12, 31)).exists()


def test_an_ad_with_too_many_marks_counts_as_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(ingest, "MAX_MARKS", 1)
    assert _remote_run(tmp_path)["remote_places"] == {"ads_heard": 3, "rows": 1}


def test_one_ad_that_breaks_a_rule_costs_only_itself(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    real = ingest.marks

    def fails_for_one(board: str, found: list[str]) -> list[str]:
        if board == "lever/beta":
            raise KeyError("a letter that no rule knows")
        return real(board, found)

    monkeypatch.setattr(ingest, "marks", fails_for_one)
    assert _remote_run(tmp_path)["remote_places"] == {"ads_heard": 3, "rows": 2}


@pytest.mark.parametrize(
    "places",
    [
        [f"Remote - {state}" for state in US_STATES.values()],  # a posting keeps 25 of them
        ["Remote - US", "x" * 201],
        ["Remote - US", "c/o Jane Roe, 12 Elm Street"],
        ["Remote - US", "Austin, call 512 555 0100"],
        ["Remote - US", "jane@acme.example"],
    ],
)
def test_a_job_whose_places_cannot_all_be_told_counts_as_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, places: list[str]
) -> None:
    job = REMOTE["lever"][0]  # type: ignore[index]
    categories = {"location": places[0], "allLocations": places}
    monkeypatch.setitem(REMOTE, "lever", [job | {"categories": categories}])
    m = _remote_run(tmp_path)
    assert m["postings"] == 5
    assert m["remote_places"] == {"ads_heard": 2, "rows": 2}


def test_an_ad_that_is_broken_counts_as_not_read(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("jobpipe.where.MAX_AD", 75)  # two of the three remote ads are longer
    m = _remote_run(tmp_path)
    assert m["postings"] == 5
    assert m["remote_places"] == {"ads_heard": 1, "rows": 1}
