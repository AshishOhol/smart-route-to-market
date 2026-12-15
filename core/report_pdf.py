"""The Download report as a real PDF (A4), built with fpdf2 from the same dict as the HTML file (core/report.py).

Same content, wording and number formatting as the HTML version: the numbers come from engine.report as they are and are only
formatted by the helpers the HTML file uses. Fonts: fpdf2's built-in fonts cannot draw the rupee sign, the minus sign or the
middle dot, so a Unicode TrueType font is looked for on this machine (see FONT_CHOICES); nothing is downloaded and no font file
is added to the repo. When fpdf2 or a usable font is missing, build_pdf raises PdfUnavailable and the page gives the HTML file.
"""
import re
from pathlib import Path

from core import exec_blocks
from core import report as html_report

ROOT = Path(__file__).resolve().parent.parent
FAMILY = "ReportFont"
NEEDED = ("\u00b7", "\u2212")                       # middle dot and minus sign: a font without them is not used
RUPEE = "\u20b9"                                    # the rupee sign: "Rs " is printed instead when the chosen font has no glyph
WINDOWS = Path("C:/Windows/Fonts")
SYSTEM_DEJAVU = Path("/usr/share/fonts/truetype/dejavu")
# (regular, bold) in the order the work was agreed: a font in the repo, DejaVu Sans of an installed package, Arial, Segoe UI;
# the DejaVu of a Linux system comes last (it is not on a Windows laptop, and Streamlit Cloud may have it)
FONT_CHOICES = [(ROOT / "assets" / "fonts" / "DejaVuSans.ttf", ROOT / "assets" / "fonts" / "DejaVuSans-Bold.ttf"),
                (WINDOWS / "arial.ttf", WINDOWS / "arialbd.ttf"),
                (WINDOWS / "segoeui.ttf", WINDOWS / "segoeuib.ttf"),
                (SYSTEM_DEJAVU / "DejaVuSans.ttf", SYSTEM_DEJAVU / "DejaVuSans-Bold.ttf")]

NAVY, ACCENT, INK, MUTED, LINE = "#0F2A6B", "#38BDF8", "#0F1B3D", "#5B6577", "#DDE3EC"
GREEN, AMBER, RED, BLUE = "#1F7A4D", "#8A6500", "#C0392B", "#0069A8"
FACT_FILL, EST_FILL = "#E4F3EA", "#FCF3D0"
STATUS_COLOUR = {"green": GREEN, "amber": AMBER, "red": RED}
LEFT, WIDTH, BOTTOM = 10, 190, 14                   # mm: left margin, content width, space kept free at the foot of a page
SUBSTITUTES = {"\u2212": "-", "\u00b7": "-", "\u2013": "-", "\u2019": "'", "\u00d7": "x", "\u20b9": "Rs "}


class PdfUnavailable(Exception):
    """fpdf2 or a usable Unicode font is missing: the page then gives the HTML file."""


# ---------------------------------------------------------------- the font
def font_chars(path: Path) -> set:
    """The characters a TrueType file can draw (its best cmap); an unreadable file draws none."""
    from fontTools.ttLib import TTFont, TTLibError
    try:
        return set(TTFont(str(path), lazy=True).getBestCmap())
    except (OSError, TTLibError, AttributeError, TypeError):
        return set()


def pick_font(choices=None):
    """(regular path, bold path, chars, rupee_ok) of the first font that has the middle dot and the minus sign, or None.

    A font that also has the rupee sign is taken in preference; one without it is used with 'Rs ' in the PDF.
    """
    try:
        import fontTools.ttLib  # noqa: F401  (fpdf2 needs it too; checked here so a missing package means 'no PDF')
    except ImportError as err:
        raise PdfUnavailable("fontTools is not installed") from err
    found = []
    for regular, bold in (FONT_CHOICES if choices is None else choices):
        if not (Path(regular).is_file() and Path(bold).is_file()):
            continue
        chars = font_chars(Path(regular))
        if all(ord(c) in chars for c in NEEDED):
            if ord(RUPEE) in chars:
                return Path(regular), Path(bold), chars, True
            found.append((Path(regular), Path(bold), chars, False))
    return found[0] if found else None


# ---------------------------------------------------------------- small helpers
def rgb(code: str) -> tuple:
    return tuple(int(code[i:i + 2], 16) for i in (1, 3, 5))


