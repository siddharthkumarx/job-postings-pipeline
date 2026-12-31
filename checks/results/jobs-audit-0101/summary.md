# Audit of jobs.steadydata.co, 31 December 2026

What was checked: the page, the README, the dataset card, the pictures, `status.json`, the summary files and `data/index.json` of the run of 2026-12-31. The feed is `data/index.json` with the monthly Parquet files; the page has no other one.

The live page and the files in `public/` change with the first daily run after this branch is merged. Nothing in `public/` or in the stored data was edited by hand.

## In short

| | Before | After |
|---|---|---|
| Public numbers, names and rows that agree with a second count | 4,458 | 5,008 |
| That differ | 99 | 0 |
| Numbers fixed in the settings (times, limits, addresses) | 30 | 35 |
| That the count cannot check | 190 | 185 |

Of the 99, 90 were wrong or did not agree with their label. The other 9 are a file and 8 keys that are new with this branch, so the live page cannot have them yet.

"After" is the page as the next run would make it from the same 55 stored days. Every line is in `recount-before.csv` and `recount-after.csv`. Each of the 99,370 jobs in the monthly files was also compared with its ad as stored.

The totals were right: 61,416 open roles, 300 new and 496 closed on 31 December, before and after.

## Repaired

### Numbers and labels (D-032)

- **1,500 "companies" were job boards**: 27 places on the page, README, card and pictures, and 3 bars of the provider chart. 1,446 companies had an open role, 1,465 of the 1,500 boards still exist, 1,461 were read. Each place now says which one it means.
- **15 pay amounts were $1k too low**, because a half was rounded to the even number, and so were 12 texts that show at a touch of a bar.
- **3 times "0"** new or closed roles stood on the first runs, when nobody could know them. Now "–".
- **22 weekly counts were off by 1 or 2**, because 73 titles have odd spaces: 71 titles are written another way now and 2 have another group (2 lines of the count).
- **How late the runs start** was wrong in 4 places (2 numbers on the page and in the README): "1.7 to 9.5 hours, median 6.9" counted 4 runs that were started by hand. GitHub's scheduler started 10 runs, 5.9 to 9.5 hours late, median 7.2.
- **2 lines are jobs against their ads:** 348 jobs with a plain US place had another state or city than the second count, 341 of them because New York stood in the table under three names ("New York", "New York City", "NYC"); and 141 with "remote" in the title did not count as remote.
- **Labels:** no "today" on a page that stays the same until the next run. Pay of data roles in the US and in all countries are two numbers with two names. The level of 16,045 open roles comes from the years of experience in the ad, and the page said that all come from the title. Salaries are those of all roles seen, open or not, and the page did not say so. A chart left out days with 0 roles of a kind. Days open are cut off by our own history of 57 days, and the page says so.
- **Said on the page now:** 847 open ads repeat the company, title and place of another one; open applications count too; pay per hour is turned into a full year, for part-time jobs too.

### Titles, places, names (D-030, D-031)

300 of the 61,416 open roles were drawn by lot (`random.Random(20270101)`), each read against its title. All verdicts are in `roles-300.csv`.

| Field | Right | Wrong | Not said | Could not be judged |
|---|---|---|---|---|
| Job family | 259 | 24 (all repaired) | | 17 |
| Level | 151 | 4 (all repaired) | 52, counted as mid | 93, from the ad text, which is not stored |
| Place | 270 | 11 (3 repaired, 8 open) | | 3, and 16 remote jobs (D-029) |
| Remote or not | 107 | 1 (repaired) | 104 with a place, counted as on-site; 13 with nothing | 75, from the ad text |
| Pay | 43 | 0 | 107 have none | 144 look right but come from the ad text; 6 unclear |
| Company name | 291 | 8 (all repaired) | | 1 |

Dates: 290 right, 10 were published later than we first saw them, because some boards renew the date. Listed twice: 5 of 300. Not a real opening: 4 of 300 (open applications).

What each repaired rule changes, in all 99,370 roles and in the 61,416 open ones. The rows are in the `movers-*.csv` files. The titles that left their old group were read one by one, and again those that only moved with the rules of the last round (213 titles).

