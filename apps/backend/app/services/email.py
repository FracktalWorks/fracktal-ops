"""
email.py — minimal, provider-agnostic transactional email.

Nothing in this codebase could send an email before this (confirmed by
grep — zero SMTP/Resend/SendGrid usage anywhere). This is deliberately
small: one send_email() function, SMTP-based (stdlib smtplib, no new
dependency), configured entirely via env vars. When those env vars aren't
set — true today, no real provider credentials exist yet — it logs the
full email content instead of failing, so every caller (this handoff,
and later order-confirmation/notification work) stays fully testable
without live credentials. Swap in a different provider later by changing
only this file; every caller goes through send_email().
"""

import logging
import os
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

logger = logging.getLogger("uvicorn")


def send_email(*, to: str, subject: str, body: str, attachments: list[tuple[str, bytes, str]] | None = None) -> bool:
    """
    attachments: list of (filename, content_bytes, mime_subtype) e.g.
    [("part.stl", stl_bytes, "octet-stream")].

    Returns True if actually sent via SMTP, False if it fell back to
    logging (SMTP_HOST unset) — callers use this to decide what to tell
    the user, not to treat a log-only send as a hard failure.
    """
    smtp_host = os.environ.get("SMTP_HOST")
    if not smtp_host:
        logger.warning(
            "SMTP_HOST not configured — logging email instead of sending. "
            f"To: {to} | Subject: {subject}\n{body}\n"
            f"[{len(attachments or [])} attachment(s) omitted from log]"
        )
        return False

    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER")
    smtp_password = os.environ.get("SMTP_PASSWORD")
    from_address = os.environ.get("SMTP_FROM", smtp_user or "noreply@fracktal.in")
    from_name = os.environ.get("SMTP_FROM_NAME", "Fracktal Quotes")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((from_name, from_address))
    msg["To"] = to
    msg.set_content(body)

    for filename, content, subtype in attachments or []:
        msg.add_attachment(content, maintype="application", subtype=subtype, filename=filename)

    try:
        with smtplib.SMTP(smtp_host, smtp_port, timeout=30) as server:
            server.starttls()
            if smtp_user and smtp_password:
                server.login(smtp_user, smtp_password)
            server.send_message(msg)
        return True
    except Exception as e:
        logger.error(f"Failed to send email to {to}: {e}")
        raise
