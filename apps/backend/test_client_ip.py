"""Rate limits (login, compute, resume links) key on the real client address.
2026-10-22: with --forwarded-allow-ips='*' a caller could set its own address
with one X-Forwarded-For header and bypass them."""
import asyncio
import pathlib
import re
import unittest

from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

# The real setting, from the CMD line (comments may quote other values).
_CMD = next(l for l in pathlib.Path(__file__).with_name("Dockerfile").read_text().splitlines() if l.startswith("CMD "))
TRUSTED = re.search(r"--forwarded-allow-ips=(\S+)", _CMD).group(1)


def seen(peer, xff=None, proto=None):
    out = {}

    async def app(scope, receive, send):
        out["client"], out["scheme"] = scope["client"][0], scope["scheme"]

    headers = []
    if xff:
        headers.append((b"x-forwarded-for", xff.encode()))
    if proto:
        headers.append((b"x-forwarded-proto", proto.encode()))
    scope = {"type": "http", "client": (peer, 1234), "headers": headers, "scheme": "http"}
    asyncio.run(ProxyHeadersMiddleware(app, trusted_hosts=TRUSTED)(scope, None, None))
    return out


class ClientAddress(unittest.TestCase):
    def test_never_trusts_everyone(self):
        self.assertNotEqual(TRUSTED.strip("'\""), "*")

    def test_a_spoofed_leftmost_address_is_ignored(self):
        self.assertEqual(seen("169.254.169.126", "203.0.113.77, 198.51.100.9")["client"], "198.51.100.9")

    def test_real_client_and_https_behind_cloud_run(self):
        # The 2026-09-02 reason for proxy headers: file links must stay https.
        self.assertEqual(seen("169.254.169.126", "198.51.100.9", "https"), {"client": "198.51.100.9", "scheme": "https"})

    def test_a_direct_caller_cannot_set_its_address(self):
        self.assertEqual(seen("198.51.100.9", "203.0.113.77")["client"], "198.51.100.9")


if __name__ == "__main__":
    unittest.main()
