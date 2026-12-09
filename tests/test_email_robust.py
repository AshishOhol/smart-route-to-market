"""Email never raises into a page: bad port, bad host, timeout, refused connection -> Failed + EMAIL_LOG; no password -> Skipped."""
import socket

import pytest

from core import db
from engine import emailer
from engine._util import fetch_one

GOOD = {"EMAIL_ROUTE_TO": "inbox@x.test", "smtp": {"user": "me@x.test", "app_password": "SECRET-PW", "host": "h", "port": 587}}


def _secrets(monkeypatch, values):
    monkeypatch.undo()                                    # drop the autouse "not configured" patch
    monkeypatch.setattr(db, "get_secret", lambda name, default=None: values.get(name, default))


def _send(ref):
    return emailer.send_email("Chat", ref, "DS005", "Hello", "Body")


def _logged(email_id):
    return fetch_one("SELECT status, error FROM APP.EMAIL_LOG WHERE email_id = ?", [email_id])


@pytest.mark.parametrize("port", ["abc", "58.7", "port"])
def test_bad_port_is_failed_with_a_short_reason(fresh_db, monkeypatch, port):
    _secrets(monkeypatch, {**GOOD, "smtp": {**GOOD["smtp"], "port": port}})
    r = _send("MS_BADPORT_" + port)
    assert r["status"] == "Failed" and "SMTP settings" in r["error"] and len(r["error"]) <= 200
    assert "SECRET-PW" not in r["error"]
    assert _logged(r["email_id"])["status"] == "Failed"


def test_bad_host_is_failed(fresh_db, monkeypatch):
    _secrets(monkeypatch, GOOD)

    def no_host(*a, **k):
        raise socket.gaierror(11001, "getaddrinfo failed")
    monkeypatch.setattr(emailer.smtplib, "SMTP", no_host)
    r = _send("MS_BADHOST")
    assert r["status"] == "Failed" and "gaierror" in r["error"]
    assert _logged(r["email_id"])["status"] == "Failed"


def test_timeout_is_failed(fresh_db, monkeypatch):
    _secrets(monkeypatch, GOOD)
    seen = {}

    def slow(host, port, timeout=None):
        seen["timeout"] = timeout
        raise socket.timeout("timed out")
    monkeypatch.setattr(emailer.smtplib, "SMTP", slow)
    r = _send("MS_TIMEOUT")
    assert seen["timeout"] == 20                          # the 20 s timeout is kept
    assert r["status"] == "Failed" and "timed out" in r["error"]


def test_refused_connection_is_failed_for_real(fresh_db, monkeypatch):
    _secrets(monkeypatch, {**GOOD, "smtp": {**GOOD["smtp"], "host": "127.0.0.1", "port": 1}})
    r = _send("MS_REFUSED")
    assert r["status"] == "Failed" and r["error"]


def test_missing_password_is_still_skipped(fresh_db, monkeypatch):
    _secrets(monkeypatch, {"EMAIL_ROUTE_TO": "inbox@x.test", "smtp": {"user": "me@x.test"}})
    r = _send("MS_NOPW")
    assert r["status"] == "Skipped" and "not configured" in r["error"]


def test_failed_send_is_idempotent_and_keeps_routing(fresh_db, monkeypatch):
    _secrets(monkeypatch, {**GOOD, "smtp": {**GOOD["smtp"], "port": "abc"}})
    first = _send("MS_IDEM")
    again = _send("MS_IDEM")
    assert again["created"] is False and again["email_id"] == first["email_id"]
    row = fetch_one("SELECT routed_to_email, intended_to_persona FROM APP.EMAIL_LOG WHERE email_id = ?", [first["email_id"]])
    assert row == {"routed_to_email": "inbox@x.test", "intended_to_persona": "DS005"}
