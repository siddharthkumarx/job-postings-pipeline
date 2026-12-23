-- Weekly open / new / closed roles by company, role family and location.
with last_run as (
    select week_start, max(run_date) as last_run
    from {{ ref('int_run_calendar') }}
    group by 1
),

-- Open on the last run of the week, as that run saw it: listed, missing once, or on a board
-- not read that day (D-020); closed later or reopened later makes no difference.
open_then as (
    select lr.week_start, lr.last_run, s.posting_key, s.opened_on
    from last_run as lr
    inner join {{ ref('int_posting_spans') }} as s
        on s.opened_on <= lr.last_run
        and (s.close_confirmed_on is null or s.close_confirmed_on > lr.last_run)
    left join {{ ref('int_board_gone') }} as g
        on g.company_id = s.company_id and g.gone_on <= lr.last_run
        and (g.back_on is null or g.back_on > lr.last_run)
    where g.company_id is null
),

listed_then as (
    select o.week_start, o.last_run, d.*
    from open_then as o
    inner join {{ ref('int_role_days') }} as d
        on d.posting_key = o.posting_key and d.run_date = o.last_run
),

not_listed_then as (
    select o.week_start, max_by(d, d.run_date) as d
    from open_then as o
    inner join {{ ref('int_role_days') }} as d
        on d.posting_key = o.posting_key and d.run_date between o.opened_on and o.last_run
    where not exists (
        select 1 from listed_then as l
        where l.posting_key = o.posting_key and l.week_start = o.week_start
    )
    group by o.week_start, o.posting_key
),

open_rows as (
    select week_start, company_id, role_family, country_code, state_code from listed_then
    union all
    select week_start, d.company_id, d.role_family, d.country_code, d.state_code
    from not_listed_then
),

open_roles as (
    select
        week_start,
        company_id,
        role_family,
        coalesce(country_code, '') as country_code,
        coalesce(state_code, '') as state_code,
        count(*) as open_roles
    from open_rows
    group by all
),

new_roles as (
    select
        date_trunc('week', first_seen)::date as week_start,
        company_id,
        role_family,
        coalesce(country_code, '') as country_code,
        coalesce(state_code, '') as state_code,
        count(*) filter (where not left_censored) as new_roles
    from {{ ref('fct_job_postings') }}
    group by all
),

closed_roles as (
    select
        date_trunc('week', closed_on)::date as week_start,
        company_id,
        role_family,
        coalesce(country_code, '') as country_code,
        coalesce(state_code, '') as state_code,
        count(*) as closed_roles
    from {{ ref('fct_job_postings') }}
    where closed_on is not null
    group by all
),

keys as (
    select week_start, company_id, role_family, country_code, state_code from open_roles
    union
    select week_start, company_id, role_family, country_code, state_code from new_roles
    union
    select week_start, company_id, role_family, country_code, state_code from closed_roles
)

select
    k.week_start,
    k.company_id,
    k.role_family,
    k.country_code,
    k.state_code,
    cast(coalesce(o.open_roles, 0) as integer) as open_roles,
    cast(coalesce(n.new_roles, 0) as integer) as new_roles,
    cast(coalesce(c.closed_roles, 0) as integer) as closed_roles
from keys as k
left join open_roles as o using (week_start, company_id, role_family, country_code, state_code)
left join new_roles as n using (week_start, company_id, role_family, country_code, state_code)
left join closed_roles as c using (week_start, company_id, role_family, country_code, state_code)
where k.week_start in (select week_start from last_run)
