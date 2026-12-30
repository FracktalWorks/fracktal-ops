"""/analyze reads a model from the uploads bucket by its storage key (Metorite 1588).

The backend sends `storageKey` instead of the file for files too big for one
Cloud Run request. Covered here: only the backend's own model keys are read,
the object is streamed to the temp file (never read whole) with the size cap
checked first, and a missing object or a storage failure is a clear 404 /
503 rather than a 500 carrying internals. GCS is a fake; slice_object() is
mocked as in test_main.py (no CuraEngine here).
"""

import hashlib
import io
import os
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

import main
import storage_source

TEST_STL_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_box.stl")
with open(TEST_STL_PATH, "rb") as _fh:
    STL_BYTES = _fh.read()

SHA = hashlib.sha256(STL_BYTES).hexdigest()
QUOTE_KEY = f"quote/{SHA}.stl"
ORDER_KEY = f"order/{SHA}.stl"
_HEALTHY_LOG = "Print time (s): 3600\nFilament (mm^3): 5000.0\n"


def _fake_slice_result() -> dict:
    return {
        "gcodePath": os.path.join(tempfile.gettempdir(), "slicer_gcode_storage_test_missing_ok.gcode"),
        "logOutput": _HEALTHY_LOG,
        "command": "fake command",
    }


class NotFound(Exception):
    code = 404


class Forbidden(Exception):
    code = 403


class _Reader(io.BytesIO):
    def __init__(self, data, bucket, fail_after_reads=None):
        super().__init__(data)
        self.bucket = bucket
        self.fail_after_reads = fail_after_reads

    def read(self, n=-1):
        self.bucket.read_sizes.append(n)
        if self.fail_after_reads is not None and len(self.bucket.read_sizes) > self.fail_after_reads:
            raise ConnectionError("connection reset by peer, internal host 10.0.0.7")
        return super().read(n)


class _Blob:
    def __init__(self, bucket, name):
        self.bucket, self.name = bucket, name

    @property
    def size(self):
        return len(self.bucket.objects[self.name])

    def open(self, mode, chunk_size=None):
        self.bucket.opened.append((self.name, mode, chunk_size))
        return _Reader(self.bucket.objects[self.name], self.bucket, self.bucket.fail_after_reads)


class FakeBucket:
    def __init__(self, objects=None, get_error=None, fail_after_reads=None):
        self.objects = dict(objects or {})
        self.get_error = get_error
        self.fail_after_reads = fail_after_reads
        self.requested, self.opened, self.read_sizes = [], [], []

    def get_blob(self, name):
        self.requested.append(name)
        if self.get_error:
            raise self.get_error
        return _Blob(self, name) if name in self.objects else None


class FakeClient:
    def __init__(self, bucket):
        self._bucket = bucket
        self.bucket_names = []

    def bucket(self, name):
        self.bucket_names.append(name)
        return self._bucket


