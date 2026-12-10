"""Polish order and time slices: Gemini first (5 s), Ollama as the backup (10 s); summary and questions keep theirs.

No real model calls and no secrets: requests.post is a fake with a simulated clock (a request slower than its timeout
raises requests.Timeout after `timeout` simulated seconds), and the provider sections are fixed in the test.
"""
import threading

import pytest
import requests

from ai import llm, polish

SECTIONS = {"ollama": {"host": "http://localhost:11434", "model": "qwen2.5:7b"},
            "gemini": {"api_key": "test-key", "model": "gemini-3.5-flash-lite"}}
OLLAMA_TEXT, GEMINI_TEXT = "Hi Basava, can we talk?", "Hi Basava, can we talk today?"
ORIGINAL = "Hi Basava, can we talk?"


class FakeResponse:
    def __init__(self, data, status=200):
        self.data, self.status_code, self.ok, self.headers = data, status, status < 400, {}
        self.text = "" if self.ok else "server error"

    def json(self):
        return self.data


class FakeNet:
    """requests.post stand-in: each provider takes `delay` simulated seconds (None = HTTP 500); records (provider, timeout)."""

    def __init__(self, gemini_delay=3.0, ollama_delay=6.0):
        self.delay = {"gemini": gemini_delay, "ollama": ollama_delay}
        self.calls, self.elapsed = [], 0.0

    def post(self, url, headers=None, json=None, timeout=None):
        provider = "ollama" if "11434" in url else "gemini"
        self.calls.append((provider, timeout))
        delay = self.delay[provider]
        if delay is None:
            return FakeResponse({}, status=500)
        if delay > timeout:
            self.elapsed += timeout
            raise requests.Timeout()
        self.elapsed += delay
        if provider == "ollama":
            return FakeResponse({"message": {"content": OLLAMA_TEXT}})
        return FakeResponse({"candidates": [{"content": {"parts": [{"text": GEMINI_TEXT}]}}]})


def set_sections(monkeypatch, sections):
    monkeypatch.setattr(llm, "_section", lambda name: dict(sections.get(name, {})))


@pytest.fixture(autouse=True)
def providers(monkeypatch):
    """LLM_MODE ollama with Gemini configured, Groq and Cortex off; no secrets file is read; no real pauses."""
    set_sections(monkeypatch, SECTIONS)
    monkeypatch.setattr(llm, "_mode", lambda: "ollama")
    monkeypatch.setattr(llm.db, "get_mode", lambda: "duckdb")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(polish, "fetch_one", lambda sql, params=None: {"persona_name": "Thanuja K"})
    monkeypatch.setattr(polish, "_universe", lambda: ["basava", "raj", "thanuja"])


def use(monkeypatch, net):
    monkeypatch.setattr(llm.requests, "post", net.post)
    return net


# ---------------------------------------------------------------- Polish: Gemini first, Ollama as the backup
def test_polish_asks_gemini_first_and_does_not_call_ollama_when_gemini_answers(monkeypatch):
    net = use(monkeypatch, FakeNet(gemini_delay=3))
    out = polish.polish_draft(ORIGINAL, {}, "TS004")
    assert out == {"text": GEMINI_TEXT, "polished": True, "provider": "gemini"}
    assert net.calls == [("gemini", polish.POLISH_SLICES["gemini"])] and net.elapsed == 3


def test_a_slow_gemini_is_cut_after_its_slice_and_ollama_answers_within_15_s(monkeypatch):
    net = use(monkeypatch, FakeNet(gemini_delay=30, ollama_delay=6))
    out = polish.polish_draft(ORIGINAL, {}, "TS004")
    assert out["polished"] is True and out["provider"] == "ollama" and out["text"] == OLLAMA_TEXT
    assert net.calls == [("gemini", 5), ("ollama", 10)] and net.elapsed <= 15          # 5 s Gemini slice + 6 s Ollama


def test_a_failing_gemini_is_retried_once_then_ollama_answers(monkeypatch):
    net = use(monkeypatch, FakeNet(gemini_delay=None, ollama_delay=6))
    out = polish.polish_draft(ORIGINAL, {}, "TS004")
    assert out["provider"] == "ollama" and [p for p, _ in net.calls] == ["gemini", "gemini", "ollama"]


def test_without_a_gemini_key_polish_goes_straight_to_ollama(monkeypatch):
    set_sections(monkeypatch, {**SECTIONS, "gemini": {"api_key": "", "model": "gemini-3.5-flash-lite"}})
    net = use(monkeypatch, FakeNet(ollama_delay=6))
    out = polish.polish_draft(ORIGINAL, {}, "TS004")
    assert out["provider"] == "ollama" and net.calls == [("ollama", 10)]


def test_when_both_fail_the_original_text_comes_back_unchanged(monkeypatch):
    net = use(monkeypatch, FakeNet(gemini_delay=30, ollama_delay=45))
    out = polish.polish_draft(ORIGINAL, {}, "TS004")
    assert out == {"text": ORIGINAL, "polished": False, "provider": None}
    assert net.calls == [("gemini", 5), ("ollama", 10)] and net.elapsed == 15


def test_slices_never_raise_a_timeout_that_is_set_lower_in_secrets(monkeypatch):
    set_sections(monkeypatch, {**SECTIONS, "ollama": {**SECTIONS["ollama"], "timeout": 4}})
    with llm.time_slices({"ollama": 10}):
        assert llm._timeout("ollama") == 4


# ---------------------------------------------------------------- summary and questions are unchanged
def test_summary_and_questions_keep_the_normal_order_and_timeouts(monkeypatch):
    """Plain llm.complete (what ai/summary.py and ai/ask.py call): Ollama first with 300 s, before and after a Polish."""
    net = use(monkeypatch, FakeNet(gemini_delay=3, ollama_delay=45))
    assert llm.complete("summary prompt") == OLLAMA_TEXT
    assert polish.polish_draft(ORIGINAL, {}, "TS004")["provider"] == "gemini"
    assert llm.complete("question prompt") == OLLAMA_TEXT
    assert net.calls == [("ollama", 300), ("gemini", 5), ("ollama", 300)]
    assert llm.chain() == ["ollama", "gemini"] and llm._timeout("ollama") == 300 and llm._timeout("gemini") == 60


def test_the_order_and_slices_end_with_the_block():
    with llm.provider_order(polish.POLISH_ORDER), llm.time_slices(polish.POLISH_SLICES):
        assert llm.chain() == ["gemini", "ollama"] and llm._timeout("gemini") == 5
    assert llm.chain() == ["ollama", "gemini"] and llm._timeout("gemini") == 60


def test_the_order_and_slices_do_not_reach_a_summary_running_in_another_thread():
    inside, seen = threading.Event(), {}

    def summary_thread():
        inside.wait(5)
        seen.update(chain=llm.chain(), ollama=llm._timeout("ollama"))

    t = threading.Thread(target=summary_thread)
    with llm.provider_order(polish.POLISH_ORDER), llm.time_slices(polish.POLISH_SLICES):
        t.start()
        inside.set()
        t.join(5)
        assert llm.chain() == ["gemini", "ollama"] and llm._timeout("ollama") == 10
    assert seen == {"chain": ["ollama", "gemini"], "ollama": 300}
