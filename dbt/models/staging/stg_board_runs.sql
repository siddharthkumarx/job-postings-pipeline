{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key='run_date',
        on_schema_change='append_new_columns',
    )
}}
{#
  One row per board per run: the fetch outcome decides whether an absent posting counts as
  missing. ``answer`` is how the fetch ended, ``status`` whether the answer is believed (D-025):
  when more than a tenth of a provider's boards (5 or more) list less than half of what they
  listed the read before, the provider is at fault, not all those companies. Such a list counts
  as an error, until the board lists half of its old number again. On 46 real days at most 2 %
  of a provider's boards fell like that at once.
#}
with bronze as (
    -- `company` came with D-023: files of earlier days do not have the column
    select null::varchar as company where false
    union all by name
    select * from {{ source('bronze', 'board_runs') }}
),

src as (
    select
        *,
        row_number() over (partition by provider, board, run_date order by fetched_at desc) as dup_rank
    from bronze
    where {{ run_window() }} and {{ not_removed() }}
),

today as (
    select
        md5(provider || '|' || board) as company_id,
        provider,
        board,
        run_date,
        status as answer,
        http_status,
        postings,
        invalid_postings,
        attempts,
        elapsed_s,
        bytes,
        fetched_at,
        nullif(trim(company), '') as company_name
    from src
    where dup_rank = 1
),

answers as (
    select company_id, provider, run_date, answer, postings from today
    {%- if is_incremental() %}
    union all
    select company_id, provider, run_date, coalesce(answer, status), postings
    from (
        select null::varchar as answer where false
        union all by name
        select * from {{ this }}
    )
    where run_date not in (select run_date from today)
    {%- endif %}
),

reads as (
    select
        *,
        lag(postings) over (partition by company_id order by run_date) as listed_before
    from answers
    where answer = 'ok'
),

faults as (
    select provider, run_date
    from reads
    where listed_before > 0
    group by 1, 2
    having count(*) filter (where postings * 2 < listed_before) >= 5
        and count(*) filter (where postings * 2 < listed_before) > 0.1 * count(*)
),

fell as (
    select r.company_id, r.run_date as since, r.listed_before
    from reads as r
    inner join faults as f on f.provider = r.provider and f.run_date = r.run_date
    where r.postings * 2 < r.listed_before
),

doubted as (
    select
        f.company_id, f.since,
        coalesce(min(r.run_date), date '9999-12-31') as believed_again
    from fell as f
    left join reads as r
        on r.company_id = f.company_id and r.run_date > f.since
        and r.postings * 2 >= f.listed_before
    group by 1, 2
)

select
    t.company_id,
    t.provider,
    t.board,
    t.run_date,
    case
        when t.answer = 'ok' and exists (
            select 1 from doubted as d
            where d.company_id = t.company_id
                and t.run_date >= d.since and t.run_date < d.believed_again
        ) then 'error'
        else t.answer
    end as status,
    t.answer,
    t.http_status,
    t.postings,
    t.invalid_postings,
    t.attempts,
    t.elapsed_s,
    t.bytes,
    t.fetched_at,
    t.company_name
from today as t
