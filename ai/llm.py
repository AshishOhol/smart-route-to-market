"""One LLM entry point: complete(prompt, system) with groq | gemini | ollama | cortex (CONTRACT 3.10).

The configured LLM_MODE is tried first, then the other providers that are configured. Each provider is
retried once on an error, then the next one is tried. Keys and prompts are never logged.
"""
import contextvars
import logging
import re
import time
from contextlib import contextmanager

import requests

from core import db
from engine.errors import AIError

log = logging.getLogger("ai.llm")

DEFAULT_TIMEOUT_S = 60       # per request; a provider section can set `timeout`
DEFAULT_TIMEOUTS = {"ollama": 300}   # local models are slow on a laptop
DEFAULT_NUM_CTX = 8192
DEFAULT_TEMPERATURE = 0      # Groq and Ollama; Gemini gets none (Google: leave it at the default), Cortex none
DEFAULT_OLLAMA_SEED = 42
RETRY_PAUSE_S = 1.0          # pause before the one retry after a 5xx / network error
QUOTA_WAIT_S = 20.0          # pause before the one retry after HTTP 429 when the API gives no retry time
QUOTA_WAIT_MAX_S = 60.0
NO_RETRY = (400, 401, 403, 404)   # a retry cannot help: wrong model name, bad request, bad key
QUOTA_MESSAGE = "AI quota reached, try again in a minute."
ORDER = ["groq", "gemini", "ollama", "cortex"]
DEFAULT_MODELS = {"groq": "llama-3.3-70b-versatile", "gemini": "gemini-3.5-flash", "ollama": "llama3.1"}
# Gemini 3.x thinking is limited with generationConfig.thinkingConfig.thinkingLevel (docs: ai.google.dev thinking).
# 'minimal' is accepted by gemini-3.5-flash-lite, 3.6-flash, 3.1-flash-lite; NOT by gemini-3.8-flash or Gemini 4
# (set [gemini] thinking_level = "" to omit it for those).
DEFAULT_THINKING = "minimal"
# Question path only (ai.ask.ai_ask, A17): the local model first with a 45 s request cap, then Gemini with 20 s.
# The summary and Polish paths keep their own settings.
QUESTION_ORDER = ["ollama", "gemini"]
QUESTION_SLICES = {"ollama": 45, "gemini": 20}

LAST_PROVIDER = {"name": None}
_SLICES = contextvars.ContextVar("llm_time_slices", default=None)   # {provider: seconds}, set only by time_slices()
_ORDER = contextvars.ContextVar("llm_provider_order", default=None)  # [provider, ...], set only by provider_order()


class LLMUnavailable(AIError):
    """Every configured provider failed (or none is configured); the message names no model text."""


class ProviderError(Exception):
    """One provider failed; the message never contains a key. `status` is the HTTP status when there was one."""

    def __init__(self, message: str, status=None, retry_after=None, timeout=False):
        super().__init__(message)
        self.status, self.retry_after, self.timeout = status, retry_after, timeout   # timeout: also no connection


def _section(name: str) -> dict:
    value = db.get_secret(name, {})
    return value if isinstance(value, dict) else {}


def _mode() -> str:
    return str(db.get_secret("LLM_MODE", "groq")).strip().lower()


def configured(provider: str) -> bool:
    """True when the provider has what it needs (a key, a host, or Snowflake mode for cortex)."""
    if provider in ("groq", "gemini"):
        return bool(str(_section(provider).get("api_key", "")).strip())
    if provider == "ollama":
        return bool(str(_section("ollama").get("host", "")).strip())
    if provider == "cortex":
        return db.get_mode() == "snowflake"
    return False


def chain() -> list:
    """Providers to try, in order: the chosen LLM_MODE first, then the rest; unconfigured ones are skipped.

    Inside provider_order() the listed providers come first, in that order, then the rest as usual.
    """
    first = _mode()
    names = ([first] if first in ORDER else []) + [p for p in ORDER if p != first]
    preferred = [p for p in (_ORDER.get() or []) if p in ORDER]
    names = preferred + [p for p in names if p not in preferred]
    return [p for p in names if configured(p)]


def _scrub(text: str) -> str:
    """Remove every configured API key from a text before it is shown or logged."""
    for name in ("groq", "gemini"):
        key = str(_section(name).get("api_key", "")).strip()
        if key:
            text = text.replace(key, "***")
    return text


