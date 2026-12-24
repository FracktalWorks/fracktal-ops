"""Admin "Send a test email" (#395): one email through the real sending path,
with the reason shown when it fails."""
import os
import smtplib
import unittest
from unittest.mock import AsyncMock, patch

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from httpx import ASGITransport, AsyncClient  # noqa: E402

from main import app  # noqa: E402
from app.api.routes.auth import get_current_user  # noqa: E402

URL = "/api/internal/app-settings/test-email"
ADMIN = {"id": "a1", "role": "admin", "email": "admin@fracktal.in"}
SMTP_ENV = {"SMTP_HOST": "email-smtp.ap-south-1.amazonaws.com", "SMTP_USER": "AKIAEXAMPLE",
            "SMTP_PASSWORD": "s3cr3t-smtp-pass", "SMTP_FROM": "noreply@fracktal.in"}


async def _post(body, *, user=ADMIN, env=None, send=None, identity=(None, None, None)):
    app.dependency_overrides[get_current_user] = lambda: user
    send = send or AsyncMock(return_value=True)
    try:
        with patch.dict(os.environ, env or {}, clear=False), \
             patch("app.services.email.send_email_async", send), \
             patch("app.services.email_identity.support_identity", AsyncMock(return_value=identity)):
            if not env:
                os.environ.pop("SMTP_HOST", None)
            async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                return await c.post(URL, json=body), send
    finally:
        app.dependency_overrides.pop(get_current_user, None)


class TestEmailButton(unittest.IsolatedAsyncioTestCase):
    async def test_without_smtp_it_says_email_is_not_set_up_and_sends_nothing(self):
        r, send = await _post({})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["configured"], False)
        self.assertEqual(r.json()["sent"], False)
        self.assertIn("SMTP_HOST is not set", r.json()["error"])
        send.assert_not_called()

    async def test_it_sends_to_the_admin_from_the_support_identity(self):
        identity = ("support@fracktal.in", "Fracktal Works", "support@fracktal.in")
        r, send = await _post({}, env=SMTP_ENV, identity=identity)
        self.assertEqual(r.json(), {"configured": True, "sent": True, "to": "admin@fracktal.in",
                                    "fromAddress": "support@fracktal.in", "error": None})
        kw = send.await_args.kwargs
        self.assertEqual(kw["to"], "admin@fracktal.in")
        self.assertEqual(kw["from_address"], "support@fracktal.in")
        self.assertEqual(kw["reply_to"], "support@fracktal.in")

    async def test_it_can_send_to_another_address(self):
        r, send = await _post({"to": "sales@fracktal.in"}, env=SMTP_ENV)
        self.assertTrue(r.json()["sent"])
        self.assertEqual(send.await_args.kwargs["to"], "sales@fracktal.in")
        self.assertEqual(r.json()["fromAddress"], "noreply@fracktal.in")  # SMTP_FROM when no support address

    async def test_a_failure_shows_the_reason_but_never_the_password(self):
        err = smtplib.SMTPAuthenticationError(535, b"Authentication Credentials Invalid for s3cr3t-smtp-pass")
        r, _ = await _post({}, env=SMTP_ENV, send=AsyncMock(side_effect=err))
        body = r.json()
        self.assertEqual((body["configured"], body["sent"]), (True, False))
        self.assertIn("SMTPAuthenticationError", body["error"])
        self.assertIn("Authentication Credentials Invalid", body["error"])
        self.assertNotIn("s3cr3t-smtp-pass", body["error"])

    async def test_it_needs_one_valid_address(self):
        for bad in ("not-an-address", "a@x.com, b@y.com"):
            with self.subTest(to=bad):
                r, send = await _post({"to": bad}, env=SMTP_ENV)
                self.assertEqual(r.status_code, 422)
                send.assert_not_called()

    async def test_only_admins_can_send_it(self):
        r, send = await _post({}, user={"id": "s1", "role": "internal", "email": "staff@fracktal.in"}, env=SMTP_ENV)
        self.assertEqual(r.status_code, 403)
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
