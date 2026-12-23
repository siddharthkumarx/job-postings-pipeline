{#
  Posting lifecycle (docs/decisions.md D-011, D-023), one row per posting: first/last seen, the
  closing of its last open period, reopen count, days open, left censoring (already open on the
  board's first successful fetch). Every "closed in this run" count uses close_confirmed_on.
  A posting on a board that is gone is not open and not closed: nobody saw it close.
#}
with latest as (
    select max(run_date) as latest_run from {{ ref('int_run_calendar') }}
),

board_first as (
    select company_id, min(run_date) as first_ok_run
    from {{ ref('stg_board_runs') }}
    where status = 'ok'
    group by 1
),

gone_now as (
    select company_id, min(gone_on) as gone_on
    from {{ ref('int_board_gone') }}
    where back_on is null
    group by 1
),

postings as (
    select
        posting_key,
        any_value(company_id) as company_id,
        min(opened_on) as first_seen,
        max(last_listed) as last_seen,
        cast(sum(runs_listed) as bigint) as runs_listed,
        arg_max(struct_pack(a := closed_on, b := close_confirmed_on), span_number) as closing,
        max(span_number) - 1 as reopened_count
    from {{ ref('int_posting_spans') }}
    group by 1
)

select
    p.posting_key,
    p.company_id,
    p.first_seen,
    p.last_seen,
    p.runs_listed,
    p.closing.a as closed_on,
    p.closing.b as close_confirmed_on,
    case when p.closing.a is null then g.gone_on end as board_gone_on,
    p.closing.a is null and g.gone_on is null as is_open,
    case
        when p.closing.a is null and g.gone_on is null
            then datediff('day', p.first_seen, l.latest_run) + 1
        else datediff('day', p.first_seen, p.last_seen) + 1
    end as days_open,
    p.first_seen <= bf.first_ok_run as left_censored,
    p.reopened_count
from postings as p
cross join latest as l
left join board_first as bf on bf.company_id = p.company_id
left join gone_now as g on g.company_id = p.company_id