| Rule | All roles | Open roles |
|---|---|---|
| Architects have the level of their title, not staff by themselves | 939 | 611 |
| Partner managers, account directors are sales | 630 | 368 |
| "Manager, Software Engineering" in any word order | 581 | 367 |
| Guards, teachers and sellers are not information security | 568 | 304 |
| "Software engineer" in the title means software | 459 | 327 |
| Technicians, buyers, sellers are not hardware engineers | 368 | 272 |
| Grades V, VI and 1 to 4 are read | 365 | 142 |
| Therapists, guards and technicians have no family here ("other") | 353 | 309 |
| Engineers of chips and circuits are hardware | 341 | 266 |
| Lawyers and compliance officers are legal | 291 | 174 |
| IT engineers and administrators are IT support | 288 | 173 |
| Managers of funds, sites and data entry are no engineering managers | 262 | 172 |
| Program and project management is operations | 222 | 119 |
| Accounts payable and the like are finance | 211 | 119 |
| Integration engineers are engineers, not solutions engineers | 163 | 114 |
| An assistant to a chief is no chief | 115 | 71 |
| Marketing titles | 105 | 63 |
| Machine learning titles in any word order | 103 | 62 |
| Implementers | 30 | 14 |
| Data warehouse titles | 29 | 18 |
| Telecommunications and customer service are not marketing | 14 | 11 |
| Product managers of a named product | 11 | 8 |
| Factory infrastructure is not DevOps | 6 | 5 |
| "Security Engineer, GRC Sales" is security | 4 | 3 |
| One name for a city (New York, Washington) | 700 | 481 |
| State and city read where they were hidden | 533 | 289 |
| Of several cities the first one named | 457 | 294 |
| "(Remote)" at the end of a title | 141 | 85 |
| On-site, because a city is now read | 61 | 40 |
| Odd spaces in titles | 73 | 45 |
| Company names (89 names) | 3,239 | 1,895 |

Together: family 4,976 (3,226 open), level 1,155 (704), place 1,691 (1,065), remote or not 202 (125); any of the four 7,836 (4,993). A role can be moved by two rules.

Companies hiring: 1,448 by the old names, 1,446 by the new ones (Rithum and Tenstorrent have two boards each).

### The page

- The first screen says what it is, for whom, from which day and what it costs, at 320, 390 and 1440 px.
- No column is hidden on a phone. The marks of the pay axis ran into each other at 1000 and 1440 px; they stand apart now. Bars of one chart share one scale.
- Lists longer than 10 are folded, and the fold says how many more there are.
- With and without scripts the page is the same, pixel for pixel. The keyboard reaches every link and fold, with a visible frame.
- On paper the bars and marks are printed, and a heading stays with its chart.
- Every link and download answered with 200 on 31 December.

### Bad days (D-033)

`tests/test_day.py` makes these days and reads the page and the README: a missed day, three missed days, a held run, a failed run, a late run, a run released by hand, one provider without an answer, empty lists, half-empty lists, many companies missing or back, a rise and a fall of 10 % and more, the first, second and fourth run, numbers that do not add up, a damaged day file. Each is told in one sentence, and no "new" or "closed" number is shown that nobody can know.

The new tests were run against the code before each repair: every repaired sentence, rule and count has at least one test that fails there.

### The fresh reviewer

A reviewer who had not seen this work made 18 points. What they led to:

- **Bad days:** a held day was called a day without a run, and the current day could be counted as missed before its run was due. Both repaired, with tests.
- **The recount saw changed digits only.** It now also sees a file, row, key, tile or chart that is gone, a bar of another length and a wrong field of a job. Each has a test.
- **Rules:** therapists stood in operations, HVAC technicians in sales, integration engineers with the solutions engineers, a senior architect below a plain one. Repaired.
- **Names:** five more boards. One of our own names had made one company of two (Tempo of San Diego and tempo.xyz); a test now holds that this cannot happen.
- **Texts:** salaries of all roles seen, the scheduler's delay, how to put two monthly files together, companies on the list that are hardly tech companies, names of keys that need care (`docs/data-contracts.md`), pictures with old numbers, printing.

## Open

