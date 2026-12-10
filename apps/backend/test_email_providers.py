"""
app/services/email.py — which provider sends, and what each one does.

SMTP is the default when configured (`SMTP_HOST`); Brevo requires explicit
`EMAIL_PROVIDER=brevo` and is never activated implicitly by `BREVO_API_KEY`
alone. Unconfigured or invalid provider configurations fall back to
`LogOnlyProvider`, and a failed or log-only send is never reported as sent.
"""

import base64
import os
from pathlib import Path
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

CLEAN_ENV = {"EMAIL_PROVIDER": "", "BREVO_API_KEY": "", "SMTP_HOST": "", "SMTP_FROM": "", "SMTP_USER": "", "K_SERVICE": ""}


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

    def test_brevo_key_without_explicit_provider_does_not_select_brevo(self):
        with self.assertLogs("uvicorn", level="WARNING"):
            self.assertIsInstance(self.provider(BREVO_API_KEY="xkeysib-1"), LogOnlyProvider)

    def test_smtp_wins_over_brevo_key_when_email_provider_is_unset(self):
        self.assertIsInstance(
            self.provider(BREVO_API_KEY="xkeysib-1", SMTP_HOST="email-smtp.ap-south-1.amazonaws.com"),
            SmtpProvider,
        )

    def test_smtp_host_alone_uses_smtp(self):
        self.assertIsInstance(self.provider(SMTP_HOST="email-smtp.ap-south-1.amazonaws.com"), SmtpProvider)

    def test_email_provider_smtp_uses_smtp(self):
        both = dict(BREVO_API_KEY="xkeysib-1", SMTP_HOST="email-smtp.ap-south-1.amazonaws.com")
        self.assertIsInstance(self.provider(EMAIL_PROVIDER="smtp", **both), SmtpProvider)

    def test_email_provider_brevo_uses_brevo(self):
        both = dict(BREVO_API_KEY="xkeysib-1", SMTP_HOST="email-smtp.ap-south-1.amazonaws.com")
        self.assertIsInstance(self.provider(EMAIL_PROVIDER="brevo", **both), BrevoApiProvider)

    def test_email_provider_log_forces_log_only(self):
        both = dict(BREVO_API_KEY="xkeysib-1", SMTP_HOST="email-smtp.ap-south-1.amazonaws.com")
        self.assertIsInstance(self.provider(EMAIL_PROVIDER="log", **both), LogOnlyProvider)

    def test_unsupported_email_provider_raises_unavailable_and_is_retryable(self):
        with self.assertLogs("uvicorn", level="ERROR"):
            with self.assertRaises(EmailDeliveryUnavailable) as ctx:
                self.provider(
                    EMAIL_PROVIDER="sendgrid",
                    BREVO_API_KEY="xkeysib-1",
                    SMTP_HOST="email-smtp.ap-south-1.amazonaws.com",
                )
        self.assertTrue(is_retryable_error(ctx.exception))

    def test_forced_provider_without_credentials_raises_unavailable_and_is_retryable(self):
        with self.assertLogs("uvicorn", level="ERROR"):
            with self.assertRaises(EmailDeliveryUnavailable) as brevo_ctx:
                self.provider(EMAIL_PROVIDER="brevo")
        self.assertTrue(is_retryable_error(brevo_ctx.exception))

        with self.assertLogs("uvicorn", level="ERROR"):
            with self.assertRaises(EmailDeliveryUnavailable) as smtp_ctx:
                self.provider(EMAIL_PROVIDER="smtp")
        self.assertTrue(is_retryable_error(smtp_ctx.exception))

    def test_smtp_incomplete_credentials_raises_unavailable(self):
        with self.assertLogs("uvicorn", level="ERROR"):
            with self.assertRaises(EmailDeliveryUnavailable) as ctx:
                self.provider(EMAIL_PROVIDER="smtp", SMTP_HOST="smtp.example.com", SMTP_USER="relay-user")
        self.assertTrue(is_retryable_error(ctx.exception))

    def test_unset_provider_in_cloud_run_without_smtp_raises_unavailable(self):
        with self.assertLogs("uvicorn", level="ERROR"):
            with self.assertRaises(EmailDeliveryUnavailable) as ctx:
                self.provider(K_SERVICE="backend")
        self.assertTrue(is_retryable_error(ctx.exception))


class ScheduledRetryWorkerRunbook(unittest.TestCase):
    def test_github_actions_retry_workflow_removed_and_cloud_scheduler_documented(self):
        repo_root = Path(__file__).resolve().parents[2]
        workflow_path = repo_root / ".github" / "workflows" / "notifications-retry-worker.yml"
        self.assertFalse(workflow_path.exists(), f"Expensive 5-min GH workflow should be removed: {workflow_path}")
        runbook_path = repo_root / "docs" / "operations" / "DURABLE-NOTIFICATIONS.md"
        content = runbook_path.read_text(encoding="utf-8")
        self.assertIn("gcloud scheduler jobs create http", content)
        self.assertIn("--oidc-service-account-email", content)
        self.assertIn("X-Internal-Service-Token", content)
        self.assertIn("INTERNAL_SERVICE_TOKEN", content)
        self.assertIn("backend-staging", content)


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

    def test_smtp_transport_errors_retry_and_5xx_is_permanent(self):
        import smtplib
        self.assertTrue(is_retryable_error(smtplib.SMTPConnectError(421, b"Service not available")))
        self.assertTrue(is_retryable_error(smtplib.SMTPServerDisconnected("Connection unexpectedly closed")))
        self.assertTrue(is_retryable_error(smtplib.SMTPResponseException(451, b"Try again later")))
        self.assertFalse(is_retryable_error(smtplib.SMTPResponseException(550, b"Mailbox unavailable")))


class SendResumeLinkCloudRunTests(unittest.IsolatedAsyncioTestCase):
    async def test_send_resume_link_returns_200_on_cloud_run_without_smtp(self):
        from types import SimpleNamespace
        from unittest.mock import AsyncMock
        from fastapi import FastAPI
        from httpx import ASGITransport, AsyncClient
        from app.api.routes.projects import router as projects_router

        test_app = FastAPI()
        test_app.include_router(projects_router, prefix="/api/projects")
        fake_project = SimpleNamespace(
            id="proj-1",
            customerEmail="owner@example.com",
            user=None,
        )

        with patch.dict(os.environ, {**CLEAN_ENV, "K_SERVICE": "backend"}), \
             patch("app.api.routes.projects.db") as mock_db, \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=("noreply@test", "Support", "reply@test"))):
            mock_db.project.find_unique = AsyncMock(return_value=fake_project)
            mock_db.project.update = AsyncMock(return_value=fake_project)
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url="http://test") as client:
                res = await client.post("/api/projects/proj-1/resume-link", json={"email": "owner@example.com"})

        self.assertEqual(res.status_code, 200, res.text)
        self.assertIn("message", res.json())


if __name__ == "__main__":
    unittest.main()
