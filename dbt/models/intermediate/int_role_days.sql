{{ config(materialized='view') }}
-- int_postings_daily with the key of the job in place of the key of the provider's id (D-023).
select d.* replace (coalesce(k.posting_key, d.posting_key) as posting_key)
from {{ ref('int_postings_daily') }} as d
left join {{ ref('int_posting_keys') }} as k
    on k.id_key = d.posting_key and d.run_date between k.valid_from and k.valid_to
