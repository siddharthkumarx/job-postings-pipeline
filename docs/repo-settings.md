# Repository settings (paste into the public repo)

The repo was published in place (see `docs/publish-checklist.md`); these are the settings to click.

## About → Description (under 350 characters)

Every open job at 1,500 US tech companies, read daily from public job boards, tested, and published as a free dataset (CSV, Parquet) with a live dashboard. Python, dbt, DuckDB. Built by SteadyData.

(197 characters)

## About → Website

https://jobs.steadydata.co/

## About → Topics (8)

```
job-postings
hiring-data
labor-market
open-data
web-scraping
data-pipeline
dbt
duckdb
```

## Social preview

Settings → General → Social preview → upload `assets/social-preview.png` (1280×640).

## Other settings

- **Pages:** Settings → Pages → Source: GitHub Actions; Custom domain `jobs.steadydata.co` (DNS: CNAME `jobs` to `siddharthkumarx.github.io` at the steadydata.co DNS host; the domain is verified on the account), then Enforce HTTPS. The old project address forwards there (13 Dec 2026). Then set the repository variable `PAGES_ENABLED=true` (Settings → Secrets and variables → Actions → Variables).
- **Secret `HF_TOKEN`:** a Hugging Face write token, for the dataset upload (the run skips it cleanly when absent).
- **Default branch:** `main`. The badge URLs read `public/badges/*.json` from `main` (set in `templates/readme.yml`).
- **Releases:** the `dataset-YYYY-MM` release is marked "latest" by every run, so the README's "Download the data" link always points at the current month.
- **Publishing record:** `docs/publish-checklist.md`.