def _retry_after(resp):
    """Seconds the API asks us to wait (Retry-After header, or 'retry in 20.5s' / retryDelay in the body), else None."""
    header = resp.headers.get("Retry-After", "")
    if header.strip().isdigit():
        return float(header)
    match = re.search(r"retry in ([\d.]+)\s*s|\"retryDelay\":\s*\"([\d.]+)s\"", resp.text)
    if match:
        return float(match.group(1) or match.group(2))
    return None


def _number(provider: str, key: str, default=None):
    """A positive number from the provider's secrets section (default when unset); ProviderError when it is not one."""
    raw = _section(provider).get(key)
    if raw is None or str(raw).strip() == "":
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ProviderError(f"{provider}: [{provider}] {key} must be a number") from None
    if value <= 0:
        raise ProviderError(f"{provider}: [{provider}] {key} must be greater than 0")
    return int(value) if value == int(value) else value


def _temperature(provider: str):
    """[<provider>] temperature (0 to 2), else DEFAULT_TEMPERATURE. 0 is allowed."""
    raw = _section(provider).get("temperature")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_TEMPERATURE
    try:
        value = float(raw)
    except (TypeError, ValueError):
        raise ProviderError(f"{provider}: [{provider}] temperature must be a number") from None
    if not 0 <= value <= 2:
        raise ProviderError(f"{provider}: [{provider}] temperature must be between 0 and 2")
    return int(value) if value == int(value) else value


def _seed(provider: str) -> int:
    """[<provider>] seed (a whole number, 0 allowed), else DEFAULT_OLLAMA_SEED."""
    raw = _section(provider).get("seed")
    if raw is None or str(raw).strip() == "":
        return DEFAULT_OLLAMA_SEED
    try:
        return int(float(raw))
    except (TypeError, ValueError):
        raise ProviderError(f"{provider}: [{provider}] seed must be a number") from None


@contextmanager
def provider_order(names: list):
    """Inside this block (this thread only), try these providers first, in this order; other calls are unchanged."""
    token = _ORDER.set(list(names))
    try:
        yield
    finally:
        _ORDER.reset(token)


@contextmanager
def question_path():
    """Inside this block (this thread only): the question-path provider order and time slices."""
    with provider_order(QUESTION_ORDER), time_slices(QUESTION_SLICES):
        yield


@contextmanager
def time_slices(seconds: dict):
    """Inside this block (this thread only), cap the request timeout of the named providers; other calls are unchanged."""
    token = _SLICES.set(dict(seconds))
    try:
        yield
    finally:
        _SLICES.reset(token)


def _timeout(provider: str):
    """Request timeout in seconds: [<provider>] timeout, else the provider default (ollama 300, others 60).

    Inside time_slices() the named provider gets the smaller of that and its slice.
    """
    base = _number(provider, "timeout", DEFAULT_TIMEOUTS.get(provider, DEFAULT_TIMEOUT_S))
    cap = (_SLICES.get() or {}).get(provider)
    return min(base, cap) if cap else base


def _post(provider: str, url: str, headers: dict, body: dict) -> dict:
    """POST JSON. On failure raise ProviderError with the HTTP status and the (key-free) response body."""
    try:
        resp = requests.post(url, headers=headers, json=body, timeout=_timeout(provider))
    except requests.Timeout:
        raise ProviderError(f"{provider}: Timeout", timeout=True) from None
    except requests.ConnectionError:
        raise ProviderError(f"{provider}: ConnectionError", timeout=True) from None
    except requests.RequestException as err:
        raise ProviderError(f"{provider}: {type(err).__name__}") from None
    if not resp.ok:
        raise ProviderError(_scrub(f"{provider}: HTTP {resp.status_code} {resp.text[:300]}"),
                            status=resp.status_code, retry_after=_retry_after(resp))
    try:
        return resp.json()
    except ValueError:
        raise ProviderError(f"{provider}: response was not JSON") from None


def _groq(prompt: str, system) -> str:
    cfg = _section("groq")
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    data = _post("groq", "https://api.groq.com/openai/v1/chat/completions",
                 {"Authorization": f"Bearer {cfg['api_key']}"},
                 {"model": cfg.get("model") or DEFAULT_MODELS["groq"], "messages": msgs,
                  "temperature": _temperature("groq")})
    return data["choices"][0]["message"]["content"]


