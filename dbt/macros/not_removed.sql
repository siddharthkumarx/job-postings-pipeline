{# Companies that asked to leave (seeds/removed.csv, passed in by jobpipe.warehouse): none of
   their rows, of any day, may reach a table. #}
{% macro not_removed() -%}
    {%- set gone = var('removed', []) -%}
    true
    {%- if gone %} and lower(trim(provider)) || '|' || lower(trim(board)) not in (
        {%- for b in gone %}'{{ b | replace("'", "''") }}'{% if not loop.last %}, {% endif %}{% endfor -%}
    ){% endif -%}
{%- endmacro %}
