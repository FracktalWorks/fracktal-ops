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


class CodesThatAreNotSecrets(unittest.TestCase):
    """Re-review of Metorite 1574: a bare `code` key blanked error codes too."""

    def test_error_codes_and_details_stay_readable(self):
        from app.services.sentry_scrub import scrub_event
        event = {"extra": {"prisma": {"code": "P2002", "meta": {"target": ["email"]}},
                           "detail": {"code": "totp_invalid", "message": "That code didn't work."},
                           "http": {"code": 429}}}
        self.assertEqual(scrub_event(event), event)

    def test_one_time_codes_and_totp_models_are_blanked(self):
        from app.services.sentry_scrub import REDACTED, scrub_event
        out = scrub_event({"vars": {
            "code": "'654321'", "body": "TotpEnableRequest(code='654321')",
            "secret": "'JBSWY3DPEHPK3PXP'", "loginTotpCode": "'123456'",
        }, "request": {"data": {"code": "654321"}}})
        self.assertEqual(out["vars"], {k: REDACTED for k in ("code", "body", "secret", "loginTotpCode")})
        self.assertEqual(out["request"]["data"]["code"], REDACTED)


class HashesAndSecretsInText(unittest.TestCase):
    """Final review of Metorite 1574: after the user lookup, a report carried
    the bcrypt hash (stored_hash) and the user row's repr with passwordHash=
    and totpSecret= (the field pattern wanted `password` right before =)."""

    HASH = "$2b$12$" + "R9h/cIPz0gi.URNNX3kh2O" + "PST9/PgBkqquzi.Ss7KIUgO2t0jWMUW"  # 60 chars, bcrypt-shaped

    def test_a_user_like_repr_is_blanked(self):
        from app.services.sentry_scrub import REDACTED, scrub_event
        for text in (
            f"namespace(id='u1', role='admin', passwordHash='{self.HASH}', totpSecret=None)",
            "User(id='u1', email='a@example.com', totpSecret='gAAAAABn-fernet-token', totpEnabledAt=None)",
        ):
            with self.subTest(text=text[:20]):
                self.assertEqual(scrub_event({"vars": {"user": text}})["vars"]["user"], REDACTED)

    def test_a_bare_bcrypt_hash_is_blanked(self):
        from app.services.sentry_scrub import scrub_event
        out = scrub_event({"vars": {"stored_hash": f"'{self.HASH}'"}, "message": f"hash was {self.HASH} here"})
        self.assertNotIn(self.HASH, json.dumps(out))
        self.assertEqual(out["message"], "hash was [redacted] here")


class CodesTypedWithASeparator(unittest.TestCase):
    """Final review: totp.matching_step accepts '192 018' and '192-018', but
    the scrubber only blanked bare digits."""

    def test_spaced_and_dashed_codes_are_blanked(self):
        from app.services.sentry_scrub import REDACTED, scrub_event
        for code in ("192 018", "192-018", "'192 018'", "1920 1834", "192018"):
            with self.subTest(code=code):
                self.assertEqual(scrub_event({"vars": {"code": code}})["vars"]["code"], REDACTED)
                self.assertEqual(scrub_event({"request": {"data": {"code": code}}})["request"]["data"]["code"], REDACTED)

    def test_error_codes_still_survive(self):
        from app.services.sentry_scrub import scrub_event
        for code in ("P2002", "totp_invalid", 429, "429", "12-34", "E-1001-2"):
            with self.subTest(code=code):
                self.assertEqual(scrub_event({"detail": {"code": code}}), {"detail": {"code": code}})


class LoginFrameAfterThePasswordCheck(unittest.TestCase):
    """Re-review of Metorite 1574: /login held the plaintext password in a
    local (`checked`), so any error after a right password (a database error
    in the two-factor step, say) sent it with the frame's variables. Through
    the real route and the real sentry-sdk client."""

    # A made-up fixture, built at run time so secret scanners don't read it as a key.
    PASSWORD = "-".join(["Hunter2", "fixture", "0xBEEF"])

    SCRIPT = """
        import asyncio, json, os
        import sentry_sdk
        from sentry_sdk.transport import Transport
        sent = []
        class Keep(Transport):
            def capture_envelope(self, envelope):
                for item in envelope.items:
                    if item.type == "event":
                        sent.append(item.payload.json)
        from app.services.sentry_scrub import scrub_event
        sentry_sdk.init(dsn="https://key@example.invalid/1", transport=Keep,
                        default_integrations=False, before_send=scrub_event)
        from datetime import datetime
        from types import SimpleNamespace
        from unittest.mock import AsyncMock, MagicMock, patch
        from httpx import ASGITransport, AsyncClient
        from app.api.routes import auth
        from main import app
        password = os.environ["PASSWORD"]
        staff = SimpleNamespace(id="22222222-2222-2222-2222-222222222222", name="S", email="s@example.com",
                                phone=None, company=None, role="internal", createdAt=datetime(2026, 1, 1),
                                passwordHash=auth.get_password_hash(password), totpEnabledAt=None)
        db = MagicMock()
        db.user.find_unique = AsyncMock(return_value=staff)
        db.user.find_many = AsyncMock(return_value=[staff])  # login looks up any letter case (#683)
        db.activitylog.create = AsyncMock()
        async def run():
            with patch("app.api.routes.auth.db", db), \
                 patch.object(auth, "_check_second_factor", AsyncMock(side_effect=RuntimeError("pool timeout"))):
                async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
                    await c.post("/api/auth/login", json={"email": "s@example.com", "password": password})
        try:
            asyncio.run(run())
        except BaseException:
            sentry_sdk.capture_exception()
        sentry_sdk.flush()
        print(json.dumps(sent))
    """

    def test_the_password_is_not_in_the_report(self):
        out = _child(self.SCRIPT, {"PASSWORD": self.PASSWORD, "JWT_SECRET_KEY": "local-test"})
        events = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(len(events), 1)
        frames = [f for v in events[0]["exception"]["values"] for f in (v.get("stacktrace") or {}).get("frames", [])]
        login = [f for f in frames if f.get("function") == "login"]
        self.assertTrue(login, "the login frame is in the report (so its vars were checked)")
        self.assertIn("too_long", login[0].get("vars", {}))
        dumped = json.dumps(events)
        self.assertNotIn(self.PASSWORD, dumped)
        # Final review: the stored bcrypt hash (stored_hash, and the user row's
        # repr) went out too.
        self.assertNotIn("$2b$", dumped)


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
