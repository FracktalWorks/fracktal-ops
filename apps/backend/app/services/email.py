"""
email.py — provider-agnostic transactional email.

Every caller goes through send_email()/send_email_async(); which service
actually delivers is chosen once, from the environment, by
get_email_provider():

- ``SmtpProvider``      — default when ``EMAIL_PROVIDER`` is unset (or ``smtp``)
  and ``SMTP_HOST`` is set. Any SMTP relay (SES, Workspace relay, etc.).
- ``BrevoApiProvider``  — used ONLY when explicitly selected via
  ``EMAIL_PROVIDER=brevo`` and ``BREVO_API_KEY`` is set. Never selected
  implicitly just because ``BREVO_API_KEY`` exists in the environment.
- ``LogOnlyProvider``   — ``EMAIL_PROVIDER=log``, or unconfigured local/test
  environment (``EMAIL_PROVIDER`` unset and ``SMTP_HOST`` unset). Logs the
  email and reports it as not sent, so no caller ever claims an email went out.

When an explicit provider is selected (``smtp``, ``brevo``) without usable
configuration, or an unsupported ``EMAIL_PROVIDER`` is given,
``get_email_provider()`` raises ``EmailDeliveryUnavailable`` so durable
deliveries retry rather than being silently marked ``logged_only``.

Adding a provider means one new EmailProvider subclass and one branch in
get_email_provider(); callers don't change.
"""

import base64
import logging
import os
import re
import smtplib
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from email.message import EmailMessage
from email.utils import formataddr
from typing import Optional

import httpx
from starlette.concurrency import run_in_threadpool

logger = logging.getLogger("uvicorn")

DEFAULT_FROM_ADDRESS = "noreply@fracktal.in"
DEFAULT_FROM_NAME = "Fracktal Quotes"


@dataclass(frozen=True)
class OutgoingEmail:
    to: str
    subject: str
    body: str
    from_address: str
    from_name: str
    reply_to: Optional[str] = None
    # (filename, content_bytes, mime_subtype), e.g. ("invoice.pdf", b"...", "pdf")
    attachments: list[tuple[str, bytes, str]] = field(default_factory=list)


@dataclass(frozen=True)
class SendResult:
    sent: bool
    provider: str
    message_id: Optional[str] = None


class EmailDeliveryUnavailable(Exception):
    """A network-level failure reaching the provider; safe to retry."""


class EmailProvider(ABC):
    name: str = "base"

    @abstractmethod
    def send(self, email: OutgoingEmail) -> SendResult:
        """Deliver one email. Raises on failure; never reports a failed send as sent."""


class LogOnlyProvider(EmailProvider):
    name = "log"

    def send(self, email: OutgoingEmail) -> SendResult:
        # One line: Cloud Logging makes every stderr line its own entry, so a
        # multi-line body arrived as separate Subtotal/Tax/Total entries.
        one_line_body = " | ".join(line.strip() for line in email.body.splitlines() if line.strip())
        # A logged link must not work: a resume link's token reopened the
        # customer's project for 7 days to anyone who could read the logs.
        one_line_body = re.sub(r"(token=)[^\s|&]+", r"\1<redacted>", one_line_body)
        one_line_body = re.sub(r"(sig=)[^\s|&]+", r"\1<redacted>", one_line_body)
        logger.warning(
            "No email provider configured — logging email instead of sending. "
            f"To: {email.to} | Subject: {email.subject} | {one_line_body} "
            f"[{len(email.attachments)} attachment(s) omitted from log]"
        )
        return SendResult(sent=False, provider=self.name)


class SmtpProvider(EmailProvider):
    name = "smtp"

    def __init__(self, host: str, port: int, user: Optional[str], password: Optional[str]):
        self.host, self.port, self.user, self.password = host, port, user, password

    def send(self, email: OutgoingEmail) -> SendResult:
        msg = EmailMessage()
        msg["Subject"] = email.subject
        msg["From"] = formataddr((email.from_name, email.from_address))
        msg["To"] = email.to
        if email.reply_to:
            msg["Reply-To"] = email.reply_to
        msg.set_content(email.body)
        for filename, content, subtype in email.attachments:
            msg.add_attachment(content, maintype="application", subtype=subtype, filename=filename)

        with smtplib.SMTP(self.host, self.port, timeout=30) as server:
            server.starttls()
            if self.user and self.password:
                server.login(self.user, self.password)
            server.send_message(msg)
        return SendResult(sent=True, provider=self.name, message_id=msg.get("Message-ID"))


class BrevoApiProvider(EmailProvider):
    """Brevo transactional email API (POST /v3/smtp/email)."""

    name = "brevo"
    ENDPOINT = "https://api.brevo.com/v3/smtp/email"

    def __init__(self, api_key: str, timeout_seconds: float = 30.0):
        self.api_key = api_key
        self.timeout_seconds = timeout_seconds

    def build_payload(self, email: OutgoingEmail) -> dict:
        payload: dict = {
            "sender": {"email": email.from_address, "name": email.from_name},
            "to": [{"email": email.to}],
            "subject": email.subject,
            "textContent": email.body,
        }
        if email.reply_to:
            payload["replyTo"] = {"email": email.reply_to}
        if email.attachments:
            payload["attachment"] = [
                {"name": filename, "content": base64.b64encode(content).decode("ascii")}
                for filename, content, _subtype in email.attachments
            ]
        return payload

    def send(self, email: OutgoingEmail) -> SendResult:
        try:
            response = httpx.post(
                self.ENDPOINT,
                json=self.build_payload(email),
                headers={"api-key": self.api_key, "accept": "application/json"},
                timeout=self.timeout_seconds,
            )
        except httpx.TransportError as err:
            raise EmailDeliveryUnavailable(f"Brevo unreachable: {err}") from err
        # Raises httpx.HTTPStatusError: 429/5xx are retried by the
        # notification dispatcher, other 4xx (bad sender, bad address) aren't.
        response.raise_for_status()
        return SendResult(sent=True, provider=self.name, message_id=(response.json() or {}).get("messageId"))