class Sheet:
    """One report being drawn: the pdf, the font facts and the little drawing moves the sections share."""

    def __init__(self, pdf, chars: set, rupee_ok: bool):
        self.pdf, self.chars, self.rupee_ok = pdf, chars, rupee_ok

    def clean(self, value) -> str:
        """Text for the page: the rupee sign becomes 'Rs ' when the font has none; a character the font lacks becomes ASCII."""
        out = []
        for ch in str(value):
            if ch == RUPEE and self.rupee_ok or ord(ch) in self.chars:
                out.append(ch)
            else:
                out.append(SUBSTITUTES.get(ch, "?"))
        return "".join(out)

    def font(self, size: float, bold: bool = False, colour: str = INK) -> None:
        self.pdf.set_font(FAMILY, "B" if bold else "", size)
        self.pdf.set_text_color(*rgb(colour))

    def lines(self, width: float, text: str) -> list:
        """The lines a wrapped text takes at the current font (a dry run, nothing is drawn)."""
        return self.pdf.multi_cell(width, 3, self.clean(text), align="L", dry_run=True, output="LINES") or [""]

    def text(self, x: float, y: float, width: float, height: float, text: str) -> float:
        """Wrapped text at (x, y); returns the y below it."""
        self.pdf.set_xy(x, y)
        self.pdf.multi_cell(width, height, self.clean(text), align="L", new_x="LEFT", new_y="NEXT")
        return self.pdf.get_y()

    def pill(self, x: float, y: float, label: str, fill: str, colour: str) -> float:
        """A small rounded tag (FACT, ESTIMATE, DEMO DATA); returns its width."""
        self.font(6, True, colour)
        width = self.pdf.get_string_width(label) + 3.2
        self.pdf.set_fill_color(*rgb(fill))
        self.pdf.rect(x, y, width, 3.6, "F", round_corners=True, corner_radius=1.8)
        self.pdf.set_xy(x, y)
        self.pdf.cell(width, 3.6, label, align="C")
        return width

    def badge(self, x: float, y: float, kind: str) -> float:
        est = kind == "ESTIMATE"
        return self.pill(x, y, str(kind), EST_FILL if est else FACT_FILL, AMBER if est else GREEN)

    def ensure(self, height: float) -> None:
        """Start a new page when the next block (with the heading that goes with it) does not fit on this one."""
        if self.pdf.get_y() + height > self.pdf.h - BOTTOM:
            self.pdf.add_page()

    def section(self, title: str, first_block: float) -> None:
        """A heading with an accent rule; it never stays alone at the foot of a page (the first block moves with it)."""
        self.ensure(8 + first_block)
        y = self.pdf.get_y() + 3
        self.font(7, True, MUTED)
        self.pdf.set_xy(LEFT, y)
        self.pdf.cell(WIDTH, 4, title.upper())
        self.pdf.set_draw_color(*rgb(ACCENT))
        self.pdf.set_line_width(0.5)
        self.pdf.line(LEFT, y + 4.6, LEFT + WIDTH, y + 4.6)
        self.pdf.set_y(y + 6.5)


# ---------------------------------------------------------------- the sections
def draw_header(sheet: Sheet, data: dict) -> None:
    """The navy band on the first page: title, who and when, and the DEMO DATA tag."""
    pdf, viewer = sheet.pdf, data["viewer"]
    pdf.set_fill_color(*rgb(NAVY))
    pdf.rect(0, 0, 210, 22, "F")
    sheet.font(15, True, "#FFFFFF")
    pdf.set_xy(LEFT, 4.5)
    pdf.cell(150, 7, sheet.clean(data["title"]))
    sheet.font(7.5, False, "#DCE6F5")
    pdf.set_xy(LEFT, 13)
    pdf.cell(170, 4, sheet.clean(f"{viewer['persona_name']} ({viewer['persona_code']}), {viewer['role']} \u00b7 "
                                 f"{html_report.period_text(data)}"))
    sheet.pill(LEFT + WIDTH - 22, 5, html_report.DEMO_TAG, EST_FILL, AMBER)
    pdf.set_y(24)


def figure_height(sheet: Sheet, figure: dict, width: float) -> float:
    sheet.font(6.5)
    return 17.6 + 3 * len(sheet.lines(width - 4, figure.get("caption") or ""))


