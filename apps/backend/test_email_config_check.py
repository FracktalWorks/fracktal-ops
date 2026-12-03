"""
email_config_check — unit tests (issue #395)
============================================
Pure tests of app/services/email_config_check.py: no DB, no SMTP, no env
changes (every case passes its own env mapping). Covers what counts as
"can send", and that a gap is an ERROR (so Sentry alerts) only in production.
"""

import logging
import os
import unittest

os.environ.setdefault("JWT_SECRET_KEY", "ci-test-secret-not-for-production-use")

from app.services.email_config_check import check_email_config, email_config_problem  # noqa: E402

SMTP_OK = {
    "SMTP_HOST": "email-smtp.ap-south-1.amazonaws.com",
    "SMTP_USER": "AKIAEXAMPLE",
    "SMTP_PASSWORD": "not-a-real-password",
}


class EmailConfigProblem(unittest.TestCase):
    def test_nothing_set_cannot_send(self):
        self.assertIn("SMTP_HOST is not set", email_config_problem({}))

    def test_blank_smtp_host_counts_as_unset(self):
        self.assertIn("SMTP_HOST is not set", email_config_problem({"SMTP_HOST": "  "}))

    def test_full_smtp_config_can_send(self):
        self.assertIsNone(email_config_problem(SMTP_OK))

    def test_smtp_without_any_login_can_send(self):
        # A relay that allows the sender by IP needs no login; email.py only
        # logs in when both are set.
        self.assertIsNone(email_config_problem({"SMTP_HOST": "relay.example.com"}))

    def test_user_without_password_is_a_problem(self):
        # backend-staging on 2026-12-01: host, port, user and from-address set,
        # no SMTP_PASSWORD.
        env = {"SMTP_HOST": "email-smtp.ap-south-1.amazonaws.com", "SMTP_USER": "AKIAEXAMPLE"}
        self.assertIn("SMTP_PASSWORD is not", email_config_problem(env))

    def test_password_without_user_is_a_problem(self):
        env = {"SMTP_HOST": "relay.example.com", "SMTP_PASSWORD": "x"}
        self.assertIn("SMTP_USER is not", email_config_problem(env))

    def test_explicit_smtp_provider_reads_like_unset(self):
        self.assertIsNone(email_config_problem({**SMTP_OK, "EMAIL_PROVIDER": "SMTP"}))
        self.assertIn("SMTP_HOST", email_config_problem({"EMAIL_PROVIDER": "smtp"}))

    def test_brevo_needs_its_key(self):
        self.assertIn("BREVO_API_KEY", email_config_problem({"EMAIL_PROVIDER": "brevo"}))
        self.assertIsNone(email_config_problem({"EMAIL_PROVIDER": "brevo", "BREVO_API_KEY": "k"}))

    def test_log_provider_cannot_send(self):
        self.assertIn("log", email_config_problem({**SMTP_OK, "EMAIL_PROVIDER": "log"}))

    def test_unknown_provider_is_a_problem(self):
        self.assertIn("not a provider", email_config_problem({"EMAIL_PROVIDER": "sendgrid"}))


class CheckEmailConfigLogging(unittest.TestCase):
    def test_production_gap_logs_error_so_sentry_alerts(self):
        with self.assertLogs("uvicorn", level="WARNING") as logs:
            problem = check_email_config({"SENTRY_ENVIRONMENT": "production"})
        self.assertIsNotNone(problem)
        self.assertEqual([r.levelno for r in logs.records], [logging.ERROR])
        self.assertIn("(production)", logs.output[0])

    def test_staging_gap_is_only_a_warning(self):
        with self.assertLogs("uvicorn", level="WARNING") as logs:
            check_email_config({"SENTRY_ENVIRONMENT": "staging"})
        self.assertEqual([r.levelno for r in logs.records], [logging.WARNING])

    def test_unset_environment_is_development_and_only_warns(self):
        with self.assertLogs("uvicorn", level="WARNING") as logs:
            check_email_config({})
        self.assertEqual([r.levelno for r in logs.records], [logging.WARNING])
        self.assertIn("(development)", logs.output[0])

    def test_working_production_config_logs_nothing(self):
        with self.assertNoLogs("uvicorn", level="WARNING"):
            self.assertIsNone(check_email_config({**SMTP_OK, "SENTRY_ENVIRONMENT": "production"}))

    def test_message_never_contains_secret_values(self):
        env = {"SMTP_HOST": "relay.example.com", "SMTP_PASSWORD": "hunter2-secret", "SENTRY_ENVIRONMENT": "production"}
        with self.assertLogs("uvicorn", level="WARNING") as logs:
            check_email_config(env)
        self.assertNotIn("hunter2-secret", logs.output[0])


if __name__ == "__main__":
    unittest.main()
