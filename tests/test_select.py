import csv
from pathlib import Path

from jobpipe.recon.select import (
    _BOARD_LABEL,
    Thresholds,
    company_kind,
    company_name,
    norm_company,
    pretty_token,
    read_csv,
    select,
)


def _row(**kw: str) -> dict[str, str]:
    base = {
        "provider": "greenhouse", "token": "acme", "sources": "cc:X", "cc_hits": "3",
        "yc_name": "", "outcome": "ok", "status": "200", "company_name": "Acme Inc.",
        "jobs": "10", "us_jobs": "8", "non_us_jobs": "2", "unknown_jobs": "0",
        "tech_jobs": "5", "us_tech_jobs": "4", "remote_jobs": "0", "top_countries": "",
        "bytes": "1", "attempts": "1", "elapsed_s": "0.2",
    }  # fmt: skip
    base.update(kw)
    return base


def test_norm_company_and_pretty_token() -> None:
    assert norm_company("Acme, Inc.") == norm_company("ACME") == "acme"
    assert pretty_token("open-co_labs") == "Open Co Labs"
    assert pretty_token("shieldai") == "Shield AI"
    assert pretty_token("alpacahealth") == "Alpaca Health"
    assert pretty_token("NorthwoodSpace") == "Northwood Space"
    assert pretty_token("happyrobot.ai") == "Happyrobot"
    assert pretty_token("runway-ml") == "Runway ML"
    assert pretty_token("penumbrainc") == "Penumbra"
    assert pretty_token("ramp") == "Ramp"
    assert pretty_token("zinc") == "Zinc"


def test_company_kind_rules() -> None:
    assert company_kind(_row(company_name="Bright Staffing Group"), {}) == (
        "staffing or recruiting agency"
    )
    assert company_kind(_row(token="leverdemo", company_name=""), {}) == "test or demo board"
    assert company_kind(_row(token="remotejobs", company_name="Remote Jobs Hub"), {}) == (
        "job aggregator"
    )
    assert company_kind(_row(token="vcfund", company_name="Fund Portfolio Jobs"), {}) == (
        "job aggregator"
    )
    # a company's own careers board is not an aggregator
    assert company_kind(_row(token="rubrik", company_name="Rubrik Job Board"), {}) is None
    assert company_kind(_row(token="convex-dev", company_name="Convex Dev"), {}) is None
    assert company_kind(_row(), {}) is None
    assert company_kind(_row(), {("greenhouse", "acme"): "reviewed: agency"}) == "reviewed: agency"
    # not fooled by words that merely contain the patterns
    assert company_kind(_row(token="contest", company_name="Contestly"), {}) is None


def test_select_filters_dedupes_and_explains_every_drop() -> None:
    rows = [
        _row(),
        _row(provider="lever", token="acme", company_name="", yc_name="Acme",
             sources="cc:X|yc", jobs="3", us_jobs="3", non_us_jobs="0"),  # dup, smaller
        _row(token="eu", company_name="EU Co", us_jobs="1", non_us_jobs="9"),
        _row(token="nontech", company_name="Bakery", tech_jobs="0", us_tech_jobs="0"),
        _row(token="dead", outcome="not_found", jobs="0"),
        _row(token="empty", company_name="Empty", jobs="0", us_jobs="0", non_us_jobs="0"),
        _row(token="nous", company_name="No US", us_jobs="0", non_us_jobs="10"),
        _row(token="brightstaff", company_name="Bright Staffing"),
    ]  # fmt: skip
    boards, dropped, funnel = select(rows, Thresholds(), {})
    assert [b["board"] for b in boards] == ["acme"]
    assert "also on lever" in boards[0]["notes"]
    reasons = {d["board"]: d["reason"] for d in dropped}
    assert len(boards) + len(dropped) == len(rows)
    assert reasons["eu"].startswith("mostly non-US")
    assert reasons["nontech"].startswith("not a tech company")
    assert reasons["dead"].startswith("board not found")
    assert reasons["empty"] == "no open jobs"
    assert reasons["nous"] == "0 US roles"
    assert reasons["brightstaff"] == "staffing or recruiting agency"
    assert reasons["acme"].startswith("duplicate: same company also on greenhouse")
    assert sum(funnel["kept"].values()) == 1


