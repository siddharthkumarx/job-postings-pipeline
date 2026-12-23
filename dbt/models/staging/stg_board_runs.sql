{{
    config(
        materialized='incremental',
        incremental_strategy='delete+insert',
        unique_key='run_date',
        on_schema_change='append_new_columns',
    )
}}
-- One row per board per run: the fetch outcome decides whether an absent posting counts as missing.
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
    where {{ run_window() }}
)

select
    md5(provider || '|' || board) as company_id,
    provider,
    board,
    run_date,
    status,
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
