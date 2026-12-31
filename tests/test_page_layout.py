"""The page in a browser at 320, 390 and 1440 px, with and without scripts: nothing is cut, no
column is out of sight, the marks of an axis stand apart, and the keyboard reaches every link.

Needs Playwright's Chromium, as `tests/test_visual_frames.py` does.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import pytest

from jobpipe.site import build
from tests.test_site import _data
from tests.test_visual_frames import _browser

playwright = pytest.importorskip("playwright.sync_api")

LAYOUT_JS = """
() => {
  document.querySelectorAll('details').forEach(d => d.open = true);
  const box = e => e.getBoundingClientRect();
  const name = e => (e.textContent || e.className).trim().slice(0, 40);
  const seen = [...document.querySelectorAll('main *, header *, footer *, nav *')]
    .filter(e => box(e).width > 0 && !e.closest('svg') && !e.closest('.skip'));
  const ticks = [];
  document.querySelectorAll('.range-ticks').forEach(axis => {
    const all = [...axis.children].map(box);
    all.slice(1).forEach((b, i) => { if (b.left < all[i].right + 4) ticks.push(i); });
  });
  const scales = [...document.querySelectorAll('figure')].map(f => new Set(
    [...f.querySelectorAll('.bar-track, .range-track')].map(t => Math.round(box(t).width))).size);
  return {
    page: document.documentElement.scrollWidth - innerWidth,
    wide: seen.filter(e => box(e).right > innerWidth + 1 || box(e).left < -1).map(name),
    tables: document.querySelectorAll('table').length,
    hidden: [...document.querySelectorAll('th, td')].filter(e => box(e).width < 8).map(name),
    ticks, scales: scales.filter(n => n > 1),
  };
}
"""


@pytest.fixture(scope="module")
def page_file(tmp_path_factory: pytest.TempPathFactory) -> Path:
    out = tmp_path_factory.mktemp("page")
    families = [(f"engineering family {n:02d}", 100 * n + 1) for n in range(24, 0, -1)]
    pay = [(f"engineering family {n:02d}", 70e3 + 9e3 * n, 90e3 + 9e3 * n, 120e3 + 9e3 * n,
            1000 * n + 20) for n in range(24)]  # fmt: skip
    names = [f"Company {n:02d} Federal Services and Laboratories" for n in range(25)]
    companies = [(c, "greenhouse", 4000 - n, 3999 - n) for n, c in enumerate(names)]
    data = _data() | {"families": families, "salary": pay, "companies": companies}
    (out / "index.html").write_text(build.render(data, {}), encoding="utf-8")
    shutil.copytree(build.ASSETS, out / "assets")
    return out / "index.html"


@pytest.mark.parametrize("scripts", [True, False])
@pytest.mark.parametrize("width", [320, 390, 700, 1000, 1440])
def test_nothing_is_cut_at_any_width(page_file: Path, width: int, scripts: bool) -> None:
    with playwright.sync_playwright() as p:
        browser = _browser(p)
        context: Any = browser.new_context(
            viewport={"width": width, "height": 800}, java_script_enabled=scripts
        )
        page = context.new_page()
        page.goto(page_file.as_uri())
        got = page.evaluate(LAYOUT_JS)
        browser.close()
    assert got.pop("tables") > 5
    assert got == {"page": 0, "wide": [], "hidden": [], "ticks": [], "scales": []}


def test_the_keyboard_reaches_every_link_and_fold(page_file: Path) -> None:
    with playwright.sync_playwright() as p:
        browser = _browser(p)
        page: Any = browser.new_page(viewport={"width": 390, "height": 800})
        page.goto(page_file.as_uri())
        stops = page.evaluate("document.querySelectorAll('a[href], summary').length")
        reached = set()
        for _ in range(stops):
            page.keyboard.press("Tab")
            reached.add(page.evaluate(
                "(() => { const e = document.activeElement, s = getComputedStyle(e);"
                " const b = e.getBoundingClientRect();"
                " return [e.outerHTML.slice(0, 200) + b.top + scrollY, s.outlineStyle !== 'none',"
                " b.top < innerHeight && b.bottom > 0].join('|') })()"
            ))  # fmt: skip
        page.keyboard.press("Shift+Tab")
        browser.close()
    assert len(reached) == stops > 20
    assert all(r.endswith("|true|true") for r in reached)