def test_target_cut_is_recorded() -> None:
    rows = [_row(token=f"co{i}", company_name=f"Co {i}", us_tech_jobs=str(i)) for i in range(5)]
    boards, dropped, _ = select(rows, Thresholds(target=3), {})
    assert [b["board"] for b in sorted(boards, key=lambda b: b["board"])] == ["co2", "co3", "co4"]
    assert all(d["reason"].startswith("below the 3-company cut") for d in dropped)


def test_sanitise_job_removes_free_text() -> None:
    from jobpipe.checks import SYNTHETIC_DESCRIPTION, sanitise_job

    gh = sanitise_job(
        "greenhouse",
        {"id": 1, "title": "X", "content": "real text", "metadata": [{"value": "Jane"}]},
    )
    assert gh == {"id": 1, "title": "X", "content": SYNTHETIC_DESCRIPTION, "metadata": None}
    lv = sanitise_job("lever", {"id": "a", "descriptionPlain": "secret body", "additional": "x"})
    assert "secret body" not in repr(lv) and "additional" not in lv


def test_the_shown_name_drops_the_label_of_the_board() -> None:
    """The board adds "Job Board" or "Careers Page" to the company's name (D-031)."""
    for listed, shown in {
        "Rubrik Job Board": "Rubrik",
        "ATOMS Careers page": "ATOMS",
        "Perpay - Career's Page": "Perpay",
        "Five Rings LLC - Careers": "Five Rings LLC",
        "Toshiba Global Commerce Solutions - External": "Toshiba Global Commerce Solutions",
        "Bluestaq US External": "Bluestaq",
        "Precisely US Jobs": "Precisely",
        "PLACE Corporate Careers": "PLACE",
        "Integra FEC - Internships": "Integra FEC",
        "Cleo (US)": "Cleo",
        # names that only look like it
        "LTK USA": "LTK USA",
        "FSAStore.com": "FSAStore.com",
        "Learning Commons": "Learning Commons",
        "Justworks": "Justworks",
        "SMA America": "SMA America",
        "Jobs": "Jobs",
    }.items():
        assert company_name(_row(company_name=listed))[0] == shown


def test_a_better_name_never_changes_which_boards_are_tracked() -> None:
    rows = [
        _row(token="acme", company_name="Acme"),
        _row(token="acmejobs", company_name="Acme Job Board Site - External"),
    ]
    kept, _dropped, _funnel = select(rows, Thresholds(), {}, "2026-11-04")
    assert {b["board"] for b in kept} == {"acme", "acmejobs"}
    assert {b["recon_date"] for b in kept} == {"2026-11-04"}


def test_the_names_in_the_list_are_what_the_rules_make() -> None:
    """seeds/boards.csv is written by `jobpipe recon-select`, never by hand."""
    boards = read_csv(Path("seeds/boards.csv"))
    shown = [b["company"] for b in boards]
    assert not [n for n in shown if _BOARD_LABEL.search(n)]
    # Two boards of one company, both read on purpose: the company counts once.
    assert sorted({n for n in shown if shown.count(n) > 1}) == ["Rithum", "Tenstorrent"]


def test_two_companies_never_share_one_name() -> None:
    """The page counts companies by name: two boards with one name are one company. Tempo of
    San Diego (tempoenergy.com) and the board tempo-xyz are two."""
    boards: dict[str, set[str]] = {}
    with Path("seeds/boards.csv").open(encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            boards.setdefault(r["company"].lower(), set()).add(r["board"])
    shared = {name: tokens for name, tokens in boards.items() if len(tokens) > 1}
    assert shared == {
        "rithum": {"rithum", "rithumliboard"},
        "tenstorrent": {"tenstorrent", "tenstorrentuniversity"},
    }
