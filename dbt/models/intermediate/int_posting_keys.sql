{#
  Which job a provider's id stood for, where the id alone does not say it (D-023). Only the
  exceptions are listed: id_key (md5 of provider, board and posting id), the run dates, and
  the posting_key the job is kept under.

  1. An id used again. The same id shows another job when the title, the text and the role
     family changed, the publish date is newer (or the first job had none that can be true),
     and the two titles share no word that names the work (or the place changed as well). An
     edited title is still the same job.
  2. A job with a new id. When an id is gone and, on the first or second successful fetch
     without it, the same board lists a new id with the same title, place and text, the job
     goes on under its first key: nothing was closed and nothing is new.
#}
with days as (
    select
        posting_key as id_key, company_id, run_date, title, role_family,
        coalesce(location_raw, '') as place, description_sha256, published_at
    from {{ ref('int_postings_daily') }}
),

retitled as (
    select id_key from days group by 1 having count(distinct title) > 1
),

steps as (
    select
        d.*,
        lag(title) over w as prev_title,
        d.role_family <> lag(d.role_family) over w
        and d.description_sha256 <> lag(d.description_sha256) over w
        and d.published_at is not null
        and coalesce(d.published_at > lag(d.published_at) over w, true) as looks_new,
        d.place <> lag(d.place) over w as other_place
    from days as d
    semi join retitled as r on r.id_key = d.id_key
    window w as (partition by d.id_key order by d.run_date)
),

uses as (
    select
        id_key, run_date,
        sum(cast(looks_new and (
            other_place or len(list_intersect(
                {{ title_words('title') }}, {{ title_words('prev_title') }}
            )) = 0
        ) as integer)) over (
            partition by id_key order by run_date rows unbounded preceding
        ) as use_no
    from steps
),

jobs as (
    select
        d.id_key,
        coalesce(u.use_no, 0) as use_no,
        any_value(d.company_id) as company_id,
        min(d.run_date) as first_day,
        max(d.run_date) as last_day,
        {%- for c in ['title', 'place', 'description_sha256'] %}
        arg_min({{ c }}, d.run_date) as first_{{ c }},
        arg_max({{ c }}, d.run_date) as last_{{ c }}{{ ',' if not loop.last }}
        {%- endfor %}
    from days as d
    left join uses as u on u.id_key = d.id_key and u.run_date = d.run_date
    group by 1, 2
),

keyed as (
    select
        *,
        case when use_no is null or use_no = 0 then id_key
            else md5(id_key || '|' || cast(use_no + 1 as varchar)) end as own_key
    from jobs
),

ok as (
    select
        company_id, run_date,
        row_number() over (partition by company_id order by run_date) as n
    from {{ ref('stg_board_runs') }}
    where status = 'ok'
),

vanished as (
    select
        k.own_key, k.company_id, k.last_title as title, k.last_place as place,
        k.last_description_sha256 as text_hash, o.n,
        row_number() over (
            partition by k.company_id, k.last_title, k.last_place, k.last_description_sha256, o.n
            order by k.id_key
        ) as twin
    from keyed as k
    inner join ok as o on o.company_id = k.company_id and o.run_date = k.last_day
    where k.last_description_sha256 is not null
),

appeared as (
    select
        k.own_key, k.company_id, k.first_title as title, k.first_place as place,
        k.first_description_sha256 as text_hash, o.n,
        row_number() over (
            partition by k.company_id, k.first_title, k.first_place, k.first_description_sha256, o.n
            order by k.id_key
        ) as twin
    from keyed as k
    inner join ok as o on o.company_id = k.company_id and o.run_date = k.first_day
    where k.first_description_sha256 is not null and o.n > 1
),

pairs as (
    select a.own_key as later, v.own_key as earlier, a.n - v.n as gap
    from appeared as a
    inner join vanished as v
        on v.company_id = a.company_id and v.title = a.title and v.place = a.place
        and v.text_hash = a.text_hash and v.twin = a.twin and a.n - v.n in (1, 2)
    qualify row_number() over (partition by a.own_key order by a.n - v.n) = 1
),

links as (
    select later, earlier
    from pairs
    qualify row_number() over (partition by earlier order by gap) = 1
),

chain as (
    with recursive walk as (
        select l.later as own_key, l.earlier as root, 1 as steps from links as l
        union all
        select w.own_key, l.earlier as root, w.steps + 1
        from walk as w
        inner join links as l on l.later = w.root
        where w.steps < 1000
    )
    select own_key, arg_max(root, steps) as root from walk group by 1
)

select
    k.id_key,
    k.first_day as valid_from,
    k.last_day as valid_to,
    coalesce(c.root, k.own_key) as posting_key,
    k.use_no > 0 as id_used_again,
    c.root is not null as id_replaced
from keyed as k
left join chain as c on c.own_key = k.own_key
where k.use_no > 0 or c.root is not null