def _gemini(prompt: str, system) -> str:
    cfg = _section("gemini")
    model = cfg.get("model") or DEFAULT_MODELS["gemini"]
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}]}      # no temperature: the default (1.0) is advised
    level = str(cfg.get("thinking_level", DEFAULT_THINKING)).strip()
    if level:
        body["generationConfig"] = {"thinkingConfig": {"thinkingLevel": level}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    data = _post("gemini", f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                 {"x-goog-api-key": cfg["api_key"]}, body)
    return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])


def _ollama(prompt: str, system) -> str:
    cfg = _section("ollama")
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    options = {"temperature": _temperature("ollama"), "seed": _seed("ollama"),
               "num_ctx": _number("ollama", "num_ctx", DEFAULT_NUM_CTX)}
    if _number("ollama", "num_predict"):
        options["num_predict"] = _number("ollama", "num_predict")
    body = {"model": cfg.get("model") or DEFAULT_MODELS["ollama"], "messages": msgs, "stream": False,
            "options": options}
    if str(cfg.get("keep_alive", "")).strip():
        body["keep_alive"] = cfg["keep_alive"]          # e.g. "30m" or -1; a top-level field in the Ollama API
    data = _post("ollama", str(cfg["host"]).rstrip("/") + "/api/chat", {}, body)
    return data["message"]["content"]


def _cortex(prompt: str, system) -> str:
    """SNOWFLAKE.CORTEX.COMPLETE through core.db (only when DB_MODE=snowflake)."""
    if db.get_mode() != "snowflake":
        raise ProviderError("cortex: needs DB_MODE=snowflake")
    model = str(_section("cortex").get("model") or "llama3.1-70b")
    text = (system + "\n\n" if system else "") + prompt
    try:
        df = db.query("SELECT SNOWFLAKE.CORTEX.COMPLETE(?, ?) AS answer", [model, text])
    except Exception as err:  # connector errors differ by version; keep only the type name
        raise ProviderError(f"cortex: {type(err).__name__}") from None
    return str(df.iloc[0]["answer"])


CALLERS = {"groq": _groq, "gemini": _gemini, "ollama": _ollama, "cortex": _cortex}


def _pause_for(err: ProviderError) -> float:
    """429: the API's retry time (else ~20 s, at most 60 s). Other errors: a short pause."""
    if err.status == 429:
        return min(err.retry_after if err.retry_after else QUOTA_WAIT_S, QUOTA_WAIT_MAX_S)
    return RETRY_PAUSE_S


def _try(provider: str, prompt: str, system) -> str:
    """Call one provider. 400/401/403/404, timeouts and connection errors fail at once; 429 waits; others retry once."""
    last = None
    for attempt in (1, 2):
        try:
            text = CALLERS[provider](prompt, system)
            if text and text.strip():
                return text.strip()
            last = ProviderError(f"{provider}: empty answer")
        except ProviderError as err:
            last = err
        except (KeyError, IndexError, TypeError):
            last = ProviderError(f"{provider}: unexpected response")
        log.warning("LLM provider failed (attempt %s): %s", attempt, last)
        if last.status in NO_RETRY or last.timeout:      # timeout / no connection: go to the next provider
            break
        if attempt == 1:
            time.sleep(_pause_for(last))
    raise last


def complete(prompt: str, system=None) -> str:
    """Return the model's text. Raises LLMUnavailable (an AIError) when no provider is configured or all of them fail."""
    providers = chain()
    if not providers:
        raise LLMUnavailable("No AI provider is configured. In secrets.toml add an api_key under [groq] or [gemini], "
                       "a host under [ollama], or set DB_MODE = \"snowflake\" to use cortex.")
    errors = []
    for provider in providers:
        try:
            text = _try(provider, prompt, system)
            LAST_PROVIDER["name"] = provider
            return text
        except ProviderError as err:
            errors.append(err)
    if any(e.status == 429 for e in errors):
        raise LLMUnavailable(QUOTA_MESSAGE)
    raise LLMUnavailable("The AI service is unavailable (" + "; ".join(str(e) for e in errors) + ").")


def provider_name() -> str:
    """Provider that answered last (for AI_SUMMARY.provider)."""
    return LAST_PROVIDER["name"] or _mode()
