"""The authenticator-code math behind staff two-factor login (#527 step 4).

Checked against RFC 6238's own SHA-1 test vectors, so the codes match what
Google Authenticator and every other app shows.
"""

import base64
import os
import unittest
from unittest.mock import patch

os.environ.setdefault("JWT_SECRET_KEY", "local-test")

from app.services import totp  # noqa: E402

# RFC 6238 Appendix B's SHA-1 key is the ASCII text "12345678901234567890";
# apps take it base32-encoded. Built here rather than written out, so it
# isn't mistaken for a credential.
RFC_SECRET = base64.b32encode(b"12345678901234567890").decode("ascii")
# (unix time, the RFC's 8-digit SHA-1 code); apps show its last 6 digits.
RFC_VECTORS = [
    (59, "94287082"),
    (1111111109, "07081804"),
    (1111111111, "14050471"),
    (1234567890, "89005924"),
    (2000000000, "69279037"),
    (20000000000, "65353130"),
]


class RfcVectors(unittest.TestCase):
    def test_codes_match_rfc_6238(self):
        for unix_time, eight_digits in RFC_VECTORS:
            with self.subTest(t=unix_time):
                self.assertEqual(totp.code_at(RFC_SECRET, totp.current_step(unix_time)), eight_digits[-6:])


class Matching(unittest.TestCase):
    def test_the_current_code_and_its_neighbours_match_their_step(self):
        now = 1_700_000_000
        step = totp.current_step(now)
        for offset in (-1, 0, 1):
            with self.subTest(offset=offset):
                code = totp.code_at(RFC_SECRET, step + offset)
                self.assertEqual(totp.matching_step(RFC_SECRET, code, now), step + offset)

    def test_a_code_two_steps_away_is_refused(self):
        now = 1_700_000_000
        step = totp.current_step(now)
        for offset in (-2, 2):
            with self.subTest(offset=offset):
                self.assertIsNone(totp.matching_step(RFC_SECRET, totp.code_at(RFC_SECRET, step + offset), now))

    def test_spaces_are_ignored_and_junk_is_refused(self):
        now = 1_700_000_000
        code = totp.code_at(RFC_SECRET, totp.current_step(now))
        self.assertIsNotNone(totp.matching_step(RFC_SECRET, f"{code[:3]} {code[3:]}", now))
        for junk in (None, "", "12345", "1234567", "abcdef"):
            with self.subTest(junk=junk):
                self.assertIsNone(totp.matching_step(RFC_SECRET, junk, now))


class Secrets(unittest.TestCase):
    def test_new_secrets_are_160_bit_base32_and_differ(self):
        a, b = totp.generate_secret(), totp.generate_secret()
        self.assertNotEqual(a, b)
        self.assertEqual(len(a), 32)
        totp.code_at(a, 1)  # decodes

    def test_stored_secret_is_encrypted_and_round_trips(self):
        secret = totp.generate_secret()
        stored = totp.encrypt_secret(secret)
        self.assertNotIn(secret, stored)
        self.assertEqual(totp.decrypt_secret(stored), secret)

    def test_a_changed_key_makes_the_secret_unreadable_not_an_error(self):
        stored = totp.encrypt_secret(totp.generate_secret())
        with patch.dict(os.environ, {"JWT_SECRET_KEY": "a-different-secret"}):
            self.assertIsNone(totp.decrypt_secret(stored))
        self.assertIsNone(totp.decrypt_secret(None))
        self.assertIsNone(totp.decrypt_secret("not-a-fernet-token"))

    def test_the_otpauth_link_names_the_app_and_account(self):
        uri = totp.otpauth_uri(RFC_SECRET, "asha@example.com")
        self.assertTrue(uri.startswith("otpauth://totp/Fracktal%20Quotes%3Aasha%40example.com?"))
        self.assertIn(f"secret={RFC_SECRET}", uri)
        self.assertIn("digits=6", uri)
        self.assertIn("period=30", uri)


if __name__ == "__main__":
    unittest.main()