def draw_figure(sheet: Sheet, figure: dict, x: float, y: float, width: float, height: float) -> None:
    """One impact figure: title, value and unit, FACT or ESTIMATE, caption."""
    pdf = sheet.pdf
    pdf.set_draw_color(*rgb(LINE))
    pdf.set_line_width(0.2)
    pdf.rect(x, y, width, height, "D", round_corners=True, corner_radius=1.5)
    sheet.font(6, True, MUTED)
    pdf.set_xy(x + 2, y + 1.8)
    pdf.cell(width - 4, 3, sheet.clean(figure["title"]).upper())
    sheet.font(12, True)
    value = sheet.clean(html_report.amount(figure["value"], figure["unit"]))
    wide = pdf.get_string_width(value)
    pdf.set_xy(x + 2, y + 5.2)
    pdf.cell(wide + 1, 6, value)
    if figure["value"] is not None:
        sheet.font(6.5, False, MUTED)
        pdf.set_xy(x + 3 + wide, y + 7.4)
        pdf.cell(20, 3, sheet.clean(figure["unit"]))
    sheet.badge(x + 2, y + 11.8, figure["kind"])
    sheet.font(6.5, False, MUTED)
    sheet.text(x + 2, y + 16.2, width - 4, 3, figure.get("caption") or "")


def draw_figures(sheet: Sheet, figures: list) -> None:
    """Three boxes a row; a row stays whole on its page."""
    width = (WIDTH - 8) / 3
    for start in range(0, len(figures), 3):
        row = figures[start:start + 3]
        height = max(figure_height(sheet, f, width) for f in row)
        sheet.ensure(height + 2)
        y = sheet.pdf.get_y()
        for i, figure in enumerate(row):
            draw_figure(sheet, figure, LEFT + i * (width + 4), y, width, height)
        sheet.pdf.set_y(y + height + 3)


def card_columns(card: dict) -> list:
    return [("WHY", card["why"]), ("SO WHAT", card["so_what"]), ("NOW WHAT", card["now_what"])]


def card_height(sheet: Sheet, card: dict) -> float:
    sheet.font(7.2)
    return 12.5 + 3.3 * max(len(sheet.lines((WIDTH - 5 - 8) / 3, text or "")) for _, text in card_columns(card))


def draw_card(sheet: Sheet, card: dict, height: float) -> None:
    """One root cause card: heading, value (coloured by its status) with its badge, then why, so what and now what."""
    pdf, y = sheet.pdf, sheet.pdf.get_y()
    pdf.set_draw_color(*rgb(LINE))
    pdf.set_line_width(0.2)
    pdf.rect(LEFT, y, WIDTH, height, "D", round_corners=True, corner_radius=1.5)
    value = "No data" if card["headline_value"] is None else exec_blocks.headline(card["headline_value"], card["headline_unit"])
    sheet.font(8.6, True)
    heading = sheet.clean(card["headline"])
    head_width = pdf.get_string_width(heading)
    pdf.set_xy(LEFT + 2.5, y + 2)
    pdf.cell(head_width + 2, 5, heading)
    sheet.font(10.5, True, STATUS_COLOUR.get(card.get("status"), INK))
    shown, x = sheet.clean(value), LEFT + 2.5 + head_width + 5
    pdf.set_xy(x, y + 1.7)
    pdf.cell(pdf.get_string_width(shown) + 1, 5.5, shown)
    sheet.badge(x + pdf.get_string_width(shown) + 3, y + 2.8, card["kind"])
    column = (WIDTH - 5 - 8) / 3
    for i, (label, text) in enumerate(card_columns(card)):
        cx = LEFT + 2.5 + i * (column + 4)
        sheet.font(6, True, BLUE)
        pdf.set_xy(cx, y + 8)
        pdf.cell(column, 3, label)
        sheet.font(7.2)
        sheet.text(cx, y + 11, column, 3.3, text or "")
    pdf.set_y(y + height + 2.5)


def draw_cards(sheet: Sheet, cards: list) -> None:
    for card in cards:
        height = card_height(sheet, card)
        sheet.ensure(height + 2)
        draw_card(sheet, card, height)


def action_height(sheet: Sheet, action: dict) -> float:
    sheet.font(8.4, True)
    return 4 + 3.8 * len(sheet.lines(WIDTH - 9, action["title"])) + 4


