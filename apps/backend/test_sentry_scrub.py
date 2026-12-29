"""No login, reset or quote-link token reaches a backend error report.

sentry-sdk sends frame local variables with an exception (on by default).
A JWT inside another value (a request body model's repr, a log message, a
breadcrumb's URL) went out as-is: its own scrubber only blanks values under
keys such as "token". main.py's `before_send` (sentry_scrub.scrub_event)
blanks every JWT-shaped string. No network: events go to an in-memory
transport, in a child process so this suite's Sentry state is untouched.
"""

import json
import os
import subprocess
import sys
import textwrap
import unittest
from datetime import datetime, timedelta, timezone

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

import jwt  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))


def a_jwt(**claims) -> str:
    payload = {"sub": "99999999-9999-9999-9999-999999999999", "aud": "quote-claim",
               "exp": datetime.now(timezone.utc) + timedelta(days=1), **claims}
    return jwt.encode(payload, "some-secret-key-for-this-test-only-32b", algorithm="HS256")


def _child(script: str, env: dict) -> str:
    child_env = {k: v for k, v in os.environ.items() if k not in ("DATABASE_URL", "SENTRY_DSN")}
    child_env.update(env)
    out = subprocess.run([sys.executable, "-c", textwrap.dedent(script)], cwd=HERE, env=child_env,
                         capture_output=True, text=True, timeout=120)
    if out.returncode != 0:
        raise AssertionError(out.stderr[-3000:])
    return out.stdout


class ScrubEvent(unittest.TestCase):
    def test_jwt_shaped_strings_are_blanked_everywhere_in_the_event(self):
        from app.services.sentry_scrub import REDACTED, scrub_event

        token, other = a_jwt(), a_jwt(eml="asha@example.com")
        event = {
            "message": f"claim failed for {token}",
            "logentry": {"message": "login token %s", "params": [other]},
            "exception": {"values": [{"type": "RuntimeError", "value": f"bad {token}", "stacktrace": {"frames": [{
                "module": "app.api.routes.quotes", "function": "claim_quote_group",
                "vars": {"body": f"QuoteClaimRequest(token='{token}')", "group_id": "g1", "attempts": 3,
                         "nested": {"items": [other, ("x", token)]}},
            }]}}]},
            "breadcrumbs": {"values": [{"category": "httplib", "message": f"GET /quote/g1?claim={token}",
                                        "data": {"url": f"https://q.example.com/quote/g1?claim={token}&x=1"}}]},
            "request": {"data": {"token": token}, "headers": {"Authorization": f"Bearer {other}"}},
            "extra": {"note": other},
        }
        scrubbed = scrub_event(event, {})
        text = json.dumps(scrubbed, default=str)
        self.assertNotIn(token, text)
        self.assertNotIn(other, text)
        for part in (token.split(".")[1], token.split(".")[2], other.split(".")[2]):
            self.assertNotIn(part, text)
        frame_vars = scrubbed["exception"]["values"][0]["stacktrace"]["frames"][0]["vars"]
        self.assertEqual(frame_vars["body"], f"QuoteClaimRequest(token='{REDACTED}')")
        self.assertEqual(scrubbed["message"], f"claim failed for {REDACTED}")
        self.assertEqual(scrubbed["breadcrumbs"]["values"][0]["data"]["url"],
                         f"https://q.example.com/quote/g1?claim={REDACTED}&x=1")
        # Everything else is left as it was.
        self.assertEqual(frame_vars["group_id"], "g1")
        self.assertEqual(frame_vars["attempts"], 3)
        self.assertEqual(scrubbed["exception"]["values"][0]["stacktrace"]["frames"][0]["module"],
                         "app.api.routes.quotes")

    def test_ordinary_dotted_text_is_not_touched(self):
        from app.services.sentry_scrub import scrub_event

        for text in ("app.services.quote_claims", "sentry_sdk.integrations.logging", "v1.2.3",
                     "asha.rao@example.co.in", "part.v2.final.stl", "C:\\a\\b.c.d", "eyJ-only"):
            self.assertEqual(scrub_event({"message": text}), {"message": text})


