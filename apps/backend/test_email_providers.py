"""
app/services/email.py — which provider sends, and what each one does.

The provider is chosen from the environment (Brevo API, then SMTP, then
log-only), and a failed or log-only send is never reported as sent. Brevo
errors come back in the shapes the notification retry logic classifies:
network failures and 429/5xx are retried, other 4xx are not.
"""

import base64
import os
import unittest
from unittest.mock import MagicMock, patch

import httpx

from app.services import email
from app.services.email import (
    BrevoApiProvider,
    EmailDeliveryUnavailable,
    LogOnlyProvider,
    OutgoingEmail,
    SmtpProvider,
    get_email_provider,
)
from app.services.notifications.retry import is_retryable_error

CLEAN_ENV = {"EMAIL_PROVIDER": "", "BREVO_API_KEY": "", "SMTP_HOST": "", "SMTP_FROM": "", "SMTP_USER": ""}


def sample_email(**overrides):
    fields = dict(
        to="asha@example.com",
        subject="Order confirmed — FW-1",
        body="Hi Asha",
        from_address="3dprint@fracktal.in",
        from_name="Fracktal Works",
        reply_to="3dprint@fracktal.in",
        attachments=[("invoice-FW-1.pdf", b"%PDF-1", "pdf")],
    )
    fields.update(overrides)
    return OutgoingEmail(**fields)


class ChoosingTheProvider(unittest.TestCase):
    def provider(self, **env):
        with patch.dict(os.environ, {**CLEAN_ENV, **env}):
            return get_email_provider()

    def test_nothing_configured_only_logs(self):
        self.assertIsInstance(self.provider(), LogOnlyProvider)

    def test_a_brevo_key_uses_the_brevo_api(self):
        self.assertIsInstance(self.provider(BREVO_API_KEY="xkeysib-1"), BrevoApiProvider)

    def test_brevo_wins_over_smtp_when_both_are_set(self):
        self.assertIsInstance(self.provider(BREVO_API_KEY="xkeysib-1", SMTP_HOST="smtp-relay.brevo.com"), BrevoApiProvider)

    def test_smtp_host_alone_uses_smtp(self):
        self.assertIsInstance(self.provider(SMTP_HOST="smtp-relay.brevo.com"), SmtpProvider)

    def test_email_provider_can_force_smtp_or_log(self):
        both = dict(BREVO_API_KEY="xkeysib-1", SMTP_HOST="smtp-relay.brevo.com")
        self.assertIsInstance(self.provider(EMAIL_PROVIDER="smtp", **both), SmtpProvider)
        self.assertIsInstance(self.provider(EMAIL_PROVIDER="log", **both), LogOnlyProvider)

    def test_a_forced_provider_without_credentials_falls_back_to_logging(self):
        self.assertIsInstance(self.provider(EMAIL_PROVIDER="brevo"), LogOnlyProvider)


class TheBrevoProvider(unittest.TestCase):
    def test_the_request_carries_sender_recipient_reply_to_and_attachment(self):
        payload = BrevoApiProvider("k").build_payload(sample_email())
        self.assertEqual(payload["sender"], {"email": "3dprint@fracktal.in", "name": "Fracktal Works"})
        self.assertEqual(payload["to"], [{"email": "asha@example.com"}])
        self.assertEqual(payload["replyTo"], {"email": "3dprint@fracktal.in"})
        self.assertEqual(payload["textContent"], "Hi Asha")
        self.assertEqual(payload["attachment"], [{"name": "invoice-FW-1.pdf", "content": base64.b64encode(b"%PDF-1").decode()}])

    def test_no_attachment_or_reply_to_keys_when_there_are_none(self):
        payload = BrevoApiProvider("k").build_payload(sample_email(attachments=[], reply_to=None))
        self.assertNotIn("attachment", payload)
        self.assertNotIn("replyTo", payload)

    def response(self, status, body=None):
        request = httpx.Request("POST", BrevoApiProvider.ENDPOINT)
        return httpx.Response(status, json=body or {}, request=request)

    def test_a_201_is_sent_with_brevos_message_id(self):
        with patch("app.services.email.httpx.post", return_value=self.response(201, {"messageId": "<m1@brevo>"})) as post:
            result = BrevoApiProvider("xkeysib-1").send(sample_email())
        self.assertTrue(result.sent)
        self.assertEqual(result.message_id, "<m1@brevo>")
        self.assertEqual(post.call_args.kwargs["headers"]["api-key"], "xkeysib-1")

    def test_rate_limits_and_server_errors_are_retried(self):
        for status in (429, 500, 503):
            with patch("app.services.email.httpx.post", return_value=self.response(status)):
                with self.assertRaises(httpx.HTTPStatusError) as ctx:
                    BrevoApiProvider("k").send(sample_email())
            self.assertTrue(is_retryable_error(ctx.exception), status)

    def test_a_rejected_request_is_not_retried(self):
        with patch("app.services.email.httpx.post", return_value=self.response(400, {"code": "invalid_parameter"})):
            with self.assertRaises(httpx.HTTPStatusError) as ctx:
                BrevoApiProvider("k").send(sample_email())
        self.assertFalse(is_retryable_error(ctx.exception))

    def test_a_network_failure_is_retried(self):
        with patch("app.services.email.httpx.post", side_effect=httpx.ConnectError("dns")):
            with self.assertRaises(EmailDeliveryUnavailable) as ctx:
                BrevoApiProvider("k").send(sample_email())
        self.assertTrue(is_retryable_error(ctx.exception))


class SendEmail(unittest.TestCase):
    def test_log_only_is_reported_as_not_sent(self):
        with patch.dict(os.environ, CLEAN_ENV):
            self.assertFalse(email.send_email(to="a@b.co", subject="s", body="b"))

    def test_the_log_hides_signed_link_signatures(self):
        with self.assertLogs("uvicorn", level="WARNING") as logs:
            LogOnlyProvider().send(sample_email(body="file: https://x/api/files/a.stl?exp=1&sig=deadbeef"))
        self.assertNotIn("deadbeef", "\n".join(logs.output))

    def test_the_configured_sender_is_the_default_from_address(self):
        provider = MagicMock()
        provider.send.return_value = email.SendResult(sent=True, provider="fake")
        with patch.dict(os.environ, {**CLEAN_ENV, "SMTP_FROM": "3dprint@fracktal.in"}), \
                patch("app.services.email.get_email_provider", return_value=provider):
            self.assertTrue(email.send_email(to="a@b.co", subject="s", body="b"))
        self.assertEqual(provider.send.call_args.args[0].from_address, "3dprint@fracktal.in")


if __name__ == "__main__":
    unittest.main()