def draw_action(sheet: Sheet, action: dict, first: bool) -> None:
    """Rank, title, then owner, due date and the expected impact with its badge."""
    pdf, y = sheet.pdf, sheet.pdf.get_y()
    if not first:
        pdf.set_draw_color(*rgb(LINE))
        pdf.set_line_width(0.2)
        pdf.line(LEFT, y, LEFT + WIDTH, y)
    pdf.set_fill_color(*rgb(NAVY))
    pdf.ellipse(LEFT, y + 1.8, 5, 5, "F")
    sheet.font(7.5, True, "#FFFFFF")
    pdf.set_xy(LEFT, y + 1.8)
    pdf.cell(5, 5, str(action["rank"]), align="C")
    sheet.font(8.4, True)
    below = sheet.text(LEFT + 8, y + 1.5, WIDTH - 9, 3.8, action["title"])
    impact = action["expected_impact"]
    due = exec_blocks.day(action["due_date"]) if action.get("due_date") else html_report.NO_DATA
    shown = html_report.NO_DATA if impact["value"] is None else f"{html_report.amount(impact['value'], impact['unit'])} {impact['unit']}"
    lead = f"Owner: {action['owner_name']} \u00b7 Due {due} \u00b7 Expected impact: "
    sheet.font(7, False, MUTED)
    pdf.set_xy(LEFT + 8, below + 0.3)
    pdf.cell(pdf.get_string_width(sheet.clean(lead)) + 0.5, 3.4, sheet.clean(lead))
    sheet.font(7, True)
    pdf.cell(pdf.get_string_width(sheet.clean(shown)) + 2, 3.4, sheet.clean(shown))
    sheet.badge(pdf.get_x(), below + 0.4, impact["kind"])
    pdf.set_y(below + 5)


def draw_actions(sheet: Sheet, actions: list) -> None:
    if not actions:
        sheet.font(7.5, False, MUTED)
        sheet.text(LEFT, sheet.pdf.get_y(), WIDTH, 3.6, html_report.NO_ACTIONS)
        return
    for i, action in enumerate(actions):
        sheet.ensure(action_height(sheet, action) + 3)
        draw_action(sheet, action, i == 0)


def draw_method(sheet: Sheet, data: dict) -> None:
    """The method and assumptions text, then the demo note."""
    sheet.font(7.5)
    text = data["method_and_assumptions"]["text"]
    sheet.text(LEFT, sheet.pdf.get_y(), WIDTH, 3.7, "No data" if text is None else text)
    sheet.pdf.ln(2)
    sheet.font(6.8, False, MUTED)
    sheet.text(LEFT, sheet.pdf.get_y(), WIDTH, 3.4, data["demo_note"])


# ---------------------------------------------------------------- the document
def make_document(sheet_pdf_class):
    """The FPDF subclass: no header, a small footer with the page number."""
    class Document(sheet_pdf_class):
        title_text = ""

        def footer(self):
            self.set_y(-9)
            self.set_font(FAMILY, "", 6.5)
            self.set_text_color(*rgb(MUTED))
            self.cell(0, 4, f"{self.title_text}  |  page {self.page_no()} of {{nb}}", align="C")
    return Document


def build_pdf(data: dict) -> bytes:
    """The report as a PDF; PdfUnavailable when fpdf2 or a Unicode font with the needed characters is not there."""
    try:
        from fpdf import FPDF
    except ImportError as err:
        raise PdfUnavailable("fpdf2 is not installed") from err
    font = pick_font()
    if font is None:
        raise PdfUnavailable("no Unicode font with the middle dot and the minus sign was found")
    regular, bold, chars, rupee_ok = font
    pdf = make_document(FPDF)(orientation="P", unit="mm", format="A4")
    pdf.title_text = data["title"]
    try:
        pdf.add_font(FAMILY, "", str(regular))
        pdf.add_font(FAMILY, "B", str(bold))
    except Exception as err:                                  # fpdf2 raises its own error types for an unreadable font file
        raise PdfUnavailable(f"the font {regular.name} could not be loaded") from err
    pdf.set_auto_page_break(True, margin=BOTTOM)
    pdf.set_margins(LEFT, 10, LEFT)
    pdf.set_title(data["title"])
    pdf.alias_nb_pages()
    pdf.add_page()
    sheet = Sheet(pdf, chars, rupee_ok)
    draw_header(sheet, data)
    sheet.section("Impact figures", 22)
    draw_figures(sheet, data["impact_figures"])
    sheet.section("Root causes", card_height(sheet, data["cards"][0]) + 2 if data["cards"] else 0)
    draw_cards(sheet, data["cards"])
    sheet.section("Top actions", action_height(sheet, data["top_actions"][0]) + 3 if data["top_actions"] else 6)
    draw_actions(sheet, data["top_actions"])
    sheet.section("Method and assumptions", 14)
    draw_method(sheet, data)
    return bytes(pdf.output())


def page_count(pdf_bytes: bytes) -> int:
    """How many pages a PDF made by fpdf2 has."""
    return len(re.findall(rb"/Type\s*/Page\b", pdf_bytes))
