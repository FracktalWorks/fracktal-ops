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
import re
import smtplib
from email.message import EmailMessage
from email.utils import formataddr

from starlette.concurrency import run_in_threadpool

logger = logging.getLogger("uvicorn")


def send_email(
    *,
    to: str,
    subject: str,
    body: str,
    attachments: list[tuple[str, bytes, str]] | None = None,
    from_address: str | None = None,
    from_name: str | None = None,
    reply_to: str | None = None,
) -> bool:
    """
    attachments: list of (filename, content_bytes, mime_subtype) e.g.
    [("part.stl", stl_bytes, "octet-stream")].

    from_address/from_name/reply_to: per-call override of the identity this
    mail is sent as (added 2026-09-09 for the support@/no-reply@ split —
    see app/services/email_identity.py). All three default to the existing
    single SMTP_FROM/SMTP_FROM_NAME env vars when omitted, so no existing
    caller's behavior changes. The SMTP relay account (SMTP_USER) must be
    allowed to send as from_address — for a Workspace/365 relay that means
    from_address has to be a real mailbox or a configured alias on that
    account, not an arbitrary string.

    Returns True if actually sent via SMTP, False if it fell back to
    logging (SMTP_HOST unset) — callers use this to decide what to tell
    the user, not to treat a log-only send as a hard failure.
    """
    smtp_host = os.environ.get("SMTP_HOST")
    if not smtp_host:
        # One line: Cloud Logging makes every stderr line its own entry, so a
        # multi-line body arrived as separate Subtotal/Tax/Total entries.
        one_line_body = " | ".join(line.strip() for line in body.splitlines() if line.strip())
        # A logged link must not work: a resume link's token reopened the
        # customer's project for 7 days to anyone who could read the logs. A
        # quote link's claim code lets an account claim the quote.
        one_line_body = re.sub(r"((?:token|claim)=)[^\s|&]+", r"\1<redacted>", one_line_body)
        logger.warning(
            "SMTP_HOST not configured — logging email instead of sending. "
            f"To: {to} | Subject: {subject} | {one_line_body} "
            f"[{len(attachments or [])} attachment(s) omitted from log]"
        )
        return False

    smtp_port = int(os.environ.get("SMTP_PORT", "587"))
    smtp_user = os.environ.get("SMTP_USER")
    smtp_password = os.environ.get("SMTP_PASSWORD")
    resolved_from_address = from_address or os.environ.get("SMTP_FROM", smtp_user or "noreply@fracktal.in")
    resolved_from_name = from_name or os.environ.get("SMTP_FROM_NAME", "Fracktal Quotes")

    msg = EmailMessage()
    msg["Subject"] = subject
    msg["From"] = formataddr((resolved_from_name, resolved_from_address))
    msg["To"] = to
    if reply_to:
        msg["Reply-To"] = reply_to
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


async def send_email_async(
    *,
    to: str,
    subject: str,
    body: str,
    attachments: list[tuple[str, bytes, str]] | None = None,
    from_address: str | None = None,
    from_name: str | None = None,
    reply_to: str | None = None,
) -> bool:
    """
    Async-safe wrapper for send_email() — every real call site is an async
    FastAPI route handler, and smtplib is fully synchronous (blocking DNS
    + TCP + TLS handshake + the send itself, no native asyncio SMTP client
    in the stdlib). Calling send_email() directly with no await/offload
    would block this single-process event loop for the full SMTP round
    trip on every other in-flight request whenever the SMTP server is
    slow or unreachable. Routes through Starlette's threadpool instead.
    Prefer this over the sync send_email() from any async context; the
    sync version stays available for non-async callers (scripts, tests).
    """
    return await run_in_threadpool(
        send_email,
        to=to,
        subject=subject,
        body=body,
        attachments=attachments,
        from_address=from_address,
        from_name=from_name,
        reply_to=reply_to,
    )