class StorageKeyBase(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(main.app)
        self.bucket = FakeBucket({QUOTE_KEY: STL_BYTES, ORDER_KEY: STL_BYTES})
        self.gcs = FakeClient(self.bucket)
        patcher = patch.object(storage_source, "_client", self.gcs)
        patcher.start()
        self.addCleanup(patcher.stop)
        env = patch.dict(os.environ, {"GCS_BUCKET": "uploads-test"})
        env.start()
        self.addCleanup(env.stop)

    def _post(self, data, files=None):
        return self.client.post("/analyze", data=data, files=files)


class TestStorageKeyValidation(StorageKeyBase):

    def test_valid_keys(self):
        self.assertTrue(storage_source.is_valid_storage_key(QUOTE_KEY))
        self.assertTrue(storage_source.is_valid_storage_key(ORDER_KEY))

    def test_rejects_anything_but_the_backends_model_keys(self):
        bad = [
            "",
            None,
            f"quote/{SHA}.obj",
            f"quote/{SHA}.STL",
            f"quote/{SHA.upper()}.stl",
            f"quote/{SHA[:-1]}.stl",
            f"quote/{SHA}0.stl",
            f"uploads/{SHA}.stl",
            f"/quote/{SHA}.stl",
            f"quote//{SHA}.stl",
            f"quote/../order/{SHA}.stl",
            f"quote/direct/{SHA}.stl",
            f"{SHA}.stl",
            f"quote/{SHA}.stl\n",
            f"quote\\{SHA}.stl",
            f"gs://bucket/quote/{SHA}.stl",
            "quote/" + "a" * 64 + ".stl/../../secret",
        ]
        for key in bad:
            with self.subTest(key=key):
                self.assertFalse(storage_source.is_valid_storage_key(key))

    def test_a_bad_key_is_400_and_storage_is_never_touched(self):
        for key in (f"quote/../order/{SHA}.stl", f"secrets/{SHA}.stl", "quote/x.stl"):
            with self.subTest(key=key):
                resp = self._post({"storageKey": key})
                self.assertEqual(resp.status_code, 400)
                self.assertEqual(resp.json()["detail"], "Invalid storageKey.")
                self.assertEqual(resp.json()["error_code"], "STORAGE_KEY_INVALID")
        self.assertEqual(self.bucket.requested, [])

    def test_file_and_key_together_is_400(self):
        resp = self._post({"storageKey": QUOTE_KEY}, files={"file": ("a.stl", STL_BYTES, "application/octet-stream")})
        self.assertEqual(resp.status_code, 400)
        self.assertEqual(self.bucket.requested, [])

    def test_neither_file_nor_key_is_422(self):
        resp = self._post({"printerId": "julia_250"})
        self.assertEqual(resp.status_code, 422)


class TestStorageKeyRead(StorageKeyBase):

    def _slice_with_key(self, key, **env):
        seen = {}

        def fake_slice(path, config, mesh):
            with open(path, "rb") as fh:
                seen["bytes"] = fh.read()
            seen["path"] = path
            return _fake_slice_result()

        with patch.dict(os.environ, env), patch("main.slice_object", side_effect=fake_slice):
            resp = self._post({"storageKey": key})
        return resp, seen

    def test_quote_key_is_streamed_to_the_temp_file_and_sliced(self):
        resp, seen = self._slice_with_key(QUOTE_KEY)
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(resp.json()["slicer"]["printTimeSeconds"], 3600)
        self.assertEqual(seen["bytes"], STL_BYTES)
        self.assertEqual(self.gcs.bucket_names, ["uploads-test"])
        # Streamed in bounded chunks, never one whole-object read.
        self.assertEqual(self.bucket.opened, [(QUOTE_KEY, "rb", storage_source.READ_CHUNK_BYTES)])
        self.assertTrue(all(n == storage_source.READ_CHUNK_BYTES for n in self.bucket.read_sizes))
        self.assertFalse(os.path.exists(seen["path"]))  # temp file removed

    def test_order_key_is_read_too(self):
        resp, seen = self._slice_with_key(ORDER_KEY)
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(seen["bytes"], STL_BYTES)

    def test_size_cap_is_checked_before_any_byte_is_read(self):
        with patch.dict(os.environ, {"SLICER_MAX_FILE_SIZE_BYTES": str(len(STL_BYTES) - 1)}), \
             patch("main.slice_object") as slice_mock:
            resp = self._post({"storageKey": QUOTE_KEY})
        self.assertEqual(resp.status_code, 413)
        body = resp.json()
        self.assertEqual(body["error_code"], "FILE_TOO_LARGE")
        self.assertEqual(body["measured_values"]["file_size_bytes"], len(STL_BYTES))
        self.assertEqual(self.bucket.opened, [])
        slice_mock.assert_not_called()

    def test_object_of_exactly_the_cap_is_read(self):
        resp, seen = self._slice_with_key(QUOTE_KEY, SLICER_MAX_FILE_SIZE_BYTES=str(len(STL_BYTES)))
        self.assertEqual(resp.status_code, 200, resp.text)

    def test_missing_object_is_404(self):
        with patch("main.slice_object") as slice_mock:
            resp = self._post({"storageKey": "quote/" + "0" * 64 + ".stl"})
        self.assertEqual(resp.status_code, 404)
        self.assertEqual(resp.json()["error_code"], "STORAGE_OBJECT_MISSING")
        slice_mock.assert_not_called()

    def test_storage_not_found_error_is_404(self):
        self.bucket.get_error = NotFound("404 GET ... No such object")
        resp = self._post({"storageKey": QUOTE_KEY})
        self.assertEqual(resp.status_code, 404)

    def test_storage_error_is_503_without_internals(self):
        self.bucket.get_error = Forbidden("403 sa-123@project.iam does not have storage.objects.get")
        with self.assertLogs("uvicorn", level="ERROR"):
            resp = self._post({"storageKey": QUOTE_KEY})
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json()["error_code"], "STORAGE_UNAVAILABLE")
        self.assertNotIn("iam", resp.text)
        self.assertNotIn("sa-123", resp.text)

    def test_error_while_streaming_is_503_and_leaves_no_temp_file(self):
        self.bucket.fail_after_reads = 0
        before = set(os.listdir(tempfile.gettempdir()))
        with self.assertLogs("uvicorn", level="ERROR"), patch("main.slice_object") as slice_mock:
            resp = self._post({"storageKey": QUOTE_KEY})
        self.assertEqual(resp.status_code, 503)
        self.assertNotIn("10.0.0.7", resp.text)
        slice_mock.assert_not_called()
        leaked = {n for n in set(os.listdir(tempfile.gettempdir())) - before if n.startswith("slicer_upload_")}
        self.assertEqual(leaked, set())

    def test_no_bucket_configured_is_503(self):
        with patch.dict(os.environ, {"GCS_BUCKET": ""}), self.assertLogs("uvicorn", level="ERROR"):
            resp = self._post({"storageKey": QUOTE_KEY})
        self.assertEqual(resp.status_code, 503)
        self.assertEqual(resp.json()["error_code"], "STORAGE_UNAVAILABLE")
        self.assertEqual(self.bucket.requested, [])

    def test_file_upload_path_is_unchanged(self):
        with patch("main.slice_object", return_value=_fake_slice_result()):
            resp = self._post({}, files={"file": ("test_box.stl", STL_BYTES, "application/octet-stream")})
        self.assertEqual(resp.status_code, 200, resp.text)
        self.assertEqual(self.bucket.requested, [])


