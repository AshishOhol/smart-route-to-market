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
    """n equals an allowed value (within TOLERANCE, for rounding of the printed decimals); 17 does not match 17.4."""
    return any(abs(n - v) < TOLERANCE for v in allowed)


def unknown_numbers(text: str, data) -> list:
    """Numbers in `text` that are not in `data` (a dict / list / extra numbers); empty list = text is clean."""
    allowed = numbers_in(data)
    bad = [n for n in numbers_in_text(text) if not _matches(n, allowed)]
    return [int(n) if n == int(n) else n for n in dict.fromkeys(bad)]


# ---------------------------------------------------------------- per-entity check (summary bullets)
def _shown(n: float):
    return int(n) if n == int(n) else n


def _entity_numbers(numbers: dict, code: str):
    """Numbers of one DSR / TSE from the summary input, or None when the code is not an input key."""
    for group in ("dsrs", "tses", "reports"):
        if code in numbers.get(group, {}):
            return numbers_in(numbers[group][code])
    return None


def _common_numbers(numbers: dict) -> list:
    """Numbers any bullet may use: the team block and the top-level values (e.g. dsr_target_pct)."""
    top = [v for k, v in numbers.items() if k not in ("dsrs", "tses", "reports", "team")]
    return numbers_in(top) + numbers_in(numbers.get("team", {}))


def unknown_pairs(bullets: list, numbers: dict) -> list:
    """Problems per bullet, as sentences for the retry prompt; empty list = every number belongs where it is used.

    A bullet naming codes may use only those people's own numbers (numbers["dsrs"|"tses"][code]) plus team and
    top-level numbers; a bullet with no code only team and top-level numbers; a code that is not an input key is wrong.
    """
    common, problems = _common_numbers(numbers), []
    for bullet in bullets:
        codes = list(dict.fromkeys(c.upper() for c in CODE.findall(bullet)))
        known = [c for c in codes if _entity_numbers(numbers, c) is not None]
        problems += [f"{c} is not in the data" for c in codes if c not in known]
        allowed = common + [n for c in known for n in _entity_numbers(numbers, c)]
        owner = " or ".join(f"{c}'s" for c in known) if known else "a team number"
        for n in numbers_in_text(bullet):
            if not _matches(n, allowed):
                problems.append(f"{_shown(n)} is not {owner}")
    return list(dict.fromkeys(problems))
