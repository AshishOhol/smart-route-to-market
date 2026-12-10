"""AI polish of a rule-based draft (A11, CONTRACT 3.12): one LLM call, only on a button, never auto-sent.

The model may only reword. The result is rejected, and the rule text returned unchanged, when it adds a number, a name
or a person code that is not in the facts or the original text, when it is empty or much longer, when the model fails,
or when the whole call takes longer than POLISH_BUDGET_S seconds (the slow call is abandoned, never waited for).
"""
import logging
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout

from ai import guard, llm
from engine._util import fetch, fetch_one

POLISH_BUDGET_S = 60             # outer safety cap for the whole call (a quota wait can still be long)
POLISH_ORDER = ["gemini", "ollama"]           # Polish only: Gemini first (about 3 s), the local model as the backup
POLISH_SLICES = {"gemini": 5, "ollama": 10}   # Polish only: per-request timeouts, so Polish stays under about 15 s
MAX_GROWTH = 2.0                 # the polished text may be at most this many times as long as the original (plus 80 characters)
log = logging.getLogger("ai.polish")

SYSTEM = "You rewrite short workplace messages. You never add facts."
PROMPT = ("Rewrite this message from a sales manager so it sounds warm, clear and natural. Keep it to the same length or "
          "shorter, in plain English.\n"
          "Rules: keep every number and every name exactly as written. Do not add any number, date, name, person code, "
          "promise, deadline or reason that is not in the message. Do not add a signature or a greeting that is not there. "
          "Reply with the rewritten message only.\n\nMessage:\n{text}")


def _clean(raw: str) -> str:
    return " ".join(str(raw).strip().strip('"').strip().split())


def _universe() -> list:
    """Lower-case words of every person name (so an invented real name at the start of a sentence is caught too)."""
    return [w for r in fetch("SELECT persona_name FROM CORE.HIERARCHY_MASTER") for w in r["persona_name"].split()]


def _fallback(text: str, why: str) -> dict:
    log.info("Polish not used: %s", why)
    return {"text": text, "polished": False, "provider": None}


def _complete(text: str) -> str:
    """The model call with the Polish order and time slices (summary and questions keep the normal ones)."""
    with llm.provider_order(POLISH_ORDER), llm.time_slices(POLISH_SLICES):
        return llm.complete(PROMPT.format(text=text), SYSTEM)


def _call(text: str) -> str:
    """One model call in a worker thread, abandoned after the budget."""
    pool = ThreadPoolExecutor(max_workers=1)
    try:
        return pool.submit(_complete, text).result(timeout=POLISH_BUDGET_S)
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def polish_draft(text: str, facts: dict, sender_code: str) -> dict:
    """{text, polished, provider}: the reworded text when it passes the number and name guard, else the rule text."""
    if not text or not str(text).strip():
        return _fallback(text or "", "empty text")
    try:
        raw = _call(text)
    except FutureTimeout:
        return _fallback(text, f"over the {POLISH_BUDGET_S} second budget")
    except Exception as err:                                     # any provider failure: keep the rule text
        return _fallback(text, f"{type(err).__name__}")
    new = _clean(raw)
    sender = fetch_one("SELECT persona_name FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [sender_code])
    source = [text, facts or {}, sender["persona_name"] if sender else ""]
    if not new:
        return _fallback(text, "empty answer")
    if len(new) > MAX_GROWTH * len(text) + 80:
        return _fallback(text, "much longer than the original")
    if guard.unknown_numbers(new, [facts or {}, guard.numbers_in_text(text)]):
        return _fallback(text, "added a number")
    if guard.unknown_names(new, source, _universe()):
        return _fallback(text, "added a name or code")
    return {"text": new, "polished": True, "provider": llm.provider_name()}
