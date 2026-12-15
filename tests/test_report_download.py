"""core/report.py and core/report_pdf.py: the Download report button and file for the Head of GT and the Cluster Heads
(CONTRACT 3.15).

The report is a PDF (fpdf2); the self-contained HTML file is the fallback when fpdf2 or a font is missing. Everything is read
from engine.report on the shared throwaway test database (the demo clock, 10 Dec 12:00); nothing writes to data/srtm.duckdb.
"""
import json
import re
import sys
import zlib
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from core import auth, report, report_pdf
from engine import accounts, clock
from engine import report as engine_report
from engine.errors import BadInput, NotAllowed, NotFound

ROOT = Path(__file__).resolve().parent.parent
SAMPLE = json.loads((ROOT / "docs" / "samples" / "report_GT001.json").read_text(encoding="utf-8"))
SCRIPT = """
import streamlit as st
from core import report
report.draw_download(st.session_state["viewer"], st.session_state["role"])
"""
ROLES = {"gt001": "GT", "ch002": "CH", "ch001": "CH", "rs003": "RSM", "as003": "ASM", "ts003": "TSE", "ds005": "DSR"}
FIGURE_TITLES = ["Field cost, no market work", "Field cost, month-end", "Market days lost", "Outlet visits not made",
                 "Outlets with no TSE in market", "Secondary sales at risk"]


@pytest.fixture(autouse=True)
def fresh_cache():
    report.report_data.clear()
    report.report_file.clear()


def buttons(at) -> list:
    return [e for e in at.get("download_button")]


def strip(code: str, role: str) -> AppTest:
    at = AppTest.from_string(SCRIPT, default_timeout=60)
    at.session_state["viewer"], at.session_state["role"] = code.upper(), role
    return at.run()


def plain(document: str) -> str:
    """The visible words of the file: styles and tags out, entities in."""
    from html import unescape
    return unescape(re.sub(r"<[^>]+>", " ", re.sub(r"<style>.*?</style>", "", document, flags=re.S)))


# ---- the file --------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("code", ["GT001", "CH002"])
def test_the_file_has_the_six_figures_the_five_cards_the_actions_and_the_notes(test_db, code):
    data = engine_report.executive_report(code)
    document = report.html_document(data)
    words = " ".join(plain(document).split())
    assert [f["title"] for f in data["impact_figures"]] == FIGURE_TITLES and len(data["cards"]) == 5
    for figure in data["impact_figures"]:
        assert figure["title"] in words and figure["kind"] in words
    for card in data["cards"]:
        assert card["headline"] in words and card["why"] in words and card["so_what"] in words and card["now_what"] in words
    for action in data["top_actions"]:
        assert action["title"] in words and action["owner_name"] in words and f"Due {report.exec_blocks.day(action['due_date'])}" in words
    assert data["method_and_assumptions"]["text"] in words and data["demo_note"] in words
    assert report.DEMO_TAG in words and data["viewer"]["persona_name"] in words and f"({code})" in words
    assert f"As of {report.exec_blocks.day(data['as_of'])}." in words and data["title"] in words


def test_a_figure_is_printed_as_the_function_returned_it(test_db):
    data = engine_report.executive_report("GT001")
    words = " ".join(plain(report.html_document(data)).split())
    for figure in data["impact_figures"]:
        assert f"{figure['value']:,}" in words
    assert [f["value"] for f in data["impact_figures"]] == [f["value"] for f in SAMPLE["impact_figures"]]


def test_the_sample_of_the_contract_builds_too():
    document = report.html_document(SAMPLE)
    assert report.file_name(SAMPLE, "html") == "Smart-RTM-report-GT001-2026-12-10.html"
    assert all(t in plain(document) for t in FIGURE_TITLES) and all(c["headline"] in plain(document) for c in SAMPLE["cards"])


def test_the_file_is_self_contained_and_has_no_source_tables(test_db):
    for code in ("GT001", "CH002"):
        document = report.html_document(engine_report.executive_report(code))
        assert "<table" not in document and "<script" not in document and "<link" not in document
        assert not re.search(r"https?://|src=|href=|@import|url\(", document)                   # nothing from outside
        assert document.startswith("<!DOCTYPE html>") and "@page{size:A4" in document
        assert not re.search(r"\b(?:V_KPI_\w+|V_SCOPE|CORE\.|APP\.|SELECT )", document)         # no source names, no raw rows