class SensitiveKeysAndPasswordText(unittest.TestCase):
    """Review of Metorite 1574: a >72-byte password once raised inside bcrypt,
    and the report carried it in frame variables and the request body."""

    def test_sensitive_keys_are_blanked_anywhere(self):
        from app.services.sentry_scrub import REDACTED, scrub_event
        secrets = {"password": "hunter2-pass", "newPassword": "n3w-pass", "currentPassword": "cur-pass",
                   "plain_password": "'plain-pass'", "totpCode": "'123456'", "code": "'654321'",
                   "token": "opaque-reset-token", "confirm_password": "conf-pass"}
        event = {
            "exception": {"values": [{"stacktrace": {"frames": [{"vars": dict(secrets, email="'a@example.com'")}]}}]},
            "request": {"data": dict(secrets, name="Asha")},
            "extra": {"nested": [{"Password": "x"}], "ok": None},
        }
        out = scrub_event(event)
        frame = out["exception"]["values"][0]["stacktrace"]["frames"][0]["vars"]
        for key in secrets:
            self.assertEqual(frame[key], REDACTED, key)
            self.assertEqual(out["request"]["data"][key], REDACTED, key)
        self.assertEqual(frame["email"], "'a@example.com'")
        self.assertEqual(out["request"]["data"]["name"], "Asha")
        self.assertEqual(out["extra"]["nested"][0]["Password"], REDACTED)
        self.assertIsNone(out["extra"]["ok"])
        dumped = json.dumps(out)
        for value in secrets.values():
            self.assertNotIn(value.strip("'"), dumped)

    def test_text_holding_a_password_field_is_blanked(self):
        from app.services.sentry_scrub import REDACTED, scrub_event
        event = {"vars": {
            "body": "LoginRequest(email='a@example.com', password='hunter2-pass', totpCode=None)",
            "raw": '{"email": "a@example.com", "newPassword": "n3w-pass"}',
            "note": "password_reset sent to the stored address",
        }}
        out = scrub_event(event)["vars"]
        self.assertEqual(out["body"], REDACTED)
        self.assertEqual(out["raw"], REDACTED)
        self.assertEqual(out["note"], "password_reset sent to the stored address")


class ThroughTheSentryClient(unittest.TestCase):
    """The reviewer's case: an exception with a request body model holding
    the code in a local variable, captured by the real sentry-sdk client."""

    SCRIPT = """
        import json, os, sys
        import sentry_sdk
        from sentry_sdk.transport import Transport
        from pydantic import BaseModel
        sent = []
        class Keep(Transport):
            def capture_envelope(self, envelope):
                for item in envelope.items:
                    if item.type == "event":
                        sent.append(item.payload.json)
        options = dict(dsn="https://key@example.invalid/1", transport=Keep, default_integrations=False)
        if os.environ.get("WITH_SCRUB") == "1":
            from app.services.sentry_scrub import scrub_event
            options["before_send"] = scrub_event
        sentry_sdk.init(**options)
        class QuoteClaimRequest(BaseModel):
            token: str
        def route(body):
            group = "g1"
            raise RuntimeError("database down")
        try:
            route(QuoteClaimRequest(token=os.environ["CODE"]))
        except RuntimeError:
            sentry_sdk.capture_exception()
        sentry_sdk.capture_message("login for " + os.environ["CODE"])
        sentry_sdk.flush()
        print(json.dumps(sent))
    """

    def _events(self, with_scrub: bool, code: str) -> str:
        return _child(self.SCRIPT, {"CODE": code, "WITH_SCRUB": "1" if with_scrub else "0",
                                    "JWT_SECRET_KEY": "local-test"})

    def test_without_the_scrubber_the_code_is_in_the_report(self):
        code = a_jwt()
        sent = self._events(False, code)
        self.assertIn(code, sent)  # the exposure: frame vars and the message

    def test_with_the_scrubber_it_is_not(self):
        code = a_jwt()
        sent = self._events(True, code)
        events = json.loads(sent)
        self.assertEqual(len(events), 2)
        self.assertNotIn(code, sent)
        self.assertNotIn(code.split(".")[2], sent)
        self.assertIn("[redacted]", sent)


class MainWiresIt(unittest.TestCase):
    def test_main_passes_scrub_event_as_before_send(self):
        out = _child("""
            import sentry_sdk
            seen = {}
            sentry_sdk.init = lambda **kw: seen.update(kw)
            sentry_sdk.set_tag = lambda *a, **k: None
            import main
            from app.services.sentry_scrub import scrub_event
            print(seen.get("before_send") is scrub_event)
        """, {"SENTRY_DSN": "https://key@example.invalid/1", "JWT_SECRET_KEY": "local-test"})
        self.assertEqual(out.strip().splitlines()[-1], "True")


if __name__ == "__main__":
    unittest.main()
