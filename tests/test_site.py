import json
import re
from datetime import date
from pathlib import Path

import pytest

from jobpipe.site import build

# Light system v1 (D-018): every text colour on every surface it is used on.
PAGE, ALT, CARD, SOFT = "#FFFFFF", "#F3F8F7", "#FFFFFF", "#E3F3F0"
TEXTS = {"ink": "#0B1416", "body": "#3D4B49", "muted": "#5F716E", "accent": "#0B7468",
         "accent_hover": "#095E55"}  # fmt: skip


def _lum(hex_: str) -> float:
    rgb = [int(hex_[i : i + 2], 16) / 255 for i in (1, 3, 5)]
    lin = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in rgb]
    return 0.2126 * lin[0] + 0.7152 * lin[1] + 0.0722 * lin[2]


def contrast(a: str, b: str) -> float:
    la, lb = sorted((_lum(a), _lum(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


@pytest.mark.parametrize("surface", [PAGE, ALT, CARD])
@pytest.mark.parametrize("name", list(TEXTS))
def test_text_contrast_at_least_4_5(name: str, surface: str) -> None:
    assert contrast(TEXTS[name], surface) >= 4.5


def test_soft_surfaces_and_button_contrast() -> None:
    assert contrast("#0B1416", SOFT) >= 4.5  # status pill and CTA text
    assert contrast("#FFFFFF", "#0B7468") >= 4.5  # button
    assert contrast("#FFFFFF", "#095E55") >= 4.5  # button hover
    assert contrast("#0B1416", "#FBF1E1") >= 4.5  # "data role" tag


def test_css_uses_the_light_palette() -> None:
    css = (build.ASSETS / "site.css").read_text()
    for token in ("#FFFFFF", "#F3F8F7", "#E2EAE8", "#0B1416", "#3D4B49", "#5F716E", "#0B7468",
                  "#095E55", "#E3F3F0", "#0E8A7D", "#D98E14", "Plus Jakarta Sans"):  # fmt: skip
        assert token in css
    assert "Instrument Sans" not in css and "#0F1C1E" not in css


def _data() -> dict[str, object]:
    d = date(2026, 11, 4)
    return {
        "latest": d,
        "kpi": (1493, 60000, 0.82, 4000, 0.55, 0.2),
        "tracked": 1500,
        "daily": [(d, 60000)],
        "flows": [(d, 0, 0)],
        "families": [("software_engineer", 20000), ("data_engineer", 1500)],
        "taxonomy": "2026-12-29",
        "providers": [("greenhouse", 900, 40000), ("lever", 300, 10000), ("ashby", 300, 10000)],
        "data_by_family": [("data_engineer", 1500, 180000.0, 0.3)],
        "data_daily": [(d, "data_engineer", 1500)],
        "data_seniority": [("senior", 800)],
        "data_states": [("CA", 400)],
        "salary": [("data_engineer", 150000.0, 180000.0, 210000.0, 700)],
        "salary_seniority": [("senior", 160000.0, 190000.0, 220000.0, 3000)],
        "days_bands": [("0-7", 0, 0.0, None)],
        "age_bands": [("0-7", 100), ("8-14", 50)],
        "age_median": 21,
        "companies": [("Acme <script>", "greenhouse", 10, 9)],
    }


def test_render_has_no_external_scripts_and_escapes() -> None:
    html = build.render(_data(), {"days_running": 3, "missed_runs": 0, "first_run": "2026-11-02"})
    # one small script of our own reads the reader's clock (D-033); nothing is loaded for it
    assert re.findall(r"<script[^>]*>", html.replace("&lt;script", "")) == ["<script>"]
    external = re.findall(r'(?:src|href)="(https?://[^"]+)"', html)
    assert set(external) == {
        "https://github.com/siddharthkumarx/job-postings-pipeline",
        "https://github.com/siddharthkumarx/job-postings-pipeline/releases",
        "https://github.com/siddharthkumarx/job-postings-pipeline/tree/main/public/summary",
        "https://github.com/siddharthkumarx/job-postings-pipeline#data-dictionary",
        "https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/public/runs.jsonl",
        "https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/public/status.json",
        "https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/docs/sources.md",
        "https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/LICENSE",
        "https://github.com/siddharthkumarx/job-postings-pipeline/blob/main/LICENSE-DATA.md",
        "https://steadydata.co",
        "https://steadydata.co/contact/",
        "https://jobs.steadydata.co/",  # canonical
    }
    assert "Built by SteadyData" in html and "Get a free sample" in html
    assert "Built and maintained by Siddharth Kumar, Founder of SteadyData" in html
    assert "hello@steadydata.co" in html and "hello@" + "siddharthkumar.com" not in html
    assert "<!--" not in html
    assert 'lang="en"' in html and 'name="viewport"' in html and 'name="description"' in html
    assert "Acme &lt;script&gt;" in html


def test_words_and_numbers_stand_apart_without_the_layout() -> None:
    """Search engines and assistants read the text alone: no "Software engineer6,548"."""
    data = _data() | {"daily": [(date(2026, 11, 4), 60000), (date(2026, 11, 5), 61000)]}
    html = build.render(data, {"days_running": 3, "missed_runs": 0, "first_run": "2026-11-02"})
    body = html[html.index("<main") :]
    block = (
        r"</?(?:li|p|ul|h\d|div|section|figure|figcaption|table|tr|t[dh]|svg|title|text)\b[^>]*>"
    )
    text = re.sub(r"[ ]+", " ", re.sub(r"<[^>]+>", "", re.sub(block, "\n", body)))
    glued = re.findall(r"[a-z]{2}\)?[$\d][\d,.]+\S*|\d[A-Z][a-z]+", text)
    assert glued == []
    assert "Software engineer 20,000" in text and "Data engineer $180k 700 roles" in text


def test_head_has_icon_set_and_link_preview() -> None:
    html = build.render(_data(), {"days_running": 3})
    assert '<link rel="icon" href="assets/favicon.ico" sizes="32x32">' in html
    assert '<link rel="manifest" href="assets/site.webmanifest">' in html
    assert 'stop-color="#5FE8D6"' in html  # the SteadyData mark in the top bar
    assert "data:image/svg+xml" not in html
    url = "https://jobs.steadydata.co/"
    assert f'<meta property="og:image" content="{url}assets/og.png">' in html
    for name in ("favicon.ico", "icon.svg", "apple-touch-icon.png", "site.webmanifest", "og.png"):
        assert (build.ASSETS / name).exists()


def test_pages_artifact_works_under_the_project_path(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Dry run of what the daily workflow uploads to GitHub Pages (PAGES_ENABLED=true).

    `stage_outputs` builds `site/` exactly as a published run does (dashboard plus dbt docs).
    Pages serves it under /job-postings-pipeline/, so every local link must be relative and
    point at a file inside the artifact.
    """
    from jobpipe import pipeline

    monkeypatch.delenv("HF_TOKEN", raising=False)
    paths = pipeline.Paths(
        data_dir=tmp_path / "data", public_dir=tmp_path / "public", site_dir=tmp_path / "site",
        seeds_dir=tmp_path / "seeds", duckdb=tmp_path / "data" / "warehouse.duckdb",
    )  # fmt: skip
    assert pipeline.offline_build(paths).success
    notes: list[str] = []
    staged = pipeline.stage_outputs(paths, [date(2026, 11, 1)], notes)
    assert "dbt docs generation failed" not in notes, notes
    assert not paths.site_dir.exists() and not paths.public_dir.exists()  # nothing public yet

    site = staged.paths.site_dir
    assert (site / "index.html").is_file() and (site / ".nojekyll").is_file()
    assert (site / "dbt-docs" / "index.html").is_file()
    refs: list[tuple[Path, str]] = []
    html = (site / "index.html").read_text(encoding="utf-8")
    refs += [(site, r) for r in re.findall(r'(?:src|href)="([^"]+)"', html)]
    css = (site / "assets" / "site.css").read_text(encoding="utf-8")
    refs += [(site / "assets", r) for r in re.findall(r'url\("?([^")]+)"?\)', css)]
    manifest = json.loads((site / "assets" / "site.webmanifest").read_text(encoding="utf-8"))
    refs += [(site / "assets", i["src"]) for i in manifest["icons"]]
    local = [(base, r) for base, r in refs if not re.match(r"(https?:|mailto:|#|data:)", r)]
    assert len(local) >= 10, local
    for base, ref in local:
        assert not ref.startswith("/"), f"root-relative link breaks under the project path: {ref}"
        target = (base / ref.split("#")[0]).resolve()
        assert target.is_file() and target.is_relative_to(site.resolve()), ref
    assert not [p for p in site.rglob("*") if p.is_symlink()]  # upload-pages-artifact refuses


def words(html: str) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", html[html.index("<body>") :]).split())


def test_headline_counts_the_companies_that_have_an_open_role() -> None:
    """1,500 job boards were on the list, 35 of them gone, two companies with two boards each:
    "every open job at 1,500 US tech companies" was none of these (D-032)."""
    opened = {"open_roles": 60000, "listed_today": 59900, "missing_once": 60,
              "on_unread_boards": 40, "boards": 1500, "boards_read": 1461, "boards_unread": 39,
              "boards_gone": 35, "companies_hiring": 1446}  # fmt: skip
    kpi = (1461, 60000, 0.82, 4000, 0.55, 0.2)
    html = build.render(_data() | {"open": opened, "kpi": kpi}, {"companies_tracked": 1500})
    text = words(html)
    assert "Every open job at 1,446 US tech companies" in text
    assert html.count("Every open job at 1,446 US tech companies") == 4  # and in the head
    assert "Companies hiring 1,446 1,461 of 1,465 job boards read" in text
    assert "35 of the 1,500 job boards on the list no longer exist" in text
    # the roles of a board that is gone have left the count: 40 roles on 4 boards, not on 39
    assert "+ 40 on 4 boards not read." in text
    assert "1,500 US tech companies" not in html


def test_a_half_is_rounded_up_everywhere() -> None:
    """$182,500 stood on the page as $182k and $183,500 as $184k: Python rounds to even."""
    from jobpipe.site import charts
    from jobpipe.visuals import base

    for usd in (charts.fmt_usd, base.fmt_usd_k):
        assert [usd(v) for v in (182500.0, 183500.0, 182499.0)] == ["$183k", "$184k", "$182k"]
    assert [charts.fmt_int(v) for v in (20.5, 21.5, 0.5)] == ["21", "22", "1"]
    assert [charts.fmt_pct(v) for v in (0.125, 0.145, 0.285)] == ["13%", "15%", "29%"]


def test_a_page_that_stays_does_not_say_today() -> None:
    text = words(build.render(_data(), {"days_running": 3, "last_status": "published"}))
    assert not re.findall(r"(?i)\b(?:today|yesterday|tomorrow|latest run)\b", text)
    assert "Open data roles on 4 November 2026" in text


def test_no_column_is_hidden_and_every_bar_has_the_same_scale() -> None:
    css = (build.ASSETS / "site.css").read_text()
    screen, _, paper = css.partition("@media print")
    assert "display: none" not in screen
    # on paper only what can be clicked is left out, no column and no number
    assert re.findall(r"([^{}]+){ display: none; }", paper) == [
        "\n  nav.sections, .actions, .skip "
    ]
    html = build.render(_data(), {})
    (room,) = set(re.findall(r"--value:(\d+)ch", html.split("Open roles by job-board provider")[0]
                             .rsplit("<figure", 1)[1]))  # fmt: skip
    assert int(room) >= len("40,000 · 900 companies"), "the longest value of the chart fits"


def test_long_lists_are_folded_and_say_how_much_they_hold() -> None:
    families = [(f"family_{n:02d}", 100 - n) for n in range(24)]
    pay = [(f"family_{n:02d}", 1.0, 2.0, 3.0, 20) for n in range(24)]
    companies = [(f"Company {n:02d}", "ashby", 100 - n, 1) for n in range(25)]
    html = build.render(_data() | {"families": families, "salary": pay, "companies": companies}, {})
    assert "Show 14 more role families" in html and "Show 14 more roles" in html
    assert "Show 15 more companies" in html
    in_sight = re.sub(r"<details.*?</details>", "", html, flags=re.S)
    for items in re.findall(r'<ul class="hbars.*?</ul>|<tbody>.*?</tbody>', in_sight, flags=re.S):
        assert len(re.findall(r"<li>|<tr>", items)) <= 12
    # folded, not dropped
    assert all(f"Company {n:02d}" in html and f"family_{n:02d}" in html for n in range(24))


def test_the_page_says_where_a_level_comes_from() -> None:
    """Of the 61,416 open roles of 2026-12-31, 16,045 had their level from the ad text and 11,650
    had none; the page said that every level comes from the title."""
    text = words(build.render(_data(), {}))
    assert "The level comes from the title." not in text
    assert text.count("or else from the years of experience that the ad asks for") == 2


def test_short_forms_are_written_out() -> None:
    text = words(build.render(_data(), {}))
    for short in ("DE ·", "MLE", " cos", "p25", "p75", "n="):
        assert short not in text, short
    assert "data, analytics and ML engineers, data analysts" in text


def test_only_files_that_are_there_are_linked(tmp_path: Path) -> None:
    def links(files: dict[str, object]) -> list[str]:
        html = build.render(_data(), {}, None, files)
        found = re.findall(r'href="([^"]+)"', html)
        return [x for x in found if not re.match(r"https?:|#|mailto:|assets/", x)]

    assert links(build._files(tmp_path)) == []
    (tmp_path / "data").mkdir()
    (tmp_path / "dbt-docs").mkdir()
    (tmp_path / "dbt-docs" / "index.html").write_text("x")
    index = {
        "files": [{"name": f"job_postings_2026-{m}.parquet", "size": 5_778_267} for m in (12, 11)]
    }
    (tmp_path / "data" / "index.json").write_text(json.dumps(index))
    (tmp_path / "data" / "job_postings_2026-12.parquet").write_bytes(b"x")  # November is missing
    assert links(build._files(tmp_path)) == [
        "data/job_postings_2026-12.parquet", "dbt-docs/index.html",
    ]  # fmt: skip
    assert "(Parquet, 5.8 MB)" in build.render(_data(), {}, None, build._files(tmp_path))