@pytest.mark.parametrize("code,as_of", [("GT001", "2026-12-10"), ("CH002", "2026-12-10"), ("CH001", "2026-12-10")])
def test_the_file_name_is_smart_rtm_report_code_date(test_db, code, as_of):
    data = engine_report.executive_report(code)
    assert re.fullmatch(r"Smart-RTM-report-(GT|CH)\d{3}-\d{4}-\d{2}-\d{2}\.html", report.file_name(data, "html"))
    assert report.file_name(data, "html") == f"Smart-RTM-report-{code}-{as_of}.html"
    assert re.fullmatch(r"Smart-RTM-report-(GT|CH)\d{3}-\d{4}-\d{2}-\d{2}\.pdf", report.file_name(data))      # the default is the PDF
    assert report.file_name(data) == f"Smart-RTM-report-{code}-{as_of}.pdf"


# ---- the scope -------------------------------------------------------------------------------------------------------
def test_a_cluster_head_report_mentions_only_that_cluster(test_db):
    data = engine_report.executive_report("CH002")
    words = plain(report.html_document(data))
    own = {p["persona_code"] for p in accounts.scope("CH002")}
    assert data["viewer"]["cluster_code"] == "CL002" and "CL001" not in words
    assert set(re.findall(r"\b(?:GT|CH|RS|AS|TS|DS)\d{3}\b", words)) <= own
    others = {p["persona_name"] for p in accounts.scope("GT001")} - {p["persona_name"] for p in accounts.scope("CH002")}
    assert not [name for name in others if name in words]


def test_the_head_of_gt_report_may_name_both_clusters(test_db):
    words = plain(report.html_document(engine_report.executive_report("GT001")))
    assert "CL001" in words and "CL002" in words


# ---- no data ---------------------------------------------------------------------------------------------------------
def emptied() -> dict:
    data = json.loads(json.dumps(SAMPLE))
    data["period_end"] = None
    for figure in data["impact_figures"]:
        figure["value"] = None
    for card in data["cards"]:
        card["headline_value"] = None
    data["top_actions"] = []
    return data


def test_none_values_and_an_empty_top_five_are_handled():
    words = " ".join(plain(report.html_document(emptied())).split())
    assert words.count("No data") >= 11 and "No actions need attention" in words        # six figures and five cards
    assert "No completed working day yet this month." in words and "None" not in words


def test_a_none_expected_impact_and_due_date_show_no_data():
    data = json.loads(json.dumps(SAMPLE))
    data["top_actions"][0]["expected_impact"]["value"], data["top_actions"][1]["due_date"] = None, None
    words = " ".join(plain(report.html_document(data)).split())
    assert "Expected impact: No data" in words and "Due No data" in words and "No actions need attention" not in words


def test_the_real_early_month_report_builds(fresh_db):
    clock.set_now("2026-12-01 12:00:00")                         # no completed working day yet
    data = engine_report.executive_report("GT001")
    words = " ".join(plain(report.html_document(data)).split())
    assert data["period_end"] is None and "No completed working day yet this month." in words and "None" not in words
    assert data["top_actions"] == [] and "No actions need attention" in words


# ---- the PDF ---------------------------------------------------------------------------------------------------------
def objects_of(pdf: bytes) -> dict:
    """{object number: (dictionary text, decoded stream or None)} of a PDF made by fpdf2."""
    found = {}
    for number, body in re.findall(rb"(\d+) 0 obj(.*?)endobj", pdf, flags=re.S):
        stream = re.search(rb"stream\r?\n(.*?)\r?\nendstream", body, flags=re.S)
        head = body[:stream.start()] if stream else body
        data = stream.group(1) if stream else None
        if data is not None and b"FlateDecode" in head:
            data = zlib.decompress(data)
        found[int(number)] = (head, data)
    return found


def cmap_of(stream: bytes) -> dict:
    """{glyph code: character} of a ToUnicode map."""
    return {int(a, 16): chr(int(b[:4], 16)) for a, b in re.findall(rb"<([0-9A-Fa-f]{4})>\s*<([0-9A-Fa-f]{4})>", stream)}


def literal_strings(content: bytes) -> list:
    """(font name, raw bytes) of every '(...) Tj' of a page, in order, with the font set by the last 'Tf'."""
    out, font = [], None
    for match in re.finditer(rb"/(F\d+) [\d.]+ Tf|\(((?:\\.|[^\\)])*)\) Tj", content, flags=re.S):
        if match.group(1):
            font = match.group(1).decode()
        else:
            raw = re.sub(rb"\\(.)", lambda m: {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}.get(m.group(1), m.group(1)),
                         match.group(2), flags=re.S)
            out.append((font, raw))
    return out


