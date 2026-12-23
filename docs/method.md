# How the data is collected and checked

The full rules behind the short list in the [README](../README.md#why-you-can-trust-this-data).
The numbers of the latest run are in the README, on the [live dashboard](https://jobs.steadydata.co/)
and in [`public/status.json`](../public/status.json).

## The steps

1. **Collect.** Once a day, the pipeline reads the public job board of every tracked company on Greenhouse, Ashby and Lever.
2. **Check.** Every job is cleaned and tested. Titles become role types (such as "data engineer"), locations become city and state, and salaries become yearly US dollars.
3. **Store.** Each day's raw data is kept, so history (when a job opened, when it closed, when its salary changed) can always be rebuilt.
4. **Deliver.** The clean table, the dashboard and a monthly download are refreshed.

## The checks

- **Second source.** Every run re-reads random jobs one by one from a second official address at the job board and compares the title and location. The count and the result are in the README.
- **Doubtful values.** A salary far outside any normal yearly pay once converted is left empty instead of published, and a malformed job ad is set aside. A "$" alone stays empty for a job in a country that has its own dollar or peso, because the ad does not say which one it means. If a whole run looks wrong, it is not published at all and yesterday's data stays up until it is fixed.
- **Missing boards.** A board that could not be read keeps its open jobs until it is read again. A job only counts as closed after it is missing on two days in a row, so one bad day cannot wipe out real openings. The same holds for an answer that cannot be true, such as a list shorter than its own total, or the lists of many companies cut by more than half on the same day: their jobs stay as they were.
- **Pace.** One request per company per day plus the spot checks, a short pause between requests, no logins, and only the official public job-board feeds that the companies use for their own career pages.
- **Delivery record.** Missed or held days are counted in public, in the README badges and the [run log](../public/runs.jsonl).

## Delivery formats

This project publishes CSV summaries and a monthly Parquet file (a compact file format that data tools read quickly). A custom feed is delivered daily or weekly as Excel, CSV, JSON or Google Sheets.
