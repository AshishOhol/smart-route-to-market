"""Email: Gmail SMTP from secrets; every mail is routed to EMAIL_ROUTE_TO (CONTRACT 1.8). No Streamlit imports."""
import smtplib
from email.message import EmailMessage

from core import db
from engine import clock
from engine._util import bump, fetch_one, insert_once, next_id


def _smtp_config():
    """Return the SMTP settings dict, or None if not configured (host, port, user, app_password, route_to)."""
    section = db.get_secret("smtp", {}) or {}
    route_to = db.get_secret("EMAIL_ROUTE_TO") or section.get("demo_inbox")
    user, password = section.get("user"), section.get("app_password")
    if not (user and password and route_to):
        return None
    return {"host": section.get("host") or "smtp.gmail.com", "port": int(section.get("port") or 587),
            "user": user, "app_password": password, "route_to": route_to}


def _route_to() -> str:
    """The one test inbox all demo mail goes to (None when not set)."""
    section = db.get_secret("smtp", {}) or {}
    return db.get_secret("EMAIL_ROUTE_TO") or section.get("demo_inbox")


def _deliver(cfg: dict, subject: str, body: str) -> None:
    """Send one message through Gmail SMTP (STARTTLS)."""
    msg = EmailMessage()
    msg["From"], msg["To"], msg["Subject"] = cfg["user"], cfg["route_to"], subject
    msg.set_content(body)
    with smtplib.SMTP(cfg["host"], cfg["port"], timeout=20) as server:
        server.starttls()
        server.login(cfg["user"], cfg["app_password"])
        server.send_message(msg)


def send_email(trigger_type, trigger_ref, to_persona, subject, body) -> dict:
    """Log and send one email to the test inbox; Skipped if SMTP is not configured, Failed with the error text.

    Idempotent per (trigger_type, trigger_ref, recipient): a repeat returns the existing row.
    """
    existing = fetch_one("SELECT email_id, status, error FROM APP.EMAIL_LOG WHERE trigger_type = ? "
                         "AND trigger_ref = ? AND intended_to_persona = ?", [trigger_type, trigger_ref, to_persona])
    if existing:
        bump("duplicates_skipped")
        return {**existing, "created": False}
    person = fetch_one("SELECT persona_name, email FROM CORE.HIERARCHY_MASTER WHERE persona_code = ?", [to_persona])
    intended = person["email"] if person else None
    full_body = f"[Demo email - intended for {person['persona_name'] if person else to_persona} <{intended}>]\n\n{body}"
    status, error = _send_status(subject, full_body)
    email_id = next_id("EM", "APP.EMAIL_LOG", "email_id")
    insert_once("APP.EMAIL_LOG", {
        "email_id": email_id, "created_at": clock.now(), "trigger_type": trigger_type, "trigger_ref": trigger_ref,
        "intended_to_persona": to_persona, "intended_to_email": intended, "routed_to_email": _route_to(),
        "subject": subject, "body": full_body, "status": status, "error": error},
        ["trigger_type", "trigger_ref", "intended_to_persona"])
    bump(f"email_{status}")
    return {"email_id": email_id, "status": status, "error": error, "created": True}


def _send_status(subject, body):
    """Try to deliver; return (status, error) where status is Sent | Skipped | Failed."""
    mode = str(db.get_secret("EMAIL_MODE", "smtp")).lower()
    if mode != "smtp":
        return "Skipped", f"EMAIL_MODE={mode} is not built yet"
    try:
        cfg = _smtp_config()
    except (ValueError, TypeError) as err:                # e.g. smtp.port is not a number
        return "Failed", _short(f"bad SMTP settings ({type(err).__name__}: {err})")
    if cfg is None:
        return "Skipped", "SMTP not configured (user, app_password and EMAIL_ROUTE_TO needed)"
    try:
        _deliver(cfg, subject, body)
        return "Sent", None
    except (smtplib.SMTPException, OSError, ValueError, TypeError) as err:   # bad host/port, timeout, refused; never raise into a page
        return "Failed", _short(f"{type(err).__name__}: {err}")


def _short(text: str) -> str:
    """Cut an error text to one short line (never holds the password: only exception messages go in)."""
    return " ".join(str(text).split())[:200]
