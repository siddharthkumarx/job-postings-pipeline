"""Lever Postings API (https://github.com/lever/postings-api)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from jobpipe.providers.base import ReconJob, api_salary, parse_ts
from jobpipe.providers.base import s as clean

LEVER_PERIODS = {
    "per-year-salary": "year",
    "per-month-salary": "month",
    "per-week-salary": "week",
    "per-day-wage": "day",
    "per-hour-wage": "hour",
}


class Lever:
    name = "lever"
    host = "api.lever.co"

    def board_url(self, token: str) -> str:
        return f"https://{self.host}/v0/postings/{quote(token, safe='')}"

    def params(self) -> dict[str, str]:
        return {"mode": "json"}

    def ingest_params(self) -> dict[str, str]:
        return {"mode": "json"}

    def has_shape(self, payload: Any) -> bool:
        return isinstance(payload, list)

    def items(self, payload: Any) -> list[Any]:
        return payload if isinstance(payload, list) else []

    def jobs(self, payload: Any) -> list[dict[str, Any]]:
        return [j for j in self.items(payload) if isinstance(j, dict)]

    def company_name(self, payload: Any) -> str | None:
        return None  # The Postings API does not expose the company name.

    def recon_job(self, job: dict[str, Any]) -> ReconJob:
        cats = job.get("categories") or {}
        locations: list[str] = []
        if cats.get("location"):
            locations.append(str(cats["location"]))
        for loc in cats.get("allLocations") or []:
            if loc and loc not in locations:
                locations.append(str(loc))
        hints = [str(job["country"])] if job.get("country") else []
        return ReconJob(
            title=str(job.get("text") or ""),
            locations=locations,
            country_hints=hints,
            workplace=job.get("workplaceType"),
            department=cats.get("department") or cats.get("team"),
        )

    def posting_fields(self, job: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
        rj = self.recon_job(job)
        cats = job.get("categories") or {}
        sal = job.get("salaryRange") or {}
        period = LEVER_PERIODS.get(str(sal.get("interval") or ""))
        fields: dict[str, Any] = {
            "posting_id": str(job.get("id") or ""),
            "title": clean(job.get("text")) or "",
            "department": clean(cats.get("department")),
            "team": clean(cats.get("team")),
            "location_raw": rj.locations[0] if rj.locations else None,
            "locations_all": rj.locations,
            "workplace_type_raw": clean(job.get("workplaceType")),
            "employment_type": clean(cats.get("commitment")),
            "country_hint": clean(job.get("country")),
            "published_at": parse_ts(job.get("createdAt")),
            "job_url": job.get("hostedUrl"),
            **api_salary(sal.get("min"), sal.get("max"), sal.get("currency"), period),
        }
        parts = [str(job.get("descriptionPlain") or job.get("description") or "")]
        for item in job.get("lists") or []:
            if isinstance(item, dict):
                parts.append(f"{item.get('text') or ''} {item.get('content') or ''}")
        parts.append(str(job.get("additionalPlain") or job.get("additional") or ""))
        return fields, " ".join(p for p in parts if p)

    def whole_ad(self, job: dict[str, Any]) -> str:
        body = [job.get("opening"), job.get("descriptionBody")]
        parts = body if any(body) else [job.get("description") or job.get("descriptionPlain")]
        for item in job.get("lists") or []:
            if isinstance(item, dict):
                parts += [item.get("text"), item.get("content")]
        parts += [job.get("additional") or job.get("additionalPlain"), job.get("salaryDescription")]
        return "<br>".join(str(p) for p in parts if p)
