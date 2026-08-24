"""
Request-ID correlation — unit tests
=====================================
Tests app/api/core/request_context.py: the middleware assigns/reuses a
request id, echoes it back as a response header, makes it available via
the contextvar for outbound-header forwarding, and the logging filter
prefixes log messages with it.
"""

import logging
import unittest

from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from app.api.core.request_context import (
    REQUEST_ID_HEADER,
    RequestIDLogFilter,
    RequestIDMiddleware,
    outbound_request_id_header,
    request_id_ctx,
)


def _make_app():
    async def echo(request):
        return PlainTextResponse(request_id_ctx.get())

    app = Starlette(routes=[Route("/echo", echo)])
    app.add_middleware(RequestIDMiddleware)
    return app


class TestRequestIDMiddleware(unittest.TestCase):
    def test_generates_a_request_id_when_none_supplied(self):
        client = TestClient(_make_app())
        resp = client.get("/echo")
        rid = resp.headers.get(REQUEST_ID_HEADER)
        self.assertIsNotNone(rid)
        self.assertNotEqual(rid, "-")
        # The handler saw the same id via the contextvar.
        self.assertEqual(resp.text, rid)

    def test_reuses_an_inbound_request_id(self):
        client = TestClient(_make_app())
        resp = client.get("/echo", headers={REQUEST_ID_HEADER: "caller-supplied-id-123"})
        self.assertEqual(resp.headers.get(REQUEST_ID_HEADER), "caller-supplied-id-123")
        self.assertEqual(resp.text, "caller-supplied-id-123")

    def test_each_request_gets_a_distinct_id(self):
        client = TestClient(_make_app())
        r1 = client.get("/echo")
        r2 = client.get("/echo")
        self.assertNotEqual(r1.headers.get(REQUEST_ID_HEADER), r2.headers.get(REQUEST_ID_HEADER))

    def test_contextvar_resets_outside_the_request(self):
        client = TestClient(_make_app())
        client.get("/echo")
        # Back outside any request — must not leak the last request's id.
        self.assertEqual(request_id_ctx.get(), "-")


class TestOutboundHeaderHelper(unittest.TestCase):
    def test_empty_outside_a_request(self):
        self.assertEqual(outbound_request_id_header(), {})

    def test_carries_the_current_request_id(self):
        token = request_id_ctx.set("abc-123")
        try:
            self.assertEqual(outbound_request_id_header(), {REQUEST_ID_HEADER: "abc-123"})
        finally:
            request_id_ctx.reset(token)


class TestRequestIDLogFilter(unittest.TestCase):
    def test_prefixes_message_when_request_id_set(self):
        record = logging.LogRecord("test", logging.INFO, __file__, 1, "hello", None, None)
        token = request_id_ctx.set("xyz-789")
        try:
            RequestIDLogFilter().filter(record)
        finally:
            request_id_ctx.reset(token)
        self.assertEqual(record.msg, "[req=xyz-789] hello")

    def test_no_prefix_outside_a_request(self):
        record = logging.LogRecord("test", logging.INFO, __file__, 1, "hello", None, None)
        RequestIDLogFilter().filter(record)
        self.assertEqual(record.msg, "hello")


if __name__ == "__main__":
    unittest.main()