def _build_smtp_provider() -> SmtpProvider:
    smtp_host = os.environ.get("SMTP_HOST", "").strip()
    if not smtp_host:
        raise EmailDeliveryUnavailable("EMAIL_PROVIDER=smtp is set but SMTP_HOST is missing.")

    raw_port = os.environ.get("SMTP_PORT", "587").strip() or "587"
    try:
        smtp_port = int(raw_port)
    except ValueError as err:
        raise EmailDeliveryUnavailable(f"Invalid SMTP_PORT value: {raw_port!r}.") from err

    smtp_user = os.environ.get("SMTP_USER")
    smtp_password = os.environ.get("SMTP_PASSWORD")
    has_user = bool(smtp_user and smtp_user.strip())
    has_password = bool(smtp_password and smtp_password.strip())
    if has_user != has_password:
        raise EmailDeliveryUnavailable(
            "Incomplete SMTP credentials: both SMTP_USER and SMTP_PASSWORD must be set together."
        )

    return SmtpProvider(smtp_host, smtp_port, smtp_user, smtp_password)


def get_email_provider() -> EmailProvider:
    forced = os.environ.get("EMAIL_PROVIDER", "").strip().lower()
    api_key = os.environ.get("BREVO_API_KEY", "").strip()
    smtp_host = os.environ.get("SMTP_HOST", "").strip()

    if forced == "log":
        return LogOnlyProvider()

    if forced == "brevo":
        if api_key:
            return BrevoApiProvider(api_key)
        logger.error("EMAIL_PROVIDER=brevo is set but BREVO_API_KEY is missing.")
        raise EmailDeliveryUnavailable("EMAIL_PROVIDER=brevo is set but BREVO_API_KEY is missing.")

    if forced == "smtp":
        try:
            return _build_smtp_provider()
        except EmailDeliveryUnavailable as err:
            logger.error(str(err))
            raise

    if forced == "":
        if smtp_host:
            return _build_smtp_provider()
        if os.environ.get("K_SERVICE", "").strip():
            logger.error(
                "EMAIL_PROVIDER is unset and SMTP_HOST is missing in Cloud Run (K_SERVICE set); "
                "refusing to silently fall back to LogOnlyProvider."
            )
            raise EmailDeliveryUnavailable(
                "EMAIL_PROVIDER is unset and SMTP_HOST is missing in Cloud Run environment."
            )
        if api_key:
            logger.warning(
                "BREVO_API_KEY is set without EMAIL_PROVIDER=brevo and SMTP_HOST is unset; "
                "logging emails instead (Brevo is never selected implicitly)."
            )
        return LogOnlyProvider()

    logger.error(f"Unsupported EMAIL_PROVIDER={forced!r}.")
    raise EmailDeliveryUnavailable(f"Unsupported EMAIL_PROVIDER={forced!r}.")


def deliver(
    *,
    to: str,
    subject: str,
    body: str,
    attachments: list[tuple[str, bytes, str]] | None = None,
    from_address: str | None = None,
    from_name: str | None = None,
    reply_to: str | None = None,
) -> SendResult:
    """Send one email through the configured provider and return what happened."""
    email = OutgoingEmail(
        to=to,
        subject=subject,
        body=body,
        from_address=from_address or os.environ.get("SMTP_FROM") or os.environ.get("SMTP_USER") or DEFAULT_FROM_ADDRESS,
        from_name=from_name or os.environ.get("SMTP_FROM_NAME", DEFAULT_FROM_NAME),
        reply_to=reply_to,
        attachments=list(attachments or []),
    )
    provider = get_email_provider()
    try:
        return provider.send(email)
    except Exception as e:
        logger.error(f"Failed to send email to {to} via {provider.name}: {e}")
        raise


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
    mail is sent as (see app/services/email_identity.py). They default to
    SMTP_FROM/SMTP_FROM_NAME. The provider must be allowed to send as
    from_address: for Brevo that means the domain (fracktal.in) is
    authenticated in Brevo, or the address is a verified sender there.

    Returns True if actually sent, False if no provider is configured and the
    email was only logged -- callers use this to decide what to tell the
    user, not to treat a log-only send as a hard failure. Raises on a real
    delivery failure.
    """
    return deliver(
        to=to,
        subject=subject,
        body=body,
        attachments=attachments,
        from_address=from_address,
        from_name=from_name,
        reply_to=reply_to,
    ).sent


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
    Async-safe wrapper for send_email(): every provider call is blocking
    network I/O (smtplib, or a synchronous HTTP request), so it runs in
    Starlette's threadpool instead of stalling the event loop for every
    other in-flight request.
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