def pdf_pages(pdf: bytes) -> list:
    """The text of each page as a list of strings (one per drawn piece of text), read from the PDF itself."""
    objects = objects_of(pdf)
    fonts = {name.decode(): int(number) for name, number in re.findall(rb"/(F\d+) (\d+) 0 R", pdf)}
    maps = {}
    for name, number in fonts.items():
        link = re.search(rb"/ToUnicode (\d+) 0 R", objects[number][0])
        maps[name] = cmap_of(objects[int(link.group(1))][1])
    pages = []
    for number in sorted(objects):
        head, content = objects[number]
        if content is not None and b"Tf" in content and b"Tj" in content:
            strings = []
            for font, raw in literal_strings(content):
                codes = [raw[i] * 256 + raw[i + 1] for i in range(0, len(raw) - 1, 2)]
                strings.append("".join(maps[font].get(c, "?") for c in codes))
            pages.append(strings)
    return pages


def pdf_words(pdf: bytes) -> str:
    """All the text of the PDF as one line of words."""
    return " ".join(" ".join(s for page in pdf_pages(pdf) for s in page).split())


@pytest.fixture(scope="module")
def pdfs(test_db):
    """The real PDFs of GT001 and CH002 with the report dicts they were made from."""
    out = {}
    for code in ("GT001", "CH002"):
        data = engine_report.executive_report(code)
        out[code] = (data, report.download_file(data))
    return out


@pytest.mark.parametrize("code", ["GT001", "CH002"])
def test_the_download_is_a_real_pdf_with_the_right_name_and_mime(pdfs, code):
    data, (body, name, mime) = pdfs[code]
    assert body.startswith(b"%PDF-") and b"%%EOF" in body[-16:] and mime == "application/pdf"
    assert name == f"Smart-RTM-report-{code}-2026-12-10.pdf" and report_pdf.page_count(body) >= 1


@pytest.mark.parametrize("code", ["GT001", "CH002"])
def test_the_pdf_has_the_six_figures_the_five_cards_the_actions_and_the_notes(pdfs, code):
    data, (body, _, _) = pdfs[code]
    words, upper = pdf_words(body), pdf_words(body).upper()
    assert len(data["impact_figures"]) == 6 and len(data["cards"]) == 5
    for figure in data["impact_figures"]:
        assert figure["title"].upper() in upper and figure["kind"] in words and f"{figure['value']:,}" in words
    for card in data["cards"]:
        assert card["headline"] in words and card["why"] in words and card["so_what"] in words and card["now_what"] in words
    for action in data["top_actions"]:
        assert action["title"] in words and f"Owner: {action['owner_name']}" in words
        assert f"Due {report.exec_blocks.day(action['due_date'])}" in words and f"{action['expected_impact']['value']:,}" in words
    assert data["method_and_assumptions"]["text"] in words and data["demo_note"] in words and report.DEMO_TAG in words
    assert data["viewer"]["persona_name"] in words and f"({code})" in words and f"As of {report.exec_blocks.day(data['as_of'])}." in words
    assert data["title"] in words and "page 1 of" in words


def test_the_pdf_uses_the_same_number_formatting_as_the_html_file(pdfs):
    data, (body, _, _) = pdfs["GT001"]
    words = pdf_words(body)
    for card in data["cards"]:
        assert report.exec_blocks.headline(card["headline_value"], card["headline_unit"]) in words          # ₹25,000, 22.6%
    assert "\u20b9" in words and not re.search(r"\bRs \d", words)                                                         # the rupee sign is drawn


def test_the_pdf_has_the_rupee_sign_and_the_font_really_has_it():
    font = report_pdf.pick_font()
    if font is None:
        pytest.skip("no Unicode font on this machine; the page falls back to the HTML file")
    regular, bold, chars, rupee_ok = font
    assert rupee_ok and all(ord(c) in chars for c in ("\u20b9", "\u2212", "\u00b7")) and regular.is_file() and bold.is_file()


def test_a_font_without_the_rupee_sign_prints_rs_in_the_pdf_only(monkeypatch):
    font = report_pdf.pick_font()
    if font is None:
        pytest.skip("no Unicode font on this machine")
    regular, bold, chars, _ = font
    monkeypatch.setattr(report_pdf, "pick_font", lambda choices=None: (regular, bold, chars - {ord("\u20b9")}, False))
    words = pdf_words(report_pdf.build_pdf(SAMPLE))
    assert "Rs 25,000" in words and "Rs 11,611,464" in words and "\u20b9" not in words
    assert "\u20b9" in report.html_document(SAMPLE)                                                         # the HTML file keeps the rupee sign
    assert report_pdf.Sheet(None, chars - {ord("\u20b9")}, False).clean("\u20b925,000 \u2212 x") == "Rs 25,000 \u2212 x"


