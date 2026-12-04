"""One LLM entry point: complete(prompt, system) with groq | gemini | ollama | cortex (CONTRACT 3.10).

The configured LLM_MODE is tried first, then the other providers that are configured. Each provider is
retried once on an error, then the next one is tried. Keys and prompts are never logged.
"""
import logging
import time

import requests

from core import db
from engine.errors import AIError

log = logging.getLogger("ai.llm")

TIMEOUT_S = 60
RETRY_PAUSE_S = 1.0
ORDER = ["groq", "gemini", "ollama", "cortex"]
DEFAULT_MODELS = {"groq": "llama-3.3-70b-versatile", "gemini": "gemini-2.0-flash", "ollama": "llama3.1"}

LAST_PROVIDER = {"name": None}


class ProviderError(Exception):
    """One provider failed; the message never contains a key."""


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
    """Providers to try, in order: the chosen LLM_MODE first, then the rest; unconfigured ones are skipped."""
    first = _mode()
    names = ([first] if first in ORDER else []) + [p for p in ORDER if p != first]
    return [p for p in names if configured(p)]


def _http_error(provider: str, err: Exception) -> ProviderError:
    """Turn a requests error into a short message without URL, headers or body."""
    code = getattr(getattr(err, "response", None), "status_code", None)
    return ProviderError(f"{provider}: HTTP {code}" if code else f"{provider}: {type(err).__name__}")


def _post(provider: str, url: str, headers: dict, body: dict) -> dict:
    try:
        resp = requests.post(url, headers=headers, json=body, timeout=TIMEOUT_S)
        resp.raise_for_status()
        return resp.json()
    except (requests.RequestException, ValueError) as err:
        raise _http_error(provider, err) from None


def _groq(prompt: str, system) -> str:
    cfg = _section("groq")
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    data = _post("groq", "https://api.groq.com/openai/v1/chat/completions",
                 {"Authorization": f"Bearer {cfg['api_key']}"},
                 {"model": cfg.get("model") or DEFAULT_MODELS["groq"], "messages": msgs, "temperature": 0.1})
    return data["choices"][0]["message"]["content"]


def _gemini(prompt: str, system) -> str:
    cfg = _section("gemini")
    model = cfg.get("model") or DEFAULT_MODELS["gemini"]
    body = {"contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {"temperature": 0.1}}
    if system:
        body["systemInstruction"] = {"parts": [{"text": system}]}
    data = _post("gemini", f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                 {"x-goog-api-key": cfg["api_key"]}, body)
    return "".join(p.get("text", "") for p in data["candidates"][0]["content"]["parts"])


def _ollama(prompt: str, system) -> str:
    cfg = _section("ollama")
    msgs = ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}]
    data = _post("ollama", str(cfg["host"]).rstrip("/") + "/api/chat", {},
                 {"model": cfg.get("model") or DEFAULT_MODELS["ollama"], "messages": msgs, "stream": False,
                  "options": {"temperature": 0.1}})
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


def _try(provider: str, prompt: str, system) -> str:
    """Call one provider; on error wait a moment and retry once, then raise ProviderError."""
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
        if attempt == 1:
            time.sleep(RETRY_PAUSE_S)
    raise last


def complete(prompt: str, system=None) -> str:
    """Return the model's text. Raises AIError when no provider is configured or all of them fail."""
    providers = chain()
    if not providers:
        raise AIError("No AI provider is configured. Add a Gemini or Groq key to secrets.toml.")
    errors = []
    for provider in providers:
        try:
            text = _try(provider, prompt, system)
            LAST_PROVIDER["name"] = provider
            return text
        except ProviderError as err:
            errors.append(str(err))
    raise AIError("The AI service is unavailable (" + "; ".join(errors) + ").")


def provider_name() -> str:
    """Provider that answered last (for AI_SUMMARY.provider)."""
    return LAST_PROVIDER["name"] or _mode()
