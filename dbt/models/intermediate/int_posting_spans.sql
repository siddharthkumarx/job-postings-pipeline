{#
  Every period a posting was open (docs/decisions.md D-011, D-023): opened on its first
  listing, ended when it was missing from 2 successful fetches of its board in a row.
  closed_on is the first of those two, close_confirmed_on the second (the run that counts the
  closing); both are null while the period lasts. A posting that comes back after that opens
  a new period. What was open on any past day is read from here, so a later comeback never
  changes the number of an earlier day.
#}
with ok as (
    select
        company_id, run_date,
        row_number() over (partition by company_id order by run_date) as n
    from {{ ref('stg_board_runs') }}
    where status = 'ok'
),

listed as (
    select
        d.posting_key, d.company_id, d.run_date, o.n,
        o.n - lag(o.n) over (partition by d.posting_key order by d.run_date) > 2 as starts_again
    from {{ ref('int_role_days') }} as d
    inner join ok as o on o.company_id = d.company_id and o.run_date = d.run_date
),

numbered as (
    select
        *,
        1 + sum(cast(coalesce(starts_again, false) as integer)) over (
            partition by posting_key order by run_date rows unbounded preceding
        ) as span_number
    from listed
),

spans as (
    select
        posting_key,
        span_number,
        any_value(company_id) as company_id,
        min(run_date) as opened_on,
        max(run_date) as last_listed,
        max(n) as last_n,
        count(*) as runs_listed
    from numbered
    group by 1, 2
)

select
    s.posting_key,
    cast(s.span_number as integer) as span_number,
    s.company_id,
    s.opened_on,
    s.last_listed,
    case when second.run_date is not null then first.run_date end as closed_on,
    second.run_date as close_confirmed_on,
    s.runs_listed
from spans as s
left join ok as first on first.company_id = s.company_id and first.n = s.last_n + 1
left join ok as second on second.company_id = s.company_id and second.n = s.last_n + 2
