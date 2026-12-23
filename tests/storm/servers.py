"""Everything the pipeline talks to, answered from disk: the job boards, the ECB and GitHub's
Release storage. Used inside the pipeline's own process (``shim/entry.py``): httpx gets these
transports in place of the network, so nothing can leave the machine.
"""

from __future__ import annotations

import asyncio
import io
import json
import os
import re
import zipfile
from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx

from tests.storm.world import World

# ---- exchange rates ----------------------------------------------------------------------

BASE_RATES = {
    "USD": 1.08, "GBP": 0.85, "CAD": 1.47, "INR": 90.0, "JPY": 160.0, "CHF": 0.95, "AUD": 1.63,
}  # fmt: skip


def closed_day(d: date) -> bool:
    """Weekends and the ECB's fixed holidays of the storm's weeks."""
    return d.weekday() >= 5 or (d.month, d.day) in {(1, 1), (12, 25), (12, 26), (5, 1)}


def rates(d: date) -> dict[str, float]:
    """Units of each currency per euro on ``d``: a slow, known wave per currency."""
    n = d.toordinal()
    return {
        c: round(v * (1 + 0.02 * ((n * (i + 3)) % 41 - 20) / 20), 4)
        for i, (c, v) in enumerate(BASE_RATES.items())
    }


def last_rate_day(now: datetime) -> date:
    """The newest day in the ECB file: it is updated in the afternoon of a business day."""
    d = now.date() if now.hour >= 15 else now.date() - timedelta(days=1)
    while closed_day(d):
        d -= timedelta(days=1)
    return d


def ecb_zip(now: datetime) -> bytes:
    lines = ["Date," + ",".join(BASE_RATES) + ",XXX,"]
    d = last_rate_day(now)
    while d >= date(2026, 6, 1):
        if not closed_day(d):
            r = rates(d)
            lines.append(d.isoformat() + "," + ",".join(str(r[c]) for c in BASE_RATES) + ",N/A,")
        d -= timedelta(days=1)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("eurofxref-hist.csv", "\n".join(lines) + "\n")
    return buf.getvalue()


# ---- the job boards ------------------------------------------------------------------------

HTML = b"<!doctype html><html><head><title>Just a moment</title></head><body>Wait</body></html>"
HOSTS = {
    "boards-api.greenhouse.io": ("greenhouse", re.compile(r"/v1/boards/([^/]+)/jobs(?:/([^/]+))?")),
    "api.ashbyhq.com": ("ashby", re.compile(r"/posting-api/job-board/([^/]+)()")),
    "api.lever.co": ("lever", re.compile(r"/v0/postings/([^/]+)(?:/([^/]+))?")),
}  # fmt: skip


