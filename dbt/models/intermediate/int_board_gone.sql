{#
  Boards that no longer exist, as intervals (docs/decisions.md D-023). A board is gone from
  the first run at least 7 days after it first answered "not found" (404), when it has said so
  at least twice and was not read OK in between; it is back on its next successful fetch.
  A board that left the tracked list is gone from the next run on. Timeouts, blocks and server
  errors never make a board gone, and neither does a provider that answers "not found" for
  half of its boards or more: that is a fault of the provider.
#}
with runs as (
    select
        company_id, provider, run_date, status,
        count(*) filter (where status = 'ok')
            over (partition by company_id order by run_date) as ok_no
    from {{ ref('stg_board_runs') }}
),

providers as (
    select provider, run_date, avg(cast(status = 'not_found' as integer)) as share_not_found
    from runs
    group by 1, 2
),

counted as (
    select
        company_id, provider, run_date, ok_no,
        min(run_date) filter (where status = 'not_found')
            over (partition by company_id, ok_no) as missing_since,
        count(*) filter (where status = 'not_found')
            over (partition by company_id, ok_no order by run_date) as times_not_found
    from runs
),

not_found as (
    select c.company_id, c.ok_no, min(c.run_date) as gone_on
    from counted as c
    inner join providers as p on p.provider = c.provider and p.run_date = c.run_date
    where c.times_not_found >= 2
        and c.run_date >= c.missing_since + interval 7 day
        and p.share_not_found < 0.5
    group by 1, 2
),

next_ok as (
    select company_id, ok_no - 1 as ok_no, min(run_date) as back_on
    from runs
    where status = 'ok'
    group by 1, 2
),

untracked as (
    select r.company_id, max(r.run_date) as last_run
    from runs as r
    left join {{ ref('stg_tracked_boards') }} as t on t.company_id = r.company_id
    where t.company_id is null
    group by 1
),

intervals as (
    select n.company_id, n.gone_on, b.back_on, 'not_found' as reason
    from not_found as n
    left join next_ok as b on b.company_id = n.company_id and b.ok_no = n.ok_no
),

left_list as (
    select u.company_id, min(c.run_date) as gone_on, null::date as back_on, 'untracked' as reason
    from untracked as u
    inner join {{ ref('int_run_calendar') }} as c on c.run_date > u.last_run
    where u.company_id not in (select company_id from intervals where back_on is null)
    group by 1
)

select * from intervals
union all
select * from left_list
