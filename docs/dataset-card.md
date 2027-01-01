---
license: cc-by-nc-4.0
pretty_name: US tech job postings (daily)
language:
- en
tags:
- jobs
- job-postings
- hiring
- labor-market
- salaries
- data-engineering
task_categories:
- tabular-classification
- time-series-forecasting
size_categories:
- 100K<n<1M
configs:
- config_name: default
  data_files: "data/job_postings_*.parquet"
---

# US tech job postings (daily)

Open jobs at 1,445 US tech companies, collected every day from the public Greenhouse, Lever and Ashby job boards by the source-available pipeline [siddharthkumarx/job-postings-pipeline](https://github.com/siddharthkumarx/job-postings-pipeline). The run of 2027-01-01 counts 61,148 open roles: 61,148 open = 60,912 listed + 204 missing once (closed after a 2nd miss) + 32 on 4 boards not read.

## Dataset summary

- **One row per job posting.** Each row has the current attributes of the posting (title, role family, seniority, location, remote type, salary range), its lifecycle (first seen, last seen, first day missing, day counted as closed, days open) and a link to the original posting.
- **Files:** one Parquet file per month, `data/job_postings_YYYY-MM.parquet`, containing every posting seen during that month. A posting seen in two months is in both files: to put files together, keep the newer row of each `posting_key`. It is refreshed every day of the month. A job stands as of the run that wrote the file last (`as_of` in the metadata of the file), so an older file can say that a job closed after its month.
- **Coverage:** a list of 1,500 company job boards, 779 on Greenhouse, 669 on Ashby and 52 on Lever; 36 of them no longer exist. How they were chosen is in [docs/sources.md](https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/docs/sources.md).

## Fields

| Field | Type | Meaning |
|---|---|---|
| `posting_key` | text | Unique ID of the job posting in this dataset |
| `provider` | text | Job-board software the company uses: Greenhouse, Lever or Ashby |
| `board` | text | The company's board name on that job board |
| `company_id` | text | Unique ID of the company in this dataset |
| `company_name` | text | Company name |
| `posting_id` | text | The job board's own ID for the posting |
| `title` | text | Job title as the company wrote it |
| `role_family` | text | Role type worked out from the title (e.g. data engineer) |
| `seniority` | text | Level (intern to VP) from the title, or else from the years of experience the ad asks for; mid without either |
| `seniority_source` | text | Where the level came from: the title, the job ad text, or a default |
| `department` | text | Department or team as published |
| `location_raw` | text | Main location as the company wrote it |
| `country_code` | text | Country code (US, GB …); empty if unknown |
| `state_code` | text | US state code, for US jobs |
| `city` | text | City, when it can be read from the location; the first one when it names several |
| `remote_type` | text | Remote, hybrid, on-site, or not stated |
| `employment_type` | text | Full-time, part-time, contract, internship, temporary, or not stated |
| `salary_min` | number | Lowest salary as published, in its own currency and period |
| `salary_max` | number | Highest salary as published |
| `salary_currency` | text | Currency of the published salary |
| `salary_period` | text | Whether the published salary is per year, month, week, day or hour |
| `salary_min_annual` | number | Lowest salary as a full year's amount (an hour counts 2,080 times, for part-time jobs too) |
| `salary_max_annual` | number | Highest salary as a full year's amount, worked out in the same way |
| `salary_min_usd_annual` | number | Lowest yearly salary in US dollars |
| `salary_max_usd_annual` | number | Highest yearly salary in US dollars |
| `salary_source` | text | Where the salary came from: the job board's salary field or the ad text |
| `fx_rate_date` | date | Date of the official exchange rate used for the dollar conversion |
| `job_url` | text | Link to the original posting |
| `published_at` | date and time (UTC) | When the job board says the posting was published or created |
| `first_seen` | date | First day the job was seen |
| `last_seen` | date | Last day the job was seen |
| `closed_on` | date | First day the job was missing (counted as closed once two runs in a row have read its board without it) |
| `close_confirmed_on` | date | Day the job was counted as closed: the second of those two runs |
| `is_open` | yes / no | Whether the job was open in the run that wrote the file |
| `days_open` | whole number | Days the job has been open so far, or was open in total |
| `left_censored` | yes / no | Yes if the job was already open on the first day it was tracked |
| `version_count` | whole number | How many times the title, location or salary changed, plus one |
| `taxonomy_version` | text | Version of the rules used for role type and level |
| `board_gone_on` | date | Day from which the company's job board no longer exists; the job then counts neither as open nor as closed |
| `salary_ranges` | whole number | How many different pay ranges the ad names (by level, by place, or a total beside the base); above 1, read the ad before you quote the salary |

The full contract (types, keys, guarantees, versioning policy) is in [docs/data-contracts.md](https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/docs/data-contracts.md).

## How the data is made

1. Each company's public job board is read once a day through the official job-board API (Greenhouse Job Board API, Lever Postings API, Ashby Posting API), with per-host rate limits.
2. Job descriptions are read in memory only, to extract salary, remote work, years of experience and, for remote jobs, the places they name, and are never stored.
3. dbt models deduplicate, classify titles (versioned taxonomy), parse locations, annualise salaries and convert them to USD at the ECB reference rate, and track each posting's history.
4. Quality gates (data tests, row-count and null-rate guards, and a spot check that re-reads a random set of postings from a second address) decide whether a day is published. A doubtful day is held back instead.

## Known limitations

- Only companies that use Greenhouse, Lever or Ashby are covered, and the 1,500 were chosen by a documented rule (at least half of the jobs with a known country in the US, at least 40% technical titles on the day they were chosen). Some of them are hardly tech companies.
- Salary is present only when the company publishes it (in the posting data or the description). It is shown as a full year's amount: an hour counts 2,080 times, for part-time jobs too.
- Each ad counts as one role. The same job advertised twice, or on two job boards of one company, counts twice, and so does an ad that only collects applications for later.
- Days open are known exactly only for postings first seen after the pipeline started; earlier postings are flagged `left_censored`.
- The role family comes from the words of the title. The level comes from the title, or else from the years of experience the ad asks for; without either it is `mid`. Both can be wrong for unusual titles.

## Personal data and opt-out

The dataset contains no personal data: no recruiter or hiring-manager names, emails or phone numbers, and no description text. Companies can ask for their postings to be removed by emailing [hello@steadydata.co](mailto:hello@steadydata.co); removal happens within 24 hours.

## License and citation

The compiled dataset is licensed under [CC BY-NC 4.0](https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/LICENSE-DATA.md), with attribution to SteadyData; the pipeline code under the [PolyForm Noncommercial License 1.0.0](https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/LICENSE). For commercial use, email [hello@steadydata.co](mailto:hello@steadydata.co). Earlier terms: [license history](https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/LICENSE-HISTORY.md). Each posting belongs to the company that published it and is linked at its source. Please cite with the metadata in [CITATION.cff](https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/CITATION.cff):

> Siddharth Kumar. *US tech job postings (daily)*. https://github.com/siddharthkumarx/job-postings-pipeline

Built and maintained by Siddharth Kumar, Founder of SteadyData · [steadydata.co](https://steadydata.co)