class Web(httpx.AsyncBaseTransport):
    """The three providers and the ECB. ``served`` notes the last answer each board gave."""

    def __init__(self, world: World, now: Callable[[], datetime], troubles: dict[str, str]) -> None:
        self.world, self.now, self.troubles = world, now, troubles
        self.served: dict[str, str] = {}
        self.fx: str | None = None
        self.tries: dict[str, int] = {}

    async def _wait(self, req: httpx.Request, seconds: float) -> None:
        limit = (req.extensions.get("timeout") or {}).get("read") or 1e9
        await asyncio.sleep(min(seconds, limit))
        if seconds >= limit:
            raise httpx.ReadTimeout("the server took too long", request=req)

    async def handle_async_request(self, req: httpx.Request) -> httpx.Response:
        host = req.url.host
        if host == "www.ecb.europa.eu":
            if "no_fx" in self.troubles:
                await asyncio.sleep(5)
                raise httpx.ConnectTimeout("no route to the ECB", request=req)
            await asyncio.sleep(0.4)
            now = self.now()
            self.fx = last_rate_day(now).isoformat()
            return httpx.Response(200, content=ecb_zip(now), request=req)
        if host not in HOSTS:
            raise httpx.ConnectError(f"no such server in the storm: {host}", request=req)
        provider, pattern = HOSTS[host]
        m = pattern.fullmatch(req.url.path)
        if m is None:
            return httpx.Response(404, json={"error": "not found"}, request=req)
        key, one = f"{provider}|{m.group(1)}", m.group(2)
        resp, what = await self._answer(req, provider, key, one)
        if not one:
            self.served[key] = what
        return resp

    async def _answer(
        self, req: httpx.Request, provider: str, key: str, one: str | None
    ) -> tuple[httpx.Response, str]:
        def reply(status: int, what: str, **kw: Any) -> tuple[httpx.Response, str]:
            return httpx.Response(status, request=req, **kw), what

        if self.troubles.get("provider_blocks") == provider:
            await asyncio.sleep(0.1)
            return reply(429, "blocked", headers={"Retry-After": "20"}, text="slow down")
        board = self.world.index.get(key)
        day = self.world.day(self.now().date())
        fault = "gone" if board is None else self.world.fault(board, day)
        await asyncio.sleep(0.25)
        if board is None or fault in ("gone", "http_404"):
            return reply(404, "404", json={"status": 404, "error": "Job board not found"})
        if one:
            job = next((j for j in self.world.listed(board, day) if j.pid(day) == one), None)
            if job is None:
                return reply(404, "404", json={"error": "Job not found"})
            return reply(200, "ok", json=self.world.render(board, job, day))
        if fault == "http_429":  # twice too fast, then served
            self.tries[key] = self.tries.get(key, 0) + 1
            if self.tries[key] <= 2:
                return reply(429, "429", headers={"Retry-After": "2"}, text="slow down")
        if fault == "http_500":
            return reply(500, "500", text="Internal Server Error")
        if fault == "html_for_json":
            return reply(200, "html", content=HTML, headers={"Content-Type": "text/html"})
        if fault == "other_json":
            return reply(
                200, "other", json={"status": "error", "message": "temporarily unavailable"}
            )
        body = json.dumps(self.world.payload(board, day), ensure_ascii=False).encode()
        if fault == "json_cut":
            return reply(200, "cut", content=body[: max(1, len(body) // 2)])
        if fault == "slow_60s":
            await self._wait(req, 61)
        what = "empty" if fault == "empties" else "ok"
        return reply(200, what, content=body, headers={"Content-Type": "application/json"})


# ---- GitHub Releases -------------------------------------------------------------------------


class Releases:
    """The part of the Releases API the pipeline uses, kept in a folder."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.index = folder / "releases.json"
        folder.mkdir(parents=True, exist_ok=True)
        if not self.index.exists():
            self.save({"next": 1, "releases": {}, "log": []})

    def load(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads(self.index.read_text())
        return data

    def save(self, data: dict[str, Any]) -> None:
        tmp = self.index.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        os.replace(tmp, self.index)

    def blob(self, asset_id: int) -> Path:
        return self.folder / f"{asset_id}.bin"

    def names(self) -> dict[str, tuple[str, int]]:
        """name -> (release tag, asset id) of every finished asset."""
        d = self.load()
        return {
            a["name"]: (tag, a["id"])
            for tag, r in d["releases"].items()
            for a in r["assets"]
            if a["state"] == "uploaded"
        }


class Storage(httpx.BaseTransport):
    """GitHub as the pipeline sees it. ``after_upload`` lets the storm stop the run between
    two uploads; ``limit`` is the size GitHub refuses; ``break_upload`` breaks one upload off."""

    def __init__(
        self,
        releases: Releases,
        now: Callable[[], datetime],
        *,
        limit: int = 2 * 1024**3,
        break_upload: str = "",
        after_upload: Callable[[str], None] | None = None,
    ) -> None:
        self.r, self.now, self.limit = releases, now, limit
        self.break_upload, self.after_upload = break_upload, after_upload

    @staticmethod
    def _asset(a: dict[str, Any]) -> dict[str, Any]:
        return {k: a[k] for k in ("id", "name", "size", "state")}

    def handle_request(self, req: httpx.Request) -> httpx.Response:
        if req.url.host not in ("api.github.com", "uploads.github.com"):
            raise httpx.ConnectError(f"no such server in the storm: {req.url.host}", request=req)
        body = req.read()
        status, payload = self._handle(req.method, req.url, body)
        if isinstance(payload, bytes):
            return httpx.Response(status, content=payload, request=req)
        return httpx.Response(status, json=payload, request=req)

    def _handle(self, method: str, url: httpx.URL, body: bytes) -> tuple[int, Any]:
        path = re.sub(r"^/repos/[^/]+/[^/]+", "", url.path)
        d = self.r.load()
        rels: dict[str, Any] = d["releases"]
        if (m := re.fullmatch(r"/releases/tags/(.+)", path)) and method == "GET":
            rel = rels.get(m.group(1))
            return (200, {"id": rel["id"], "tag_name": m.group(1)}) if rel else (404, {})
        if path == "/releases" and method == "POST":
            tag = json.loads(body)["tag_name"]
            rels[tag] = {"id": d["next"], "assets": [], "latest": False}
            d["next"] += 1
            self.r.save(d)
            return 201, {"id": rels[tag]["id"], "tag_name": tag}
        if m := re.fullmatch(r"/releases/(\d+)", path):
            if method == "PATCH":
                latest = json.loads(body).get("make_latest") == "true"
                for r in rels.values():
                    if r["id"] == int(m.group(1)):
                        r["latest"] = latest
                    elif latest:
                        r["latest"] = False
                self.r.save(d)
            return 200, {"id": int(m.group(1))}
        if m := re.fullmatch(r"/releases/(\d+)/assets", path):
            tag, rel = next((t, r) for t, r in rels.items() if r["id"] == int(m.group(1)))
            if method == "GET":
                size, page = int(url.params.get("per_page", 30)), int(url.params.get("page", 1))
                part = rel["assets"][(page - 1) * size : page * size]
                return 200, [self._asset(a) for a in part]
            return self._upload(d, tag, rel, url.params["name"], body)
        if m := re.fullmatch(r"/releases/assets/(\d+)", path):
            aid = int(m.group(1))
            found = [(t, r, a) for t, r in rels.items() for a in r["assets"] if a["id"] == aid]
            if not found:
                return 404, {}
            tag, rel, a = found[0]
            if method == "GET":
                return (
                    (200, self.r.blob(aid).read_bytes()) if a["state"] == "uploaded" else (404, {})
                )
            if method == "DELETE":
                rel["assets"].remove(a)
                self.r.blob(aid).unlink(missing_ok=True)
                self.r.save(d)
                return 204, b""
            if method == "PATCH":
                name = json.loads(body)["name"]
                if any(x["name"] == name and x["id"] != aid for x in rel["assets"]):
                    return 422, {"errors": [{"code": "already_exists"}]}
                a["name"] = name
                self._log(d, tag, name, a["size"])
                self.r.save(d)
                if self.after_upload:
                    self.after_upload(name)
                return 200, self._asset(a)
        return 500, {"message": f"not in the storm: {method} {path}"}

    def _log(self, d: dict[str, Any], tag: str, name: str, size: int) -> None:
        d["log"].append([self.now().isoformat(timespec="seconds"), tag, name, size])

    def _upload(
        self, d: dict[str, Any], tag: str, rel: dict[str, Any], name: str, body: bytes
    ) -> tuple[int, Any]:
        if any(a["name"] == name for a in rel["assets"]):
            return 422, {"message": "Validation Failed", "errors": [{"code": "already_exists"}]}
        if len(body) > self.limit and re.match(r"warehouse|history", name):
            return 422, {"message": "Validation Failed",
                         "errors": [{"field": "size", "message": "size must be less than the limit"}]}  # fmt: skip
        aid = d["next"]
        d["next"] += 1
        broken = bool(self.break_upload) and self.break_upload in name
        asset = {
            "id": aid,
            "name": name,
            "size": len(body),
            "state": "starter" if broken else "uploaded",
        }
        rel["assets"].append(asset)
        if broken:  # the connection breaks: the name is taken, the file is not there
            self.break_upload = ""
            self.r.save(d)
            return 502, {"message": "Server Error"}
        self.r.blob(aid).write_bytes(body)
        self.r.save(d)
        return 201, self._asset(asset)


def utc(value: str) -> datetime:
    return datetime.fromisoformat(value).astimezone(UTC)