def test_no_source_tables_and_no_raw_rows_in_the_pdf(pdfs):
    for code in pdfs:
        words = pdf_words(pdfs[code][1][0])
        assert not re.search(r"\b(?:V_KPI_\w+|V_SCOPE|CORE\.|APP\.|SELECT )", words) and "None" not in words


def test_a_cluster_head_pdf_mentions_only_that_cluster(pdfs):
    data, (body, _, _) = pdfs["CH002"]
    words = pdf_words(body)
    own = {p["persona_code"] for p in accounts.scope("CH002")}
    assert data["viewer"]["cluster_code"] == "CL002" and "CL001" not in words
    assert set(re.findall(r"\b(?:GT|CH|RS|AS|TS|DS)\d{3}\b", words)) <= own
    assert "CL001" in pdf_words(pdfs["GT001"][1][0])


def test_the_pdf_flows_to_a_second_page_and_no_heading_is_left_alone_at_the_bottom(pdfs):
    headings = {"IMPACT FIGURES", "ROOT CAUSES", "TOP ACTIONS", "METHOD AND ASSUMPTIONS"}
    for code in pdfs:
        body = pdfs[code][1][0]
        pages = pdf_pages(body)
        assert len(pages) == report_pdf.page_count(body) >= 1
        for number, strings in enumerate(pages, start=1):
            footer, total = strings[-2], strings[-1]                              # fpdf2 writes the page total as its own piece
            assert footer.startswith("Smart RTM executive report") and f"page {number} of" in footer and total == str(len(pages))
            assert strings[-3].upper() not in headings                           # the last thing before the footer is not a heading
    assert len(pdf_pages(pdfs["GT001"][1][0])) >= 2                              # five long cards and five actions need two pages


