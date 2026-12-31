# US tech hiring data, checked every day

**Every open job at 1,500 US tech companies, collected every day from their public job boards and delivered as one clean table you can download, filter and chart.**

Latest run, 2026-12-31: **61,416 open roles**, 1,461 of 1,500 company job boards read.

**[Open the live dashboard](https://jobs.steadydata.co/)** · **[Want this for your competitors? Free sample](https://steadydata.co/contact/)**

![Animation: open tech jobs are spread across 1,500 company job boards; one daily run collects them into one table (real rows: SpaceX, Anduril Industries, OpenAI); result: 61,416 open roles at 1,500 US tech companies, checked every day](assets/hero.svg)

Built and run by Siddharth Kumar, Founder of [SteadyData](https://steadydata.co). SteadyData is a founder-led e-commerce price and stock monitoring service for DTC brands, Shopify stores and online retailers. This pipeline is the public proof of scale: the same daily reading and checking, on 1,500 sources in one run.

[![Last run](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fsiddharthkumarx%2Fjob-postings-pipeline%2Fmain%2Fpublic%2Fbadges%2Flast-run.json)](public/runs.jsonl) [![Missed runs](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fsiddharthkumarx%2Fjob-postings-pipeline%2Fmain%2Fpublic%2Fbadges%2Fmissed-runs.json)](public/status.json) [![Open roles](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fsiddharthkumarx%2Fjob-postings-pipeline%2Fmain%2Fpublic%2Fbadges%2Fjobs-tracked.json)](public/status.json) [![Tests](https://github.com/siddharthkumarx/job-postings-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/siddharthkumarx/job-postings-pipeline/actions/workflows/ci.yml) [![Code license: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/code%20license-PolyForm%20Noncommercial%201.0.0-0B7468)](LICENSE) [![Data license: CC BY-NC 4.0](https://img.shields.io/badge/data%20license-CC%20BY--NC%204.0-0B7468)](LICENSE-DATA.md)

## What you get

One row per job: company, job title, location, remote or on-site, salary range when the company publishes one, the date it was first seen and a link to the original posting. Here are 5 real rows from the run of 2026-12-31:

| Company | Job title | Location | Work type | Salary (per year) | First seen |
|---|---|---|---|---|---|
| SpaceX | [Sr. ML Infrastructure Engineer](https://boards.greenhouse.io/spacex/jobs/8946087002?gh_jid=8946087002) | Palo Alto, CA | On-site | $180,000 to $330,000 | 2026-11-30 |
| Anduril Industries | [AI Engineer](https://boards.greenhouse.io/andurilindustries/jobs/5323334007?gh_jid=5323334007) | Costa Mesa, CA | On-site | $220,000 to $292,000 | 2026-12-11 |
| OpenAI | [Machine Learning Engineer, Monetization AI/ML](https://jobs.ashbyhq.com/openai/80f9f564-d789-47bc-91c3-3babf5a1a33d) | San Francisco, CA | On-site | $381,000 to $555,000 | 2026-11-04 |
| Anthropic | [ML/Research Engineer, Safeguards](https://job-boards.greenhouse.io/anthropic/jobs/4949336008) | San Francisco, CA | Hybrid | $350,000 to $500,000 | 2026-11-04 |
| Databricks | [AI Engineer – Forward Deployed Engineering (AI…](https://databricks.com/company/careers/open-positions/job?gh_jid=8410762002) | United States | Not stated | $182,000 to $250,208 | 2026-12-15 |

The latest run counts 61,416 open roles. The download keeps closed jobs too, one row per job ever seen, with every field listed in the [data dictionary](#data-dictionary). **[Download the data](https://github.com/siddharthkumarx/job-postings-pipeline/releases/latest)**

### What changed today

Open roles on 2026-12-31: 61,416 open = 60,937 listed today + 450 missing once (closed after a 2nd miss) + 29 on 39 boards not read today.

Compared with the run of 2026-12-30:

- **300 new roles** opened, most at SpaceX (46), Esri (24), Varda Space Industries (14).
- **496 roles closed**, most at SpaceX (32), Esri (15).
- **42 salary ranges** and **46 job titles** were edited by the companies.

## Why you can trust this data

- **Spot-checked against a second source.** Every run re-reads 30 random jobs from a second official address at the job board. Latest run (2026-12-31): 30 of 30 matched.
- **Doubtful values are held back, not guessed.** In the latest run, 69 salary figures that looked wrong were left empty and 0 malformed job ads were set aside. A run that looks wrong as a whole is not published; yesterday's data stays up.
- **Nothing silently missing.** 1,461 of 1,500 company job boards were read in the latest run. A job counts as closed only after it is missing on two days in a row.
- **Polite collection.** One request per company per day plus the spot checks (1,531 requests in the latest run), no logins, official public job-board feeds only.
- **Daily runs delivered: 55 of 58.** The latest run passed all 106 automatic data checks. Missed or held days are counted in public: see the [run log](public/runs.jsonl).

Every rule behind these lines: [docs/method.md](docs/method.md).

## How it works

![Animation of the pipeline: source (3 job boards), collect (Python), check (dbt and pytest), store (DuckDB), deliver (GitHub); 1,500 job boards in about 10 minutes, once a day](assets/pipeline.svg)

Once a day the pipeline reads the public job board of every tracked company (779 on Greenhouse, 669 on Ashby, 52 on Lever), cleans and tests every job, keeps the history, and refreshes the table, the [dashboard](https://jobs.steadydata.co/) and a monthly download. A full run takes about 10 minutes.

![Bar chart of open data roles today: ml engineer 1,354, data engineer 383, data analyst 224, analytics engineer 94](assets/data-roles.svg)

![The live dashboard: companies tracked, open roles, daily runs delivered, hiring trends, role families, data roles, salary bands and days open](assets/dashboard.png)

## What broke and how I fixed it

![Animation: one square per daily run, amber for a held or failed run; a real incident and its fix the same day; then the job boards read in the latest run](assets/maintenance-loop.svg)

- **2026-12-29: Half of the "software engineers" had no word of software in their title.** Every engineer whose title fitted no other group was counted as a software engineer: chemical, civil and structures engineers too. On 28 December that was 6,906 of 13,617. The total of open roles was right. A job counts as software only when its title says so. Engineers of another or of no stated kind now have a group of their own, for every day since the start.
- **2026-12-23: Pay in pesos was shown as dollars, and Sydney was put in Great Britain.** Four jobs in Mexico were listed at up to $1,975,000 a year, because the ad wrote pesos with a "$". And 61 jobs in New South Wales, Australia, were listed under Great Britain. A "$" in a country with its own dollar or peso is no longer read as US dollars; the pay stays empty unless the ad names the money. Places are now read by city, province and country together.
- **2026-12-23: Roles of companies whose job board was gone stayed open.** When a company closed or moved its job board, its last roles stayed in the count of open roles. By 22 December that was 811 of 63,253 roles, about 1 in 78. After a board is gone for a week, its roles leave the count, and they are not reported as closed, because nobody saw them close. I now get a message with the name of the board.

Every incident, with its cause and fix: [docs/incidents.md](docs/incidents.md).

## Who uses data like this

- **Recruiters and staffing teams** see which companies are hiring for which roles, and where, before they make a call.
- **HR-tech and people-analytics teams** plug the daily table into their own products and track open roles, time-to-fill and salary ranges over time.
- **Analysts and data hiring managers** compare pay and demand for data engineers, analytics engineers, data analysts and ML engineers across 1,500 companies.

## Want this for your own sites?

SteadyData builds custom data feeds like this one for your own target sites: job boards, competitor career pages, marketplaces, price lists and other public data.

- **Free sample first.** Up to 1,000 real rows from your own target sites within 48 hours, before you pay anything.
- **Data on schedule.** Delivered daily or weekly as Excel, CSV, JSON or Google Sheets.

No sales calls needed. Everything by email.

**[Get a free sample →](https://steadydata.co/contact/)** · [How SteadyData works →](https://steadydata.co) · [hello@steadydata.co](mailto:hello@steadydata.co)

## FAQ

**How fresh is the data?**
Every company's job board is read once a day. The latest run was on 2026-12-31, and daily runs delivered so far: 55 of 58. The run is scheduled for 07:41 UTC, but GitHub's scheduler has started it late: over the last 14 days, 1.7 to 9.5 hours late (median 6.9 hours), so new data usually arrives in the afternoon UTC. Every one of those days was still delivered.

**What happens when a site changes?**
The daily checks notice it: that day's data is held back instead of published, yesterday's data stays up, and I get an alert. I fix the collector, usually the same day, and the incident goes in the public log above.

**Can you track my competitors' sites?**
Yes, if the information is publicly visible without logging in. Email the list of sites to [hello@steadydata.co](mailto:hello@steadydata.co). SteadyData checks what can be collected and how often, then sends a free sample.

**Is it legal and polite?**
This project reads only public pages and official public feeds, follows each site's published rate limits, collects no personal data and links back to every original posting. See [Data use and compliance](#data-use-and-compliance).

**Where are the plans?**
On [steadydata.co/pricing](https://steadydata.co/pricing/). Custom feeds get a fixed quote after the free sample.

## Data dictionary

One row per job posting ever seen. Real values are from the run of 2026-12-31.

<details>
<summary>Every field, with its real value</summary>

| Field | Type | Meaning | Real value (2026-12-31) |
|---|---|---|---|
| `posting_key` | text | Unique ID of the job posting in this dataset | `001d38d84cc2…` |
| `provider` | text | Job-board software the company uses: Greenhouse, Lever or Ashby | greenhouse |
| `board` | text | The company's board name on that job board | spacex |
| `company_id` | text | Unique ID of the company in this dataset | `c12f2c997835…` |
| `company_name` | text | Company name | SpaceX |
| `posting_id` | text | The job board's own ID for the posting | 8958643002 |
| `title` | text | Job title as the company wrote it | Product Growth Lead (Starlink) |
| `role_family` | text | Role type worked out from the title (e.g. data engineer) | marketing |
| `seniority` | text | Level worked out from the title (intern to VP) | senior |
| `seniority_source` | text | Where the level came from: the title, the job ad text, or a default | title |
| `department` | text | Department or team as published | Starlink Consumer |
| `location_raw` | text | Main location as the company wrote it | Redmond, WA |
| `country_code` | text | Country code (US, GB …); empty if unknown | US |
| `state_code` | text | US state code, for US jobs | WA |
| `city` | text | City, when it can be read from the location | Redmond |
| `remote_type` | text | Remote, hybrid, on-site, or not stated | onsite |
| `employment_type` | text | Full-time, part-time, contract, internship, temporary, or not stated | unknown |
| `salary_min` | number | Lowest salary as published, in its own currency and period | 82000 |
| `salary_max` | number | Highest salary as published | 120000 |
| `salary_currency` | text | Currency of the published salary | USD |
| `salary_period` | text | Whether the published salary is per year, month, week, day or hour | year |
| `salary_min_annual` | number | Lowest salary converted to a yearly amount | 82000 |
| `salary_max_annual` | number | Highest salary converted to a yearly amount | 120000 |
| `salary_min_usd_annual` | number | Lowest yearly salary in US dollars | 82000 |
| `salary_max_usd_annual` | number | Highest yearly salary in US dollars | 120000 |
| `salary_source` | text | Where the salary came from: the job board's salary field or the ad text | description |
| `fx_rate_date` | date | Date of the official exchange rate used for the dollar conversion | 2026-11-23 |
| `job_url` | text | Link to the original posting | [link](https://boards.greenhouse.io/spacex/jobs/8958643002?gh_jid=8958643002) |
| `published_at` | date and time (UTC) | When the company published or last updated the posting | 2026-11-23 16:32:36+00:00 |
| `first_seen` | date | First day the job was seen | 2026-11-23 |
| `last_seen` | date | Last day the job was seen | 2026-12-31 |
| `closed_on` | date | First day the job was missing (counted as closed once it is missing two days in a row) | empty while the job is open |
| `close_confirmed_on` | date | Day the job was counted as closed: the second day in a row it was missing | empty while the job is open |
| `is_open` | yes / no | Whether the job was open in the latest run | true |
| `days_open` | whole number | Days the job has been open so far, or was open in total | 39 |
| `left_censored` | yes / no | Yes if the job was already open on the first day it was tracked | false |
| `version_count` | whole number | How many times the title, location or salary changed, plus one | 2 |
| `taxonomy_version` | text | Version of the rules used for role type and level | 2026-12-29 |
| `board_gone_on` | date | run date from which the company's board no longer exists or is no longer tracked; the role is then neither open nor closed, because nobody saw it close (D-023); null otherwise | empty |

</details>

<details>
<summary><b>For engineers</b></summary>

Python (httpx, Pydantic), dbt and DuckDB on GitHub Actions: bronze Parquet per day, tested models, gold tables with enforced contracts, and a run that is published or held.

```bash
git clone https://github.com/siddharthkumarx/job-postings-pipeline.git && cd job-postings-pipeline
uv sync
uv run pytest
```

Data model, repository layout, local runs, tests and key decisions: [docs/engineering.md](docs/engineering.md). Full design: [docs/architecture.md](docs/architecture.md).

</details>

## Data use and compliance

- Only public job-board pages and the official public job-board APIs of Greenhouse, Lever and Ashby are used. No logins, no paywalls.
- `robots.txt` and rate limits are respected: at most one request per company per day, a pause between requests, and Lever at no more than one request per second as its `robots.txt` asks.
- No personal data: recruiter or hiring-manager names, emails and phone numbers are never collected or stored.
- No job descriptions or images are republished. Descriptions are read once, in memory, only to find the salary, the remote hints and, for remote jobs, the places they name, and are then discarded. Every row links back to the original posting.
- **Opt-out:** email [hello@steadydata.co](mailto:hello@steadydata.co) and your company's postings are removed within 24 hours.

## License

The code is released under the [PolyForm Noncommercial License 1.0.0](LICENSE). The published dataset is factual job metadata compiled from public postings, shared under [CC BY-NC 4.0](LICENSE-DATA.md) with attribution to SteadyData. Free to read, learn from and use for non-commercial purposes; for commercial use or a managed feed, contact hello@steadydata.co. Earlier terms: [license history](LICENSE-HISTORY.md). Each posting belongs to the company that published it and is linked at its source. Citation details are in [CITATION.cff](CITATION.cff); the dataset card is in [docs/dataset-card.md](docs/dataset-card.md).

Built and maintained by Siddharth Kumar, Founder of SteadyData · [steadydata.co](https://steadydata.co)
