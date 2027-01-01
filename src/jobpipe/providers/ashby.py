"""Ashby Job Postings API (https://developers.ashbyhq.com/docs/public-job-posting-api)."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

from jobpipe.extract import Salary, different_ranges
from jobpipe.geo import classify_segment
from jobpipe.providers.base import ReconJob, api_salary, parse_ts
from jobpipe.providers.base import s as clean

ASHBY_PERIODS = {
    "1 YEAR": "year",
    "1 MONTH": "month",
    "1 WEEK": "week",
    "1 DAY": "day",
    "1 HOUR": "hour",
}


class Ashby:
    name = "ashby"
    host = "api.ashbyhq.com"

    def board_url(self, token: str) -> str:
        return f"https://{self.host}/posting-api/job-board/{quote(token, safe='')}"

    def params(self) -> dict[str, str]:
        return {"includeCompensation": "false"}

    def ingest_params(self) -> dict[str, str]:
        return {"includeCompensation": "true"}

    def has_shape(self, payload: Any) -> bool:
        return isinstance(payload, dict) and isinstance(payload.get("jobs"), list)

    def items(self, payload: Any) -> list[Any]:
        return list(payload.get("jobs") or []) if isinstance(payload, dict) else []

    def jobs(self, payload: Any) -> list[dict[str, Any]]:
        # Unlisted postings are reachable only by direct link; they are not on the board.
        listed = self.items(payload)
        return [j for j in listed if isinstance(j, dict) and j.get("isListed", True)]

    def company_name(self, payload: Any) -> str | None:
        return None  # The Posting API does not expose the organisation name.

    def recon_job(self, job: dict[str, Any]) -> ReconJob:
        locations: list[str] = []
        hints: list[str] = []
        if job.get("location"):
            locations.append(str(job["location"]))
        addr = ((job.get("address") or {}).get("postalAddress")) or {}
        if addr.get("addressCountry"):
            hints.append(str(addr["addressCountry"]))
        for sec in job.get("secondaryLocations") or []:
            if not isinstance(sec, dict):
                continue
            if sec.get("location"):
                locations.append(str(sec["location"]))
            country = (sec.get("address") or {}).get("addressCountry")
            if country:
                hints.append(str(country))
        return ReconJob(
            title=str(job.get("title") or ""),
            locations=locations,
            country_hints=hints,
            workplace=job.get("workplaceType"),
            department=job.get("department"),
        )

    @staticmethod
    def _country_hint(job: dict[str, Any], rj: ReconJob) -> str | None:
        """The country field of the primary place. The one of a second place stands in only
        when the primary place names no country itself."""
        first = (((job.get("address") or {}).get("postalAddress")) or {}).get("addressCountry")
        if first:
            return clean(first)
        if rj.locations and classify_segment(rj.locations[0]):
            return None
        return rj.country_hints[0] if rj.country_hints else None

    def _pay_ranges(self, comp: dict[str, Any]) -> int:
        """The ranges behind the one that the board sums up: one for each level, place or kind of
        pay. The sum runs from the lowest to the highest amount of them, in one currency."""
        found: list[Salary] = []
        tiers = comp.get("compensationTiers")
        for tier in tiers if isinstance(tiers, list) else []:
            parts = tier.get("components") if isinstance(tier, dict) else None
            for part in parts if isinstance(parts, list) else []:
                if not isinstance(part, dict) or part.get("compensationType") != "Salary":
                    continue
                period = ASHBY_PERIODS.get(str(part.get("interval") or "").upper())
                pay = api_salary(
                    part.get("minValue"), part.get("maxValue"), part.get("currencyCode"), period
                )
                if pay["api_salary_min"] is not None and period is not None:
                    found.append(
                        Salary(
                            float(pay["api_salary_min"]),
                            float(pay["api_salary_max"] or 0),
                            str(pay["api_salary_currency"]),
                            period,
                        )
                    )
        return max(1, different_ranges(found))

    def posting_fields(self, job: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
        rj = self.recon_job(job)
        salary: dict[str, Any] = {}
        comp = job.get("compensation") or {}
        for comp_part in comp.get("summaryComponents") or []:
            if not isinstance(comp_part, dict) or comp_part.get("compensationType") != "Salary":
                continue
            period = ASHBY_PERIODS.get(str(comp_part.get("interval") or "").upper())
            found = api_salary(
                comp_part.get("minValue"),
                comp_part.get("maxValue"),
                comp_part.get("currencyCode"),
                period,
            )
            if found["api_salary_min"] is not None:
                salary = {**found, "api_salary_ranges": self._pay_ranges(comp)}
                break
        fields: dict[str, Any] = {
            "posting_id": str(job.get("id") or ""),
            "title": clean(job.get("title")) or "",
            "department": clean(job.get("department")),
            "team": clean(job.get("team")),
            "location_raw": rj.locations[0] if rj.locations else None,
            "locations_all": rj.locations,
            "workplace_type_raw": clean(job.get("workplaceType")),
            "employment_type": clean(job.get("employmentType")),
            "country_hint": self._country_hint(job, rj),
            "is_listed": bool(job.get("isListed", True)),
            "published_at": parse_ts(job.get("publishedAt")),
            "job_url": job.get("jobUrl"),
            **salary,
        }
        return fields, job.get("descriptionPlain") or job.get("descriptionHtml")

    def whole_ad(self, job: dict[str, Any]) -> str:
        return str(job.get("descriptionHtml") or job.get("descriptionPlain") or "")
