"""Number guard: LLM text may only contain numbers that are in the input data (CLAUDE.md feature 9)."""
import re

MONTHS = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
CODE = re.compile(r"\b[A-Za-z]{2,3}\d{3,7}\b")                    # DS006, OL000572, BT024, PH000800
ISO_DATE = re.compile(r"\b\d{4}-\d{2}(?:-\d{2})?\b")
DAY_MONTH = re.compile(rf"\b\d{{1,2}}(?:st|nd|rd|th)?\s+{MONTHS}\b|\b{MONTHS}\s+\d{{1,2}}\b", re.I)
YEAR = re.compile(r"\b20\d\d\b")
NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")
TOLERANCE = 0.05


def numbers_in(value) -> list:
    """Every numeric value in a nested dict / list (bools and strings are ignored)."""
    if isinstance(value, bool):
        return []
    if isinstance(value, (int, float)):
        return [float(value)]
    if isinstance(value, dict):
        return [n for v in value.values() for n in numbers_in(v)]
    if isinstance(value, (list, tuple)):
        return [n for v in value for n in numbers_in(v)]
    return []


def numbers_in_text(text: str) -> list:
    """Numbers written in the text, ignoring person/outlet codes, dates and the year."""
    for pattern in (CODE, ISO_DATE, DAY_MONTH, YEAR):
        text = pattern.sub(" ", text)
    found = []
    for raw in NUMBER.findall(text):
        try:
            found.append(float(raw.replace(",", "").rstrip(".")))
        except ValueError:
            continue
    return found


def _matches(n: float, allowed: list) -> bool:
    return any(abs(n - v) < TOLERANCE or n == round(v) for v in allowed)


def unknown_numbers(text: str, data) -> list:
    """Numbers in `text` that are not in `data` (a dict / list / extra numbers); empty list = text is clean."""
    allowed = numbers_in(data)
    bad = [n for n in numbers_in_text(text) if not _matches(n, allowed)]
    return [int(n) if n == int(n) else n for n in dict.fromkeys(bad)]
