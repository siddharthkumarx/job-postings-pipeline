# US tech hiring data, checked every day

**Every open job at 1,445 US tech companies, collected every day from public job boards and delivered as one clean table you can download, filter and chart.**

Numbers of 2027-01-02: **60,973 open roles**, 1,460 of 1,464 company job boards read.

**[Open the live dashboard](https://jobs.steadydata.co/)** · **[Want this for your competitors? Free sample](https://steadydata.co/contact/)**

![Animation: open tech jobs are spread across 1,464 company job boards; one daily run collects them into one table (real rows: SpaceX, Anduril Industries, OpenAI); result: 60,973 open roles at 1,445 US tech companies on 2027-01-02](assets/hero.svg)

Built and run by Siddharth Kumar, Founder of [SteadyData](https://steadydata.co). SteadyData is a founder-led e-commerce price and stock monitoring service for DTC brands, Shopify stores and online retailers. This pipeline is the public proof of scale: the same daily reading and checking, on 1,460 sources in one run.

[![Last run](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fsiddharthkumarx%2Fjob-postings-pipeline%2Fmain%2Fpublic%2Fbadges%2Flast-run.json)](public/runs.jsonl) [![Missed runs](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fsiddharthkumarx%2Fjob-postings-pipeline%2Fmain%2Fpublic%2Fbadges%2Fmissed-runs.json)](public/status.json) [![Open roles](https://img.shields.io/endpoint?url=https%3A%2F%2Fraw.githubusercontent.com%2Fsiddharthkumarx%2Fjob-postings-pipeline%2Fmain%2Fpublic%2Fbadges%2Fjobs-tracked.json)](public/status.json) [![Tests](https://github.com/siddharthkumarx/job-postings-pipeline/actions/workflows/ci.yml/badge.svg)](https://github.com/siddharthkumarx/job-postings-pipeline/actions/workflows/ci.yml) [![Code license: PolyForm Noncommercial 1.0.0](https://img.shields.io/badge/code%20license-PolyForm%20Noncommercial%201.0.0-0B7468)](LICENSE) [![Data license: CC BY-NC 4.0](https://img.shields.io/badge/data%20license-CC%20BY--NC%204.0-0B7468)](LICENSE-DATA.md)

## What you get

One row per job: company, job title, location, remote or on-site, salary range when the company publishes one, the date it was first seen and a link to the original posting. Here are 5 real rows from the run of 2027-01-02:

| Company | Job title | Location | Work type | Salary (per year) | First seen |
|---|---|---|---|---|---|
| SpaceX | [Sr. ML Infrastructure Engineer](https://boards.greenhouse.io/spacex/jobs/8946087002?gh_jid=8946087002) | Palo Alto, CA | On-site | $180,000 to $330,000 | 2026-11-30 |
| Anduril Industries | [AI Engineer](https://boards.greenhouse.io/andurilindustries/jobs/5323334007?gh_jid=5323334007) | Costa Mesa, CA | On-site | $220,000 to $292,000 | 2026-12-11 |
| OpenAI | [Machine Learning Engineer, Monetization AI/ML](https://jobs.ashbyhq.com/openai/80f9f564-d789-47bc-91c3-3babf5a1a33d) | San Francisco, CA | On-site | $381,000 to $555,000 | 2026-11-04 |
| Anthropic | [Research Engineer, Machine Learning (Reinforcem…](https://job-boards.greenhouse.io/anthropic/jobs/4613568008) | San Francisco, CA | Hybrid | $500,000 to $850,000 | 2026-11-04 |
| Databricks | [AI Engineer – Forward Deployed Engineering (AI…](https://databricks.com/company/careers/open-positions/job?gh_jid=8410762002) | United States | Not stated | $182,000 to $250,208 | 2026-12-15 |

The run of 2027-01-02 counts 60,973 open roles. The download has one file per month: every job seen in that month, the closed ones too, with every field listed in the [data dictionary](#data-dictionary). A job seen in two months is in both files: to put files together, keep the newer row of each `posting_key`. **[Download the data](https://github.com/siddharthkumarx/job-postings-pipeline/releases/latest)**

### What changed since the run before

Open roles on 2027-01-02: 60,973 open = 60,909 listed + 32 missing once (closed after a 2nd miss) + 32 on 4 boards not read.

The run of 2027-01-02 compared with the run of 2027-01-01:

- **18 new roles** opened, most at Better Money (4), CoreWeave (3), Woolpert (3).
- **195 roles closed**, most at Robinhood (17), SpaceX (16).
- **15 salary ranges** and **3 job titles** were edited by the companies.
- 4 job boards could not be read on 2 January. The roles on them are shown as last seen, and none counts as new or closed.

## Why you can trust this data

- **Spot-checked against a second source.** Every run re-reads 30 random jobs from a second official address at the job board. On 2027-01-02, 30 of 30 matched.
- **Doubtful values are held back, not guessed.** On 2027-01-02, the pay of 69 listed jobs was left empty in US dollars, because the amount looked wrong or its currency has no official rate, and 0 malformed job ads were set aside. A run that looks wrong as a whole is not published; the last good data stays up.
- **Nothing silently missing.** 1,460 of 1,464 company job boards were read on 2027-01-02; 36 more of the 1,500 on the list no longer exist. A job counts as closed only after two runs in a row have read its board without finding it.
- **Polite collection.** One request per job board per day, plus the spot checks and a few second tries (1,530 requests on 2027-01-02), no logins, official public job-board feeds only.
- **Daily runs delivered: 57 of 60.** The run of 2027-01-02 passed all 107 automatic data checks. Every run that was started, a held or failed one too, is in the [run log](public/runs.jsonl); the [status file](public/status.json) counts the days without new data.

Every rule behind these lines: [docs/method.md](docs/method.md).

## How it works

![Animation of the pipeline: source (3 public job-board APIs), collect (Python), check (dbt and pytest), store (DuckDB), deliver (GitHub); 1,460 job boards in about 14 minutes, once a day](assets/pipeline.svg)

Once a day the pipeline asks the public job board of every company on its list (779 on Greenhouse, 669 on Ashby, 52 on Lever), cleans and tests every job, keeps the history, and refreshes the table, the [dashboard](https://jobs.steadydata.co/) and a monthly download. A full run takes about 14 minutes.

![Bar chart of open data roles on 2027-01-02: ml engineer 1,415, data engineer 390, data analyst 226, analytics engineer 90](assets/data-roles.svg)

![The top of the live dashboard when the picture was taken: open roles, companies, US and data roles, salaries and daily runs delivered](assets/dashboard.png)

The picture is taken on Mondays. The [live dashboard](https://jobs.steadydata.co/) has the newest numbers.

## What broke and how I fixed it

![Animation: one square per run, amber for a held or failed run; a real incident and what was changed; then the job boards read on 2027-01-02](assets/maintenance-loop.svg)

- **2026-12-31: The page said 1,500 companies and meant job boards.** The first line of the page spoke of open roles at 1,500 US tech companies. That is the number of job boards on our list. On 31 December, 1,446 companies had an open role. The number of open roles was right. The page now counts the companies that have an open role. All numbers that the stored days can prove were counted again, and labels that said more than was counted were corrected.
- **2026-12-31: About one job in twenty stood in the wrong group.** Security guards were counted with information security, and some lawyers, IT engineers and chip engineers stood in the wrong group. On 31 December that was 3,226 of the 61,416 roles then open. The total of open roles was right. The rules that read a job title were repaired, and every day since the start was read again. Every job that moved is listed with its old and its new group.
- **2026-12-29: Half of the "software engineers" had no word of software in their title.** Every engineer whose title fitted no other group was counted as a software engineer: chemical, civil and structures engineers too. On 28 December that was 6,906 of 13,617. The total of open roles was right. A job counts as software only when its title says so. Engineers of another or of no stated kind now have a group of their own, for every day since the start.

Every incident, with its cause and fix: [docs/incidents.md](docs/incidents.md).

## Who uses data like this

- **Recruiters and staffing teams** see which companies are hiring for which roles, and where, before they make a call.
- **HR-tech and people-analytics teams** plug the daily table into their own products and track open roles, time-to-fill and salary ranges over time.
- **Analysts and data hiring managers** compare pay and demand for data engineers, analytics engineers, data analysts and ML engineers at 1,445 US tech companies.

## Want this for your own sites?

SteadyData builds custom data feeds like this one for your own target sites: job boards, competitor career pages, marketplaces, price lists and other public data.

- **Free sample first.** Up to 1,000 real rows from your own target sites within 48 hours, before you pay anything.
- **Data on schedule.** Delivered daily or weekly as Excel, CSV, JSON or Google Sheets.

No sales calls needed. Everything by email.

**[Get a free sample →](https://steadydata.co/contact/)** · [How SteadyData works →](https://steadydata.co) · [hello@steadydata.co](mailto:hello@steadydata.co)

## FAQ

**How fresh is the data?**
Every company's job board is read once a day. The newest numbers are those of 2027-01-02, and daily runs delivered so far: 57 of 60. The run is scheduled for 07:41 UTC, but GitHub's scheduler starts it late. Over the last 14 days it started 8 runs 6.1 to 9.5 hours late (median 7.4 hours), and 6 were started by hand. Every one of those days was still delivered. New data usually arrives in the afternoon UTC.

**What happens when a site changes?**
The daily checks notice it: that day's data is held back instead of published, the last good data stays up, and I get an alert. I fix the collector, usually the same day, and the incident goes in the public log above.

**Can you track my competitors' sites?**
Yes, if the information is publicly visible without logging in. Email the list of sites to [hello@steadydata.co](mailto:hello@steadydata.co). SteadyData checks what can be collected and how often, then sends a free sample.

**Is it legal and polite?**
This project reads only public pages and official public feeds, follows each site's published rate limits, collects no personal data and links back to every original posting. See [Data use and compliance](#data-use-and-compliance).

**Where are the plans?**
On [steadydata.co/pricing](https://steadydata.co/pricing/). Custom feeds get a fixed quote after the free sample.

## Data dictionary

One row per job posting ever seen. Real values are from the run of 2027-01-02.

<details>
<summary>Every field, with its real value</summary>

| Field | Type | Meaning | Real value (2027-01-02) |
|---|---|---|---|
| `posting_key` | text | Unique ID of the job posting in this dataset | `001d38d84cc2…` |
| `provider` | text | Job-board software the company uses: Greenhouse, Lever or Ashby | greenhouse |
| `board` | text | The company's board name on that job board | spacex |
| `company_id` | text | Unique ID of the company in this dataset | `c12f2c997835…` |
| `company_name` | text | Company name | SpaceX |
| `posting_id` | text | The job board's own ID for the posting | 8958643002 |
| `title` | text | Job title as the company wrote it | Product Growth Lead (Starlink) |
| `role_family` | text | Role type worked out from the title (e.g. data engineer) | marketing |
| `seniority` | text | Level (intern to VP) from the title, or else from the years of experience the ad asks for; mid without either | senior |
| `seniority_source` | text | Where the level came from: the title, the job ad text, or a default | title |
| `department` | text | Department or team as published | Starlink Consumer |
| `location_raw` | text | Main location as the company wrote it | Redmond, WA |
| `country_code` | text | Country code (US, GB …); empty if unknown | US |
| `state_code` | text | US state code, for US jobs | WA |
| `city` | text | City, when it can be read from the location; the first one when it names several | Redmond |
| `remote_type` | text | Remote, hybrid, on-site, or not stated | onsite |
| `employment_type` | text | Full-time, part-time, contract, internship, temporary, or not stated | unknown |
| `salary_min` | number | Lowest salary as published, in its own currency and period | 82000 |
| `salary_max` | number | Highest salary as published | 120000 |
| `salary_currency` | text | Currency of the published salary | USD |
| `salary_period` | text | Whether the published salary is per year, month, week, day or hour | year |
| `salary_min_annual` | number | Lowest salary as a full year's amount (an hour counts 2,080 times, for part-time jobs too) | 82000 |
| `salary_max_annual` | number | Highest salary as a full year's amount, worked out in the same way | 120000 |
| `salary_min_usd_annual` | number | Lowest yearly salary in US dollars | 82000 |
| `salary_max_usd_annual` | number | Highest yearly salary in US dollars | 120000 |
| `salary_source` | text | Where the salary came from: the job board's salary field or the ad text | description |
| `fx_rate_date` | date | Date of the official exchange rate used for the dollar conversion | 2026-11-23 |
| `job_url` | text | Link to the original posting | [link](https://boards.greenhouse.io/spacex/jobs/8958643002?gh_jid=8958643002) |
| `published_at` | date and time (UTC) | When the job board says the posting was published or created | 2026-11-23 16:32:36+00:00 |
| `first_seen` | date | First day the job was seen | 2026-11-23 |
| `last_seen` | date | Last day the job was seen | 2027-01-02 |
| `closed_on` | date | First day the job was missing (counted as closed once two runs in a row have read its board without it) | empty while the job is open |
| `close_confirmed_on` | date | Day the job was counted as closed: the second of those two runs | empty while the job is open |
| `is_open` | yes / no | Whether the job was open in the run that wrote the file | true |
| `days_open` | whole number | Days the job has been open so far, or was open in total | 41 |
| `left_censored` | yes / no | Yes if the job was already open on the first day it was tracked | false |
| `version_count` | whole number | How many times the title, location or salary changed, plus one | 2 |
| `taxonomy_version` | text | Version of the rules used for role type and level | 2026-12-31 |
| `board_gone_on` | date | Day from which the company's job board no longer exists; the job then counts neither as open nor as closed | empty |
| `salary_ranges` | whole number | How many different pay ranges the ad names (by level, by place, or a total beside the base); above 1, read the ad before you quote the salary | 2 |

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
- `robots.txt` and rate limits are respected: one request per job board per day plus the spot checks and a few second tries, a pause between requests, and Lever at no more than one request per second as its `robots.txt` asks.
- No personal data: recruiter or hiring-manager names, emails and phone numbers are never collected or stored.
- No job descriptions or images are republished. Descriptions are read once, in memory, only to find the salary, remote work, years of experience and, for remote jobs, the places they name, and are then discarded. Every row links back to the original posting.
- **Opt-out:** email [hello@steadydata.co](mailto:hello@steadydata.co) and your company's postings are removed within 24 hours.

## License

The code is released under the [PolyForm Noncommercial License 1.0.0](LICENSE). The published dataset is factual job metadata compiled from public postings, shared under [CC BY-NC 4.0](LICENSE-DATA.md) with attribution to SteadyData. Free to read, learn from and use for non-commercial purposes; for commercial use or a managed feed, contact hello@steadydata.co. Earlier terms: [license history](LICENSE-HISTORY.md). Each posting belongs to the company that published it and is linked at its source. Citation details are in [CITATION.cff](CITATION.cff); the dataset card is in [docs/dataset-card.md](docs/dataset-card.md).

Built and maintained by Siddharth Kumar, Founder of SteadyData · [steadydata.co](https://steadydata.co)