- **The list is not all tech.** The rule that picked the boards let in Alpaca Health (443 open roles, most of them for therapists), Titan Security Group (112), BASS ABA Therapy (31) and Lume Deodorant (8). 30 companies with 10 or more open roles have under 10 % technical titles, together 1,404 open roles. The page says so; the list is the owner's decision.
- **Pictures and texts that no program renews:** `media/linkedin-hero.mp4`, the picture on steadydata.co and the "About" text on GitHub show older numbers. They are the owner's to change.
- **8 of the 11 wrong places** in the 300: five cities outside the US that no list knows (47, 50, 90, 206, 276), "Milano" (104), "Northern Virginia" (258), and one line with several cities (254). In all, 479 open roles, remote jobs aside, have a place text and no country ("King Abdullah Economic City, 02" 64, "Atwell" 49, "Darien or Chicago, Illinois" 3).
- **Two place texts read worse than one would like:** "SSF, Seattle, NYC, Chicago, Toronto" gives Seattle (1 open role), "Tallahassee, Orlando, Jacksonville, Miami and Tampa" gives Orlando (3 roles, all closed).
- **Titles that say too little:** "SOC Engineer", "Security Specialist". Managers of sales or demand have no manager level. "Mechanical Engineering Technician" and the like stay in other engineering (D-027).
- **Listed twice:** not merged. ATOMS and Otter list 25 of the same ads on two boards, Rithum 14, 2K and 31st Union 13, two Fanatics boards 8, Harry's 6, Alarm.com and OpenEye 6. On one board there are 131 extra ads.
- **Open applications** (about 250 to 300 open roles by the words of the title) count as open roles. The page says so.
- **Company names not judged:** SpaceXSI (board gone since 9 December), Air, Everpure.
- **2,061 of 61,397 open roles** have a publish date later than the day we first saw them.
- **A held or failed day** leaves the page as it was; without scripts only the line with the dates tells it. Publishing the page again on such a day was rejected (D-033).
- **Merging:** `remote-where-1231` and this branch both change `docs/decisions.md` and `src/jobpipe/pipeline.py` in the same place. Both sides have to stay.

## Not checked

- **155 rows of the weekly table by state:** the stored roles give a lower and an upper end, and all 155 lie between them. The place of a role on a past day is not in the public table.
- **Places written in another way than "Austin, TX":** 54,970 of 99,370 jobs. Their country, state and city were read by eye in the 300 and in the lists of moved jobs, not by the second count.
- **25 lines of incident texts** (README and picture): history, not counted again.
- `updated_at` in `status.json` (a clock), `assets/dashboard.png`, `assets/social-preview.png` and the video: no program reads a picture.
- **Sentences without a number** are read by people only.
- **Ad texts are not stored**, so pay, level and remote work read from them could only be judged by whether they are likely.
- **The websites of the companies** were not asked: no requests beyond the daily run.
- **Other browsers:** the page was looked at in Chromium only.
- The daily run with the new code was not started. It was built from the 55 stored days instead.

## Places of remote jobs (D-029, the other branch)

Not touched. 9,218 open roles are remote, 922 of them have a place text without a country. Seen on the way:

- 16 of the 300 (numbers 1, 9, 11, 14, 54, 60, 92, 132, 149, 155, 163, 189, 200, 251, 273, 287) name a place that is one of several, or only where the team sits.
- "San Francisco, CA, New York, NY, Portland, OR, or Remote within Canada or United States" gives New York for 43 open roles, and the same line for the United States alone for 5.
- "Remote - TX" gives no country (7 open roles), and "Remote or Austin, Texas, United States" no state and city (10).
- A line with the word "remote" keeps the old city names: "Remote Washington DC" gives "Washington Dc" (5 open roles), "New York City, NY; ... Remote" gives "New York City" (8). The same cities are "Washington" and "New York" everywhere else.

## The checks of this branch, 31 December 2026

- Test suite: 726 tests, all pass, none skipped.
- Linter, format and types: no finding in 120 and 43 files.
- Page build: all 23 tables from the 55 stored days, 106 of 106 data checks pass; the same on the test data.
- Second count of the page that this build makes: 5,008 agree, 0 differ, 35 fixed, 185 not checked.
- GitHub's checks (tests, commit messages, secrets) are green. The check for known holes in the packages ran there only; here it did not come to an end.
