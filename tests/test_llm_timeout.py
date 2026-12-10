"""Polish time slices: a slow Ollama is cut after its slice and Gemini answers; summary and questions keep their timeouts.

No real model calls and no secrets: requests.post is a fake with a simulated clock (a request slower than its timeout
raises requests.Timeout after `timeout` simulated seconds), and the provider sections are fixed in the test.
"""
import threading

import pytest
import requests

from ai import llm, polish

SECTIONS = {"ollama": {"host": "http://localhost:11434", "model": "qwen2.5:7b"},
            "gemini": {"api_key": "test-key", "model": "gemini-3.5-flash-lite"}}
GEMINI_REPLY = {"candidates": [{"content": {"parts": [{"text": "Hi Basava, can we talk today?"}]}}]}


class FakeResponse:
    ok, status_code, headers, text = True, 200, {}, ""

    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class FakeNet:
    """requests.post stand-in: each provider takes `delay` simulated seconds; records (provider, timeout) per request."""

    def __init__(self, ollama_delay, gemini_delay=3.0):
        self.delay = {"ollama": ollama_delay, "gemini": gemini_delay}
        self.calls, self.elapsed = [], 0.0

    def post(self, url, headers=None, json=None, timeout=None):
        provider = "ollama" if "11434" in url else "gemini"
        self.calls.append((provider, timeout))
        if self.delay[provider] > timeout:
            self.elapsed += timeout
            raise requests.Timeout()
        self.elapsed += self.delay[provider]
        if provider == "ollama":
            return FakeResponse({"message": {"content": "Hi Basava, can we talk?"}})
        return FakeResponse(GEMINI_REPLY)


@pytest.fixture(autouse=True)
def providers(monkeypatch):
    """LLM_MODE ollama with Gemini as the backup, Groq and Cortex off; no secrets file is read; no real pauses."""
    monkeypatch.setattr(llm, "_section", lambda name: dict(SECTIONS.get(name, {})))
    monkeypatch.setattr(llm, "_mode", lambda: "ollama")
    monkeypatch.setattr(llm.db, "get_mode", lambda: "duckdb")
    monkeypatch.setattr(llm.time, "sleep", lambda s: None)
    monkeypatch.setattr(polish, "fetch_one", lambda sql, params=None: {"persona_name": "Thanuja K"})
    monkeypatch.setattr(polish, "_universe", lambda: ["basava", "raj", "thanuja"])


def use(monkeypatch, net):
    monkeypatch.setattr(llm.requests, "post", net.post)
    return net


def test_a_slow_ollama_is_cut_after_its_slice_and_gemini_answers_within_15_s(monkeypatch):
    net = use(monkeypatch, FakeNet(ollama_delay=45))
    out = polish.polish_draft("Hi Basava, can we talk?", {}, "TS004")
    assert out == {"text": "Hi Basava, can we talk today?", "polished": True, "provider": "gemini"}
    assert net.calls == [("ollama", polish.POLISH_SLICES["ollama"]), ("gemini", polish.POLISH_SLICES["gemini"])]
    assert net.elapsed <= 15                                    # 10 s Ollama slice + 3 s Gemini


def test_a_fast_ollama_is_used_and_gemini_is_not_called(monkeypatch):
    net = use(monkeypatch, FakeNet(ollama_delay=6))
    out = polish.polish_draft("Hi Basava, can we talk?", {}, "TS004")
    assert out["polished"] is True and out["provider"] == "ollama"
    assert [p for p, _ in net.calls] == ["ollama"] and net.elapsed == 6


def test_slices_never_raise_a_timeout_that_is_set_lower_in_secrets(monkeypatch):
    sections = {**SECTIONS, "ollama": {**SECTIONS["ollama"], "timeout": 4}}
    monkeypatch.setattr(llm, "_section", lambda name: dict(sections.get(name, {})))
    with llm.time_slices({"ollama": 10}):
        assert llm._timeout("ollama") == 4


def test_summary_and_questions_keep_the_normal_timeouts_and_order(monkeypatch):
    """Plain llm.complete (what ai/summary.py and ai/ask.py call): Ollama gets 300 s, no slice, before and after a Polish."""
    net = use(monkeypatch, FakeNet(ollama_delay=45))
    assert llm.complete("summary prompt") == "Hi Basava, can we talk?"
    polish.polish_draft("Hi Basava, can we talk?", {}, "TS004")         # a Polish that fell to Gemini
    assert llm.complete("question prompt") == "Hi Basava, can we talk?"
    assert net.calls == [("ollama", 300), ("ollama", 10), ("gemini", 5), ("ollama", 300)]
    assert llm.chain() == ["ollama", "gemini"] and llm._timeout("ollama") == 300 and llm._timeout("gemini") == 60


def test_a_slice_in_one_thread_does_not_reach_a_summary_running_in_another():
    inside, seen = threading.Event(), {}

    def summary_thread():
        inside.wait(5)
        seen["ollama"] = llm._timeout("ollama")

    t = threading.Thread(target=summary_thread)
    with llm.time_slices(polish.POLISH_SLICES):
        t.start()
        inside.set()
        t.join(5)
        assert llm._timeout("ollama") == 10
    assert seen == {"ollama": 300} and llm._timeout("ollama") == 300