class TestFetchToFile(unittest.TestCase):
    """storage_source.fetch_to_file on its own: the running count is capped
    as well as the declared size."""

    def test_running_count_is_capped_even_if_the_declared_size_lies(self):
        bucket = FakeBucket({QUOTE_KEY: STL_BYTES})

        class LyingBlob(_Blob):
            size = 10

        bucket.get_blob = lambda name: LyingBlob(bucket, name)
        with patch.object(storage_source, "_client", FakeClient(bucket)), \
             patch.dict(os.environ, {"GCS_BUCKET": "b"}):
            with self.assertRaises(storage_source.StorageObjectTooLarge):
                storage_source.fetch_to_file(QUOTE_KEY, io.BytesIO(), max_bytes=100, chunk_size=64)

    def test_returns_size_and_sha256(self):
        bucket = FakeBucket({QUOTE_KEY: STL_BYTES})
        out = io.BytesIO()
        with patch.object(storage_source, "_client", FakeClient(bucket)), \
             patch.dict(os.environ, {"GCS_BUCKET": "b"}):
            size, digest = storage_source.fetch_to_file(QUOTE_KEY, out, max_bytes=len(STL_BYTES), chunk_size=1000)
        self.assertEqual(size, len(STL_BYTES))
        self.assertEqual(digest, SHA)
        self.assertEqual(out.getvalue(), STL_BYTES)
        self.assertTrue(all(n == 1000 for n in bucket.read_sizes))

    def test_invalid_key_raises_before_storage(self):
        with self.assertRaises(storage_source.StorageKeyInvalid):
            storage_source.fetch_to_file("../etc/passwd", io.BytesIO(), max_bytes=10)


if __name__ == "__main__":
    unittest.main()
