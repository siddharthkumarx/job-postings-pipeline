{% macro annual_factor(period) -%}
    case {{ period }}
        when 'year' then 1 when 'month' then 12 when 'week' then 52
        when 'day' then 260 when 'hour' then 2080
    end
{%- endmacro %}

{% macro employment_type(col) -%}
    case
        when {{ col }} is null then 'unknown'
        when regexp_matches(lower({{ col }}), 'intern') then 'intern'
        when regexp_matches(lower({{ col }}), 'part') then 'part_time'
        when regexp_matches(lower({{ col }}), 'contract|freelance|consult') then 'contract'
        when regexp_matches(lower({{ col }}), 'temp|seasonal|fixed') then 'temporary'
        when regexp_matches(lower({{ col }}), 'full|perm|regular|salaried') then 'full_time'
        else 'unknown'
    end
{%- endmacro %}

{% macro workplace_type(col) -%}
    case
        when {{ col }} is null then null
        when regexp_matches(lower({{ col }}), 'hybrid') then 'hybrid'
        when regexp_matches(lower({{ col }}), 'remote') then 'remote'
        when regexp_matches(lower({{ col }}), 'on-?site|office|in[- ]person') then 'onsite'
    end
{%- endmacro %}

{# The words of a title that name the work: level words and the plain job words left out. #}
{% macro title_words(col) -%}
    list_filter(
        regexp_extract_all(lower({{ col }}), '\p{L}+'),
        lambda x: x not in (
            'senior', 'sr', 'junior', 'jr', 'staff', 'principal', 'lead', 'head', 'of', 'the', 'and',
            'a', 'for', 'to', 'in', 'i', 'ii', 'iii', 'iv', 'vp', 'director', 'manager', 'intern',
            'associate', 'engineer', 'engineering', 'analyst', 'specialist'
        )
    )
{%- endmacro %}

{#
  A title in plain spaces. \s knows only the ASCII ones, and boards also write no-break and
  thin spaces: such a title met no rule that holds a space. Signs without a width go (D-030).
#}
{% macro clean_title(col) -%}
trim(regexp_replace(
    regexp_replace({{ col }}, '[\x{00AD}\x{200B}-\x{200F}\x{2060}\x{FEFF}]', '', 'g'),
    '[\s\x{00A0}\x{1680}\x{2000}-\x{200A}\x{2028}\x{2029}\x{202F}\x{205F}\x{3000}]+', ' ', 'g'
))
{%- endmacro %}

{#
  The title says that the work is remote: "(Remote)", "(Remote, USA)", "... - Remote",
  "... REMOTE" at the end. "Remote Sensing", "Remote Vehicle Assistance", "Remote-Eligible"
  and "Hybrid-Remote" do not say so (D-030).
#}
{% macro title_remote(col) -%}
case
    when regexp_matches({{ col }}, '(?i)\([^()]*\bremote\b[^()]*\)|(\s[-–—]|,) ?(us |uk )?remote\s*($|\()|\bremote$')
        and not regexp_matches(
            {{ col }},
            '(?i)hybrid|on-?site|remote[- ]eligible|remote (pilot|sensing|vehicle|handling)|\bor \w+ remote'
        )
        then 'remote'
end
{%- endmacro %}