@pytest.mark.parametrize("repeat", range(0, 13))
def test_whatever_the_text_lengths_a_heading_never_ends_a_page(repeat):
    data = json.loads(json.dumps(SAMPLE))
    for card in data["cards"]:
        card["why"] = " ".join([card["why"]] * (repeat % 4 + 1))
        card["now_what"] = " ".join([card["now_what"]] * (repeat // 4 + 1))
    data["method_and_assumptions"]["text"] = " ".join([data["method_and_assumptions"]["text"]] * (repeat + 1))
    body = report_pdf.build_pdf(data)
    headings = {"IMPACT FIGURES", "ROOT CAUSES", "TOP ACTIONS", "METHOD AND ASSUMPTIONS"}
    pages = pdf_pages(body)
    assert len(pages) == report_pdf.page_count(body)
    for strings in pages:
        assert strings[-3].upper() not in headings
    assert data["method_and_assumptions"]["text"].split()[-1] in pdf_words(body)                  # nothing is cut off at the end


def test_none_values_and_an_empty_top_five_in_the_pdf():
    words = pdf_words(report_pdf.build_pdf(emptied()))
    assert words.count("No data") >= 11 and "No actions need attention" in words and "None" not in words
    assert "No completed working day yet this month." in words


def test_a_none_expected_impact_and_due_date_in_the_pdf():
    data = json.loads(json.dumps(SAMPLE))
    data["top_actions"][0]["expected_impact"]["value"], data["top_actions"][1]["due_date"] = None, None
    words = pdf_words(report_pdf.build_pdf(data))
    assert "Expected impact: No data" in words and "Due No data" in words and "No actions need attention" not in words


def test_the_real_early_month_pdf_builds(fresh_db):
    clock.set_now("2026-12-01 12:00:00")
    body, name, mime = report.download_file(engine_report.executive_report("GT001"))
    assert mime == "application/pdf" and name.endswith("2026-12-01.pdf")
    words = pdf_words(body)
    assert "No completed working day yet this month." in words and "No actions need attention" in words and "None" not in words


# ---- the fallback to the HTML file ------------------------------------------------------------------------------------
def test_without_fpdf2_the_button_gives_the_html_file(test_db, monkeypatch):
    monkeypatch.setitem(sys.modules, "fpdf", None)                               # "import fpdf" now fails
    with pytest.raises(report_pdf.PdfUnavailable):
        report_pdf.build_pdf(SAMPLE)
    body, name, mime = report.download_file(SAMPLE)
    assert mime == "text/html" and name == "Smart-RTM-report-GT001-2026-12-10.html" and body.startswith(b"<!DOCTYPE html>")
    assert body.decode("utf-8") == report.html_document(SAMPLE)
    at = strip("GT001", "GT")
    assert not at.exception and not at.error and len(buttons(at)) == 1 and not at.caption       # the button is still there


def test_without_a_usable_font_the_button_gives_the_html_file(test_db, monkeypatch, tmp_path):
    monkeypatch.setattr(report_pdf, "FONT_CHOICES", [])
    assert report_pdf.pick_font() is None
    with pytest.raises(report_pdf.PdfUnavailable):
        report_pdf.build_pdf(SAMPLE)
    assert report.download_file(SAMPLE)[2] == "text/html"
    broken = tmp_path / "broken.ttf"
    broken.write_text("not a font")                                               # a file that is not a font is skipped too
    monkeypatch.setattr(report_pdf, "FONT_CHOICES", [(broken, broken)])
    assert report_pdf.pick_font() is None and report.download_file(SAMPLE)[2] == "text/html"
    at = strip("CH002", "CH")
    assert not at.exception and not at.error and len(buttons(at)) == 1


def test_a_font_without_the_dot_or_the_minus_is_not_used(monkeypatch):
    font = report_pdf.pick_font()
    if font is None:
        pytest.skip("no Unicode font on this machine")
    monkeypatch.setattr(report_pdf, "font_chars", lambda path: {ord(c) for c in "abc"})
    assert report_pdf.pick_font() is None


def test_the_file_is_built_once_per_five_minutes(test_db, monkeypatch):
    calls = []
    real = report_pdf.build_pdf
    monkeypatch.setattr(report_pdf, "build_pdf", lambda data: calls.append(1) or real(data))
    first = report.report_file("GT001", "2026-12-10 12:00:00")
    assert report.report_file("GT001", "2026-12-10 12:00:00") == first and len(calls) == 1
    assert first[2] == "application/pdf"


# ---- the button ------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("login_name,role", ROLES.items())
def test_the_button_is_for_the_head_of_gt_and_the_cluster_heads_only(test_db, login_name, role):
    at = strip(login_name, role)
    assert not at.exception and not at.error
    found = buttons(at)
    if role in ("GT", "CH"):
        assert [b.proto.label for b in found] == ["Download report"] and not at.caption
    else:
        assert found == [] and not at.caption


def dashboard(login_name: str) -> AppTest:
    app = AppTest.from_file(str(ROOT / "app.py"), default_timeout=240)
    app.session_state["user"] = auth.check_login(login_name, "Demo@123")
    app.run()
    return app.switch_page("pages/8_Dashboard.py").run()


@pytest.mark.parametrize("login_name,expect", [("gt001", True), ("ch002", True), ("ds005", False)])
def test_the_dashboard_shows_the_button_near_the_top_only_for_the_leaders(test_db, login_name, expect):
    page = dashboard(login_name)
    assert not page.exception and not page.error
    assert [b.proto.label for b in buttons(page)] == (["Download report"] if expect else [])
    if expect:
        kinds = [e.type for e in page.main]
        assert kinds.index("download_button") < kinds.index("subheader") if "subheader" in kinds else True


# ---- errors ----------------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("error", [NotAllowed, NotFound, BadInput])
def test_each_error_is_a_short_grey_line_and_never_a_crash(test_db, monkeypatch, error):
    def refuse(viewer_code, as_of=None):
        raise error(f"{error.__name__}: refused")
    monkeypatch.setattr(engine_report, "executive_report", refuse)
    at = strip("GT001", "GT")
    assert not at.exception and not at.error and [c.value for c in at.caption] == [f"{error.__name__}: refused"]
    assert buttons(at) == []


def test_the_real_refusals(test_db):
    for code, name in (("DS005", "NotAllowed"), ("DS999", "NotFound")):                  # a DSR asking for the report; an unknown code
        at = strip(code, "GT")
        assert not at.exception and not at.error and len(at.caption) == 1 and at.caption[0].value and buttons(at) == [], name


# ---- the cache -------------------------------------------------------------------------------------------------------
def test_the_report_is_read_once_per_five_minutes_and_again_on_a_new_demo_time(test_db, monkeypatch):
    calls = []
    real = engine_report.executive_report
    monkeypatch.setattr(engine_report, "executive_report", lambda *a, **kw: calls.append(a) or real(*a, **kw))
    assert report.CACHE_SECONDS == 300
    first = report.report_data("GT001", "2026-12-10 12:00:00")
    assert report.report_data("GT001", "2026-12-10 12:00:00") == first and len(calls) == 1
    report.report_data("GT001", "2026-12-10 12:05:00")
    assert len(calls) == 2
