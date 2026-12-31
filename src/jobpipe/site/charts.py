"""Small server-side chart builders: HTML/CSS bars and inline SVG lines, no JavaScript.

Every mark carries a hover tooltip (SVG <title> or a title attribute), and every number is
there as text too, next to its bar or in a table view, so nothing depends on colour, on a mouse
or on scripts. Long lists show their first rows; the rest folds out (``<details>``).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from html import escape

from jobpipe.plain import count, percent, usd_k, whole


def fmt_int(v: float | int | None) -> str:
    return whole(v)


def fmt_usd(v: float | None) -> str:
    return usd_k(v)


def fmt_pct(v: float | None, digits: int = 0) -> str:
    return percent(v, digits)


def _value(text: str) -> str:
    main, _, more = text.partition(" · ")
    return escape(main) + (f' <span class="quiet">{escape(more)}</span>' if more else "")


def _room(texts: Sequence[str]) -> str:
    """The same room for the number behind every bar of a chart: with room by its own length,
    each row would have a bar track of another width, and the bars no common scale."""
    return f' style="--value:{max(7, *(len(t) for t in texts))}ch"'


def _folded(items: list[str], cls: str, first: int, what: str) -> str:
    """The list, with the rows after ``first`` behind a line that says how many they are."""
    if first <= 0 or len(items) <= first + 2:
        return f'<ul class="{cls}" role="list">{"".join(items)}</ul>'
    return (
        f'<ul class="{cls}" role="list">{"".join(items[:first])}</ul>'
        f'<details class="more"><summary>Show {len(items) - first} more {escape(what)}</summary>'
        f'<ul class="{cls}" role="list">{"".join(items[first:])}</ul></details>'
    )


def hbars(
    rows: Sequence[tuple[str, float, str]],
    *,
    caption: str,
    tone: str = "good",
    highlight: set[str] | None = None,
    highlight_label: str = "",
    first: int = 0,
    what: str = "",
) -> str:
    """Horizontal bars: (label, value, value_text).

    Highlighted rows use the look-here colour and carry ``highlight_label`` as a direct
    text label, so the colour never has to be decoded from a legend.
    """
    if not rows:
        return '<p class="empty">No data yet.</p>'
    top = max(v for _, v, _ in rows) or 1
    items = []
    for label, value, text in rows:
        hl = bool(highlight and label in highlight)
        cls = "look" if hl else tone
        width = max(0.5, 100 * value / top)
        tag = (
            f' <span class="tag-look">{escape(highlight_label)}</span>'
            if hl and highlight_label
            else ""
        )
        items.append(
            f'<li><span class="bar-label">{escape(label)}{tag}</span> '
            f'<span class="bar-track"><span class="bar {cls}" style="width:{width:.1f}%" '
            f'title="{escape(label)}: {escape(text)}"></span></span> '
            f'<span class="bar-value">{_value(text)}</span></li>'
        )
    room = _room([text for _, _, text in rows])
    return (
        f'<figure class="chart"{room}><figcaption>{escape(caption)}</figcaption>'
        f"{_folded(items, 'hbars', first, what)}</figure>"
    )


def ranges(
    rows: Sequence[tuple[str, float, float, float, int]],
    *,
    caption: str,
    lo: float,
    hi: float,
    first: int = 0,
    what: str = "",
) -> str:
    """Salary range rows: (label, p25, median, p75, n) on a shared scale lo..hi."""
    if not rows:
        return '<p class="empty">Not enough salaries published yet.</p>'
    span = (hi - lo) or 1

    def pos(v: float) -> float:
        return 100 * (v - lo) / span

    items = []
    for label, p25, med, p75, n in rows:
        tip = (
            f"{label}: middle half {fmt_usd(p25)} to {fmt_usd(p75)}, median {fmt_usd(med)} "
            f"({count(n, 'role')})"
        )
        items.append(
            f'<li><span class="bar-label">{escape(label)}</span> '
            f'<span class="range-track" title="{escape(tip)}">'
            f'<span class="range good" style="left:{pos(p25):.1f}%;'
            f'width:{pos(p75) - pos(p25):.1f}%"></span>'
            f'<span class="median" style="left:{pos(med):.1f}%"></span></span> '
            f'<span class="bar-value">{_value(_pay(med, n))}</span></li>'
        )
    room = _room([_pay(med, n) for _, _, med, _, n in rows])
    ticks = " ".join(
        f'<span style="left:{pos(t):.1f}%">{fmt_usd(t)}</span>' for t in _nice_ticks(lo, hi, 4)
    )
    return (
        f'<figure class="chart"{room}><figcaption>{escape(caption)}</figcaption>'
        f'<div class="range-axis" aria-hidden="true"><span class="bar-label"></span>'
        f'<span class="range-ticks">{ticks}</span><span class="bar-value"></span></div>'
        f"{_folded(items, 'hbars ranges', first, what)}</figure>"
    )


def _pay(median: float, n: int) -> str:
    return f"{fmt_usd(median)} · {count(n, 'role')}"


def _nice_ticks(lo: float, hi: float, n: int) -> list[float]:
    step = (hi - lo) / n
    mag = 10 ** len(str(int(step))) / 10 if step >= 1 else 1
    step = max(mag, round(step / mag) * mag)
    start = (lo // step + 1) * step
    out = []
    t = start
    while t < hi:
        out.append(t)
        t += step
    return out


def columns(rows: Sequence[tuple[str, float, str]], *, caption: str, tone: str = "good") -> str:
    """Vertical columns (histogram bands): (label, value, value_text)."""
    if not rows or not any(v for _, v, _ in rows):
        return '<p class="empty">No data yet.</p>'
    top = max(v for _, v, _ in rows) or 1
    cols = "".join(
        f'<li><span class="col-value">{escape(text)}</span> '
        f'<span class="col-track"><span class="col {tone}" '
        f'style="height:{max(1, 100 * v / top):.1f}%" title="{escape(label)}: {escape(text)}">'
        f"</span></span> "
        f'<span class="col-label">{escape(label)}</span></li>'
        for label, v, text in rows
    )
    return (
        f'<figure class="chart"><figcaption>{escape(caption)}</figcaption>'
        f'<ol class="columns" role="list">{cols}</ol></figure>'
    )


def _places(xs: Sequence[str]) -> list[float]:
    """Where each x stands between 0 and 1: days by the calendar, so a day without a run is a
    gap in the row of points and not a step like any other."""
    try:
        days = [date.fromisoformat(x).toordinal() for x in xs]
    except ValueError:
        days = list(range(len(xs)))
    span = (days[-1] - days[0]) or 1
    return [(d - days[0]) / span for d in days]


def line(
    series: Sequence[tuple[str, Sequence[tuple[str, float]], str]],
    *,
    caption: str,
    height: int = 200,
    width: int = 640,
) -> str:
    """Line chart in SVG. series: (name, [(x_label, y)], tone).

    A row above the plot names each line with its latest value. It is HTML, so it stays readable
    when the SVG scales down, and it never covers a line.
    """
    pts_all = [y for _, pts, _ in series for _, y in pts]
    if not pts_all:
        return '<p class="empty">No data yet.</p>'
    xs = sorted({x for _, pts, _ in series for x, _ in pts})
    if len(xs) < 2:
        latest = "; ".join(
            f"{escape(name)} {fmt_int(pts[-1][1])}" for name, pts, _ in series if pts
        )
        return (
            f'<figure class="chart"><figcaption>{escape(caption)}</figcaption>'
            f'<p class="empty">The line starts with the second number. '
            f"{escape(xs[0])}: {latest}.</p></figure>"
        )
    ymax = max(pts_all) or 1
    ymin = 0.0
    pad_l, pad_r, pad_t, pad_b = 8, 8, 10, 10
    w, h = width - pad_l - pad_r, height - pad_t - pad_b

    places = _places(xs)

    def px(i: int) -> float:
        return pad_l + w * places[i]

    def py(v: float) -> float:
        return pad_t + h - h * (v - ymin) / (ymax - ymin)

    grid = "".join(
        f'<line class="gridline" x1="{pad_l}" x2="{width - pad_r}" y1="{py(ymax * f):.1f}" '
        f'y2="{py(ymax * f):.1f}"/>'
        for f in (0, 0.5, 1)
    )
    paths: list[str] = []
    dots: list[str] = []
    ends: list[tuple[str, str, str, float]] = []
    for name, pts, tone in series:
        lookup = dict(pts)
        coords = [(px(i), py(lookup[x]), x, lookup[x]) for i, x in enumerate(xs) if x in lookup]
        if len(coords) > 1:
            d = " ".join(
                f"{'M' if k == 0 else 'L'}{cx:.1f},{cy:.1f}"
                for k, (cx, cy, _, _) in enumerate(coords)
            )
            paths.append(f'<path class="line {tone}" d="{d}"/>')
        for cx, cy, x, y in coords:
            dots.append(
                f'<circle class="pt {tone}" cx="{cx:.1f}" cy="{cy:.1f}" r="4">'
                f"<title>{escape(name)} · {escape(x)}: {fmt_int(y)}</title></circle>"
            )
        if coords:
            ends.append((name, tone, coords[-1][2], coords[-1][3]))
    spans = " ".join(
        f'<span class="end-label"><span class="swatch {tone}"></span>'
        f'{escape(name)} {fmt_int(v)} <span class="quiet">on {escape(x)}</span></span>'
        for name, tone, x, v in ends
    )
    labels = f'<div class="end-labels">{spans}</div>'
    first, last = xs[0], xs[-1]
    axis = (
        f'<div class="axis-row" aria-hidden="true"><span>{escape(first)}</span> '
        f"<span>max {fmt_int(ymax)}</span> <span>{escape(last)}</span></div>"
    )
    label = escape(caption)
    return (
        f'<figure class="chart"><figcaption>{label}</figcaption>{labels}<div class="plot">'
        f'<svg viewBox="0 0 {width} {height}" role="img" aria-label="{label}" '
        f'preserveAspectRatio="xMidYMid meet">{grid}{"".join(paths)}{"".join(dots)}</svg>'
        f"</div>{axis}</figure>"
    )


def table(
    headers: Sequence[str], rows: Sequence[Sequence[str]], *, caption: str, numeric: set[int]
) -> str:
    head = "".join(
        f'<th scope="col"{" class=num" if i in numeric else ""}>{escape(h)}</th>'
        for i, h in enumerate(headers)
    )
    body = "".join(
        "<tr>"
        + "".join(
            f"<td{' class=num' if i in numeric else ''}>{escape(c)}</td>" for i, c in enumerate(r)
        )
        + "</tr>"
        for r in rows
    )
    return (
        f'<details class="table-view"><summary>{escape(caption)}</summary>'
        f'<div class="table-wrap"><table><thead><tr>{head}</tr></thead>'
        f"<tbody>{body}</tbody></table></div></details>"
    )
