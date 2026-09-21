"""
StorageService: provider selection, content-addressed dedupe, GCS retention
primitives (touch / promote_to_order), read fallback and the path-traversal
guard -- all against an injected FAKE GCS client (no network, no credentials,
never the real google-cloud-storage client).

The fake mimics only the slice of google-cloud-storage that
app/services/storage_service.py::_GcsProvider calls: Client.bucket(),
Bucket.blob()/copy_blob(), Blob.upload_from_string/download_as_bytes/exists/
patch and the `custom_time` property, including the two HTTP errors the
provider reacts to (404 NotFound, 412 PreconditionFailed via `.code`, exactly
how google.api_core exceptions expose them). What it CANNOT prove: real GCS
semantics (customTime, lifecycle evaluation, copy behavior) -- see the PR notes.
"""

import hashlib
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from app.services import storage_service as ss
from app.services.storage_service import (
    StorageKeyError,
    StorageService,
    content_key,
    is_safe_key,
    key_from_file_url,
)

NOW = datetime(2026, 9, 21, 12, 0, 0, tzinfo=timezone.utc)
OLD = NOW - timedelta(days=40)


class FakeNotFound(Exception):
    code = 404


class FakePreconditionFailed(Exception):
    code = 412


class FakeForbidden(Exception):
    code = 403


class FakeBlob:
    def __init__(self, client, name):
        self.client = client
        self.name = name
        # Like a real unloaded Blob: no customTime until set/loaded.
        self.custom_time = None

    def upload_from_string(self, data, content_type="text/plain", if_generation_match=None):
        self.client.calls.append(("upload", self.name))
        if self.client.fail_with:
            raise self.client.fail_with
        if if_generation_match == 0 and self.name in self.client.objects:
            raise FakePreconditionFailed("object already exists")
        self.client.objects[self.name] = {
            "data": bytes(data),
            "content_type": content_type,
            "custom_time": self.custom_time,
        }

    def download_as_bytes(self):
        self.client.calls.append(("download", self.name))
        if self.client.fail_with:
            raise self.client.fail_with
        if self.name not in self.client.objects:
            raise FakeNotFound("no such object")
        return self.client.objects[self.name]["data"]

    def exists(self):
        self.client.calls.append(("exists", self.name))
        return self.name in self.client.objects

    def patch(self):
        self.client.calls.append(("patch", self.name))
        if self.name not in self.client.objects:
            raise FakeNotFound("no such object")
        self.client.objects[self.name]["custom_time"] = self.custom_time


class FakeBucket:
    def __init__(self, client, name):
        self.client = client
        self.name = name

    def blob(self, name):
        return FakeBlob(self.client, name)

    def copy_blob(self, blob, destination_bucket, new_name=None, if_generation_match=None):
        self.client.calls.append(("copy", blob.name, new_name))
        if blob.name not in self.client.objects:
            raise FakeNotFound("source missing")
        if if_generation_match == 0 and new_name in self.client.objects:
            raise FakePreconditionFailed("destination exists")
        # Server-side copy carries the SOURCE metadata (incl. customTime) over.
        self.client.objects[new_name] = dict(self.client.objects[blob.name])
        copied = FakeBlob(self.client, new_name)
        copied.custom_time = self.client.objects[new_name]["custom_time"]
        return copied


class FakeGcsClient:
    def __init__(self):
        self.objects = {}
        self.calls = []
        self.fail_with = None

    def bucket(self, name):
        return FakeBucket(self, name)

    def ops(self, op):
        return [c for c in self.calls if c[0] == op]


def sha(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def _settings(backend="", bucket=""):
    return SimpleNamespace(STORAGE_BACKEND=backend, GCS_BUCKET=bucket)


class _Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.gcs = FakeGcsClient()
        patcher = patch.object(ss._GcsProvider, "_now", staticmethod(lambda: NOW))
        patcher.start()
        self.addCleanup(patcher.stop)

    def gcs_service(self):
        return StorageService(upload_dir=self.tmp, backend="gcs", gcs_bucket="b", gcs_client=self.gcs)

    def local_service(self):
        return StorageService(upload_dir=self.tmp, backend="local")


class TestProviderSelection(_Base):
    """Unset env must behave exactly as before this change; GCS is opt-in only."""

    def test_unset_with_supabase_configured_uses_supabase(self):
        svc = StorageService(upload_dir=self.tmp, gcs_client=self.gcs)
        sb = MagicMock()
        with patch.object(ss, "settings", _settings("", "")), \
             patch.object(svc, "_get_supabase_client", return_value=sb):
            ok, err = svc.store_file("legacy.stl", b"x", "model/stl")
        self.assertTrue(ok, err)
        sb.storage.from_.return_value.upload.assert_called_once()
        self.assertEqual(self.gcs.calls, [])
        self.assertFalse((Path(self.tmp) / "legacy.stl").exists())

    def test_unset_with_nothing_configured_uses_local_disk(self):
        svc = StorageService(upload_dir=self.tmp, gcs_client=self.gcs)
        with patch.object(ss, "settings", _settings("", "")), \
             patch.object(svc, "_get_supabase_client", return_value=None):
            ok, err = svc.store_file("legacy.stl", b"x", "model/stl")
        self.assertTrue(ok, err)
        self.assertEqual((Path(self.tmp) / "legacy.stl").read_bytes(), b"x")
        self.assertEqual(self.gcs.calls, [])

    def test_gcs_bucket_alone_does_not_select_gcs(self):
        # GCS must be opt-in via STORAGE_BACKEND=gcs; a stray GCS_BUCKET is not enough.
        svc = StorageService(upload_dir=self.tmp, gcs_client=self.gcs)
        with patch.object(ss, "settings", _settings("", "some-bucket")), \
             patch.object(svc, "_get_supabase_client", return_value=None):
            ok, _ = svc.store_file("legacy.stl", b"x", "model/stl")
        self.assertTrue(ok)
        self.assertEqual(self.gcs.calls, [])

    def test_gcs_selected_from_settings(self):
        svc = StorageService(upload_dir=self.tmp, gcs_client=self.gcs)
        with patch.object(ss, "settings", _settings("GCS", "prod-bucket")):  # case-insensitive
            ok, err = svc.store_file("k.stl", b"x", "model/stl")
        self.assertTrue(ok, err)
        self.assertIn("k.stl", self.gcs.objects)

    def test_explicit_local_ignores_configured_supabase(self):
        svc = StorageService(upload_dir=self.tmp, backend="local")
        sb = MagicMock()
        with patch.object(svc, "_get_supabase_client", return_value=sb):
            ok, _ = svc.store_file("k.stl", b"x", "model/stl")
        self.assertTrue(ok)
        sb.storage.from_.assert_not_called()

    def test_gcs_without_bucket_fails_loudly(self):
        svc = StorageService(upload_dir=self.tmp, backend="gcs", gcs_client=self.gcs)
        with patch.object(ss, "settings", _settings("gcs", "")):
            ok, err = svc.store_file("k.stl", b"x", "model/stl")
        self.assertFalse(ok)
        self.assertIn("GCS_BUCKET", err)

    def test_explicit_supabase_without_credentials_fails_instead_of_using_disk(self):
        svc = StorageService(upload_dir=self.tmp, backend="supabase")
        with patch.object(svc, "_get_supabase_client", return_value=None):
            ok, err = svc.store_file("k.stl", b"x", "model/stl")
        self.assertFalse(ok)
        self.assertIn("SUPABASE", err)
        self.assertFalse((Path(self.tmp) / "k.stl").exists())

    def test_unknown_backend_value_fails(self):
        svc = StorageService(upload_dir=self.tmp, backend="s3")
        ok, err = svc.store_file("k.stl", b"x", "model/stl")
        self.assertFalse(ok)
        self.assertIn("STORAGE_BACKEND", err)


class TestLegacyPathIsUntouched(_Base):
    """
    Prod is on the legacy path (STORAGE_BACKEND unset, Supabase): the first
    deploy of the GCS work must keep uuid-keyed flat uploads and add NO
    existence-check request. Content addressing is gcs / explicit-local only.
    """

    UUID_KEY = r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\.stl$"

    def _assert_legacy(self, svc, sb=None):
        import re
        ok1, key1, err1 = svc.store_deduped(b"same bytes", ".stl", "model/stl")
        ok2, key2, err2 = svc.store_deduped(b"same bytes", ".stl", "model/stl")
        self.assertTrue(ok1 and ok2, (err1, err2))
        self.assertRegex(key1, self.UUID_KEY)
        self.assertRegex(key2, self.UUID_KEY)
        self.assertNotEqual(key1, key2, "legacy flow never dedupes: every upload gets its own key")
        self.assertEqual(self.gcs.calls, [])

    def test_unset_with_supabase_is_uuid_keyed_with_no_exists_request(self):
        svc = StorageService(upload_dir=self.tmp, gcs_client=self.gcs)
        sb = MagicMock()
        with patch.object(ss, "settings", _settings("", "")), \
             patch.object(svc, "_get_supabase_client", return_value=sb):
            self._assert_legacy(svc)
        bucket = sb.storage.from_.return_value
        self.assertEqual(bucket.upload.call_count, 2)
        bucket.exists.assert_not_called()
        bucket.list.assert_not_called()
        for call in bucket.upload.call_args_list:
            self.assertRegex(call.kwargs["path"], self.UUID_KEY)
            self.assertEqual(call.kwargs["file_options"], {"content-type": "model/stl", "upsert": "true"})

    def test_unset_with_nothing_configured_is_uuid_keyed_on_disk(self):
        svc = StorageService(upload_dir=self.tmp, gcs_client=self.gcs)
        with patch.object(ss, "settings", _settings("", "")), \
             patch.object(svc, "_get_supabase_client", return_value=None):
            self._assert_legacy(svc)
        self.assertFalse((Path(self.tmp) / "quote").exists())

    def test_explicit_supabase_is_also_legacy_keyed(self):
        svc = StorageService(upload_dir=self.tmp, backend="supabase", gcs_client=self.gcs)
        sb = MagicMock()
        with patch.object(svc, "_get_supabase_client", return_value=sb):
            self._assert_legacy(svc)
        sb.storage.from_.return_value.exists.assert_not_called()

    def test_legacy_upload_failure_message_is_unchanged(self):
        svc = StorageService(upload_dir=self.tmp, backend="")
        sb = MagicMock()
        sb.storage.from_.return_value.upload.side_effect = Exception("quota exceeded")
        with patch.object(ss, "settings", _settings("", "")), \
             patch.object(svc, "_get_supabase_client", return_value=sb):
            ok, key, err = svc.store_deduped(b"x", ".stl", "model/stl")
        self.assertEqual((ok, key), (False, None))
        self.assertEqual(err, "Supabase storage upload failed: quota exceeded")


class FakeStorageApiError(Exception):
    """Shape of storage3's StorageApiError (`.status`), without importing it."""

    def __init__(self, msg, status):
        super().__init__(f"{{'statusCode': {status}, 'message': {msg}}}")
        self.status = status


def _supabase_with(objects=None, error=None):
    """A Supabase client mock whose bucket serves `objects` on download()."""
    sb = MagicMock()
    bucket = sb.storage.from_.return_value

    def download(path):
        if error is not None:
            raise error
        if path in (objects or {}):
            return objects[path]
        raise FakeStorageApiError("Object not found", 404)

    bucket.download.side_effect = download
    return sb, bucket


def _supabase_methods_called(bucket):
    return {c[0] for c in bucket.method_calls}


class TestLegacyKeysUnderGcs(_Base):
    """
    Enabling gcs must not orphan files uploaded before the cutover: they still
    live in Supabase under flat <uuid>.stl keys. Reads fall back to a READ-ONLY
    Supabase download; without Supabase configured it is a clean 404.
    """

    LEGACY = "6f1c0d1e-2b3a-4c5d-8e9f-0a1b2c3d4e5f.stl"

    def test_legacy_key_is_read_from_supabase_when_configured(self):
        svc = self.gcs_service()
        sb, bucket = _supabase_with({self.LEGACY: b"old file"})
        with patch.object(svc, "_get_supabase_client", return_value=sb):
            content, err, code = svc.get_file_content(self.LEGACY)
        self.assertEqual((content, err, code), (b"old file", None, 200))
        bucket.download.assert_called_once_with(self.LEGACY)

    def test_legacy_key_without_supabase_configured_is_a_clean_404(self):
        svc = self.gcs_service()
        with patch.object(svc, "_get_supabase_client", return_value=None):
            content, err, code = svc.get_file_content(self.LEGACY)
        self.assertEqual((content, code), (None, 404))
        self.assertEqual(err, "File not found in storage.")

    def test_supabase_is_never_written_or_deleted_by_any_gcs_operation(self):
        svc = self.gcs_service()
        sb, bucket = _supabase_with({self.LEGACY: b"old file"})
        with patch.object(svc, "_get_supabase_client", return_value=sb):
            svc.get_file_content(self.LEGACY)                     # read (allowed)
            svc.get_file_content("quote/" + "0" * 64 + ".stl")   # miss
            svc.store_file("k.stl", b"x", "model/stl")
            _, key, _ = svc.store_deduped(b"new bytes", ".stl", "model/stl")
            svc.store_deduped(b"new bytes", ".stl", "model/stl")
            svc.touch(key)
            svc.promote_to_order(key)
            svc.promote_to_order(self.LEGACY)
            svc.touch(self.LEGACY)
        self.assertEqual(_supabase_methods_called(bucket), {"download"})
        self.assertNotIn("k.stl", [c.kwargs.get("path") for c in bucket.method_calls])

    def test_prefixed_and_bare_content_keys_never_consult_supabase(self):
        svc = self.gcs_service()
        sb, bucket = _supabase_with({})
        with patch.object(svc, "_get_supabase_client", return_value=sb):
            self.assertEqual(svc.get_file_content("quote/" + "0" * 64 + ".stl")[2], 404)
            self.assertEqual(svc.get_file_content("0" * 64 + ".stl")[2], 404)
        bucket.download.assert_not_called()

    def test_gcs_hit_wins_and_supabase_is_not_touched(self):
        svc = self.gcs_service()
        self.gcs.objects[self.LEGACY] = {"data": b"migrated", "content_type": "x", "custom_time": None}
        sb, bucket = _supabase_with({self.LEGACY: b"stale"})
        with patch.object(svc, "_get_supabase_client", return_value=sb):
            self.assertEqual(svc.get_file_content(self.LEGACY)[0], b"migrated")
        bucket.download.assert_not_called()

    def test_supabase_outage_on_a_legacy_key_is_500_not_404(self):
        svc = self.gcs_service()
        sb, _ = _supabase_with(error=FakeStorageApiError("upstream unavailable", 503))
        with patch.object(svc, "_get_supabase_client", return_value=sb):
            content, err, code = svc.get_file_content(self.LEGACY)
        self.assertEqual((content, code), (None, 500))
        self.assertIn("upstream unavailable", err)

    def test_promoting_a_legacy_key_warns_instead_of_silently_returning(self):
        svc = self.gcs_service()
        with patch.object(ss, "logger") as log:
            self.assertEqual(svc.promote_to_order(self.LEGACY), self.LEGACY)
        log.warning.assert_called_once()
        self.assertIn(self.LEGACY, log.warning.call_args.args[0])


class TestLegacyPathReadStatusSemantics(_Base):
    """
    STORAGE_BACKEND unset + Supabase (production today): a real not-found is a
    404, but any OTHER Supabase failure (5xx, connection reset, auth) must stay
    a 500 carrying the provider's message -- as pricing/rotate returned before
    this branch -- not be swallowed into a fake 404 "file not found".
    """

    def _svc(self):
        return StorageService(upload_dir=self.tmp, backend="")

    def _read(self, sb, key="legacy.stl"):
        svc = self._svc()
        with patch.object(ss, "settings", _settings("", "")), \
             patch.object(svc, "_get_supabase_client", return_value=sb):
            return svc.get_file_content(key)

    def test_real_not_found_is_404(self):
        for status in (404, 400):
            sb, _ = _supabase_with({})
            content, err, code = self._read(sb)
            self.assertEqual((content, code), (None, 404), status)

    def test_provider_5xx_is_500_with_the_provider_message(self):
        sb, _ = _supabase_with(error=FakeStorageApiError("Internal server error", 500))
        content, err, code = self._read(sb)
        self.assertEqual((content, code), (None, 500))
        self.assertIn("Internal server error", err)

    def test_connection_error_is_500_with_the_provider_message(self):
        sb, _ = _supabase_with(error=ConnectionError("connection reset by peer"))
        content, err, code = self._read(sb)
        self.assertEqual((content, code), (None, 500))
        self.assertEqual(err, "connection reset by peer")  # callers prefix "Failed to download file: "

    def test_local_disk_fallback_still_serves_when_supabase_errors(self):
        (Path(self.tmp) / "legacy.stl").write_bytes(b"on disk")
        sb, _ = _supabase_with(error=ConnectionError("down"))
        self.assertEqual(self._read(sb)[0], b"on disk")


class TestTouchFallsBackToOrderCopy(_Base):

    def test_touch_quote_key_restarts_the_order_copy_when_only_it_remains(self):
        svc = self.gcs_service()
        self.gcs.objects["order/abc.stl"] = {"data": b"x", "content_type": "x", "custom_time": OLD}
        self.assertTrue(svc.touch("quote/abc.stl"))
        self.assertEqual(self.gcs.objects["order/abc.stl"]["custom_time"], NOW)

    def test_touch_prefers_the_quote_copy_when_both_exist(self):
        svc = self.gcs_service()
        for k in ("quote/abc.stl", "order/abc.stl"):
            self.gcs.objects[k] = {"data": b"x", "content_type": "x", "custom_time": OLD}
        svc.touch("quote/abc.stl")
        self.assertEqual(self.gcs.objects["quote/abc.stl"]["custom_time"], NOW)
        self.assertEqual(self.gcs.objects["order/abc.stl"]["custom_time"], OLD)

    def test_touch_of_a_legacy_key_makes_no_gcs_request(self):
        self.assertTrue(self.gcs_service().touch("6f1c0d1e-legacy.stl"))
        self.assertEqual(self.gcs.calls, [])


class TestGcsExistsFailure(_Base):

    def test_exists_error_fails_the_upload_cleanly_with_no_partial_state(self):
        svc = self.gcs_service()
        with patch.object(FakeBlob, "exists", side_effect=FakeForbidden("storage.objects.get denied")), \
             patch.object(ss, "logger") as log:
            ok, key, err = svc.store_deduped(b"payload", ".stl", "model/stl")
        self.assertEqual((ok, key), (False, None))
        self.assertIn("GCS storage upload failed", err)
        self.assertIn("storage.objects.get denied", err)
        self.assertEqual(self.gcs.objects, {})
        self.assertEqual(self.gcs.ops("upload"), [])
        log.error.assert_called_once()


class TestContentAddressing(_Base):

    def test_key_layout_and_extension_normalization(self):
        content = b"solid cube"
        digest = sha(content)
        self.assertEqual(content_key(content, ".STL"), f"quote/{digest}.stl")
        self.assertEqual(content_key(content, "stl"), f"quote/{digest}.stl")
        self.assertEqual(content_key(content, ".Step"), f"quote/{digest}.step")

    def test_bad_extension_is_rejected(self):
        for bad in ("../x", ".st/l", ".a b", "." + "a" * 40):
            with self.assertRaises(ValueError, msg=bad):
                content_key(b"x", bad)
        ok, key, err = self.gcs_service().store_deduped(b"x", "../../etc", "model/stl")
        self.assertFalse(ok)
        self.assertIsNone(key)
        self.assertEqual(self.gcs.calls, [])

    def test_gcs_second_store_of_identical_bytes_performs_no_upload(self):
        svc = self.gcs_service()
        content = b"same bytes" * 100
        ok1, key1, err1 = svc.store_deduped(content, ".stl", "model/stl")
        ok2, key2, err2 = svc.store_deduped(content, ".STL", "model/stl")
        self.assertTrue(ok1 and ok2, (err1, err2))
        self.assertEqual(key1, key2)
        self.assertEqual(key1, f"quote/{sha(content)}.stl")
        self.assertEqual(len(self.gcs.ops("upload")), 1, "identical bytes must be written exactly once")

    def test_local_second_store_of_identical_bytes_performs_no_write(self):
        svc = self.local_service()
        with patch.object(ss._LocalProvider, "put", autospec=True, side_effect=ss._LocalProvider.put) as put:
            _, key1, _ = svc.store_deduped(b"abc", ".stl", "model/stl")
            _, key2, _ = svc.store_deduped(b"abc", ".stl", "model/stl")
        self.assertEqual(key1, key2)
        self.assertEqual(put.call_count, 1)
        # slash key => subdirectory created on local disk
        self.assertEqual((Path(self.tmp) / key1).read_bytes(), b"abc")

    def test_different_bytes_get_different_keys(self):
        svc = self.gcs_service()
        _, k1, _ = svc.store_deduped(b"one", ".stl", "model/stl")
        _, k2, _ = svc.store_deduped(b"two", ".stl", "model/stl")
        self.assertNotEqual(k1, k2)
        self.assertEqual(len(self.gcs.ops("upload")), 2)

    def test_new_upload_sets_custom_time_on_create(self):
        _, key, _ = self.gcs_service().store_deduped(b"fresh", ".stl", "model/stl")
        self.assertEqual(self.gcs.objects[key]["custom_time"], NOW)

    def test_dedupe_hit_touches_the_existing_object(self):
        svc = self.gcs_service()
        _, key, _ = svc.store_deduped(b"payload", ".stl", "model/stl")
        self.gcs.objects[key]["custom_time"] = OLD  # 40 days ago: about to expire
        svc.store_deduped(b"payload", ".stl", "model/stl")
        self.assertEqual(self.gcs.objects[key]["custom_time"], NOW)
        self.assertEqual(len(self.gcs.ops("upload")), 1)

    def test_dedupe_hit_on_promoted_order_copy_after_quote_copy_expired(self):
        content = b"bought earlier"
        svc = self.gcs_service()
        _, key, _ = svc.store_deduped(content, ".stl", "model/stl")
        svc.promote_to_order(key)
        del self.gcs.objects[key]  # lifecycle removed the quote/ copy
        self.gcs.objects["order/" + key[len("quote/"):]]["custom_time"] = OLD
        self.gcs.calls.clear()

        ok, key2, _ = svc.store_deduped(content, ".stl", "model/stl")

        self.assertTrue(ok)
        self.assertEqual(key2, key)  # customers still get the quote/ key ...
        self.assertEqual(self.gcs.ops("upload"), [])  # ... but nothing is rewritten
        self.assertEqual(self.gcs.objects["order/" + key[len("quote/"):]]["custom_time"], NOW)
        content_read, _, code = svc.get_file_content(key)  # ... and it still downloads
        self.assertEqual((content_read, code), (content, 200))

    def test_concurrent_first_upload_loser_is_a_noop_success(self):
        # Two requests both saw "absent"; the other one's write lands first, so
        # ours must not overwrite (if_generation_match=0 -> 412) and must succeed.
        svc = self.gcs_service()
        key = content_key(b"race", ".stl")
        self.gcs.objects[key] = {"data": b"race", "content_type": "x", "custom_time": OLD}
        with patch.object(FakeBlob, "exists", return_value=False):
            ok, got, err = svc.store_deduped(b"race", ".stl", "model/stl")
        self.assertTrue(ok, err)
        self.assertEqual(got, key)
        self.assertEqual(self.gcs.objects[key]["custom_time"], OLD)  # untouched, not overwritten

    def test_object_deleted_between_exists_and_touch_is_rewritten(self):
        svc = self.gcs_service()
        with patch.object(FakeBlob, "exists", return_value=True):
            ok, key, err = svc.store_deduped(b"gone", ".stl", "model/stl")
        self.assertTrue(ok, err)
        self.assertIn(key, self.gcs.objects)

    def test_gcs_upload_failure_is_reported_not_swallowed(self):
        self.gcs.fail_with = FakeForbidden("caller does not have storage.objects.create")
        with patch.object(ss, "logger") as log:
            ok, key, err = self.gcs_service().store_deduped(b"x", ".stl", "model/stl")
        self.assertFalse(ok)
        self.assertIsNone(key)
        self.assertIn("GCS storage upload failed", err)
        log.error.assert_called_once()


class TestRetention(_Base):

    def test_touch_sets_custom_time_now(self):
        svc = self.gcs_service()
        self.gcs.objects["quote/a.stl"] = {"data": b"a", "content_type": "x", "custom_time": OLD}
        self.assertTrue(svc.touch("quote/a.stl"))
        self.assertEqual(self.gcs.objects["quote/a.stl"]["custom_time"], NOW)

    def test_touch_missing_object_returns_false(self):
        self.assertFalse(self.gcs_service().touch("quote/nope.stl"))

    def test_touch_and_promote_are_noops_on_local_and_supabase(self):
        sb = MagicMock()
        for svc in (
            self.local_service(),
            StorageService(upload_dir=self.tmp, backend="supabase"),
        ):
            with patch.object(svc, "_get_supabase_client", return_value=sb):
                self.assertTrue(svc.touch("quote/a.stl"))
                self.assertEqual(svc.promote_to_order("quote/a.stl"), "quote/a.stl")
        sb.storage.from_.assert_not_called()

    def test_promote_copies_quote_to_order_and_restarts_the_clock(self):
        svc = self.gcs_service()
        # Quote object is old (customTime 40d ago). A server-side copy inherits
        # that, so the promote must explicitly reset the COPY's clock.
        self.gcs.objects["quote/abc.stl"] = {"data": b"stl", "content_type": "model/stl", "custom_time": OLD}

        new_key = svc.promote_to_order("quote/abc.stl")

        self.assertEqual(new_key, "order/abc.stl")
        self.assertEqual(self.gcs.objects["order/abc.stl"]["data"], b"stl")
        self.assertEqual(self.gcs.objects["order/abc.stl"]["custom_time"], NOW)
        self.assertIn("quote/abc.stl", self.gcs.objects)  # source is left for its own expiry

    def test_promote_is_idempotent(self):
        svc = self.gcs_service()
        self.gcs.objects["quote/abc.stl"] = {"data": b"stl", "content_type": "x", "custom_time": OLD}
        self.assertEqual(svc.promote_to_order("quote/abc.stl"), "order/abc.stl")
        self.gcs.objects["order/abc.stl"]["custom_time"] = OLD
        self.assertEqual(svc.promote_to_order("quote/abc.stl"), "order/abc.stl")  # 2nd order, same file
        self.assertEqual(self.gcs.objects["order/abc.stl"]["custom_time"], NOW)  # clock restarted
        self.assertEqual(self.gcs.objects["order/abc.stl"]["data"], b"stl")

    def test_promote_after_quote_copy_already_gone_but_order_copy_exists(self):
        svc = self.gcs_service()
        self.gcs.objects["order/abc.stl"] = {"data": b"stl", "content_type": "x", "custom_time": OLD}
        self.assertEqual(svc.promote_to_order("quote/abc.stl"), "order/abc.stl")

    def test_promote_when_file_is_nowhere_raises(self):
        with self.assertRaises(FileNotFoundError):
            self.gcs_service().promote_to_order("quote/missing.stl")

    def test_promote_ignores_legacy_flat_keys(self):
        svc = self.gcs_service()
        self.assertEqual(svc.promote_to_order("6f1c0d1e-legacy.stl"), "6f1c0d1e-legacy.stl")
        self.assertEqual(self.gcs.calls, [])

    def test_read_falls_back_to_order_copy_when_quote_copy_is_deleted(self):
        svc = self.gcs_service()
        _, key, _ = svc.store_deduped(b"kept for the order", ".stl", "model/stl")
        svc.promote_to_order(key)
        del self.gcs.objects[key]  # the 35-day lifecycle rule fired

        content, err, code = svc.get_file_content(key)

        self.assertEqual((content, err, code), (b"kept for the order", None, 200))

    def test_bare_content_name_resolves_like_the_frontend_builds_it(self):
        # The frontend rebuilds /api/files/<last URL segment> (drops "quote/").
        svc = self.gcs_service()
        _, key, _ = svc.store_deduped(b"bare", ".stl", "model/stl")
        bare = key.split("/", 1)[1]
        self.assertEqual(svc.get_file_content(bare)[2], 200)
        svc.promote_to_order(key)
        del self.gcs.objects[key]
        self.assertEqual(svc.get_file_content(bare)[0], b"bare")

    def test_missing_everywhere_is_404(self):
        content, err, code = self.gcs_service().get_file_content("quote/" + "0" * 64 + ".stl")
        self.assertEqual((content, code), (None, 404))
        self.assertIsInstance(err, str)

    def test_gcs_permission_error_is_500_not_a_fake_404(self):
        self.gcs.fail_with = FakeForbidden("denied")
        content, err, code = self.gcs_service().get_file_content("quote/a.stl")
        self.assertIsNone(content)
        self.assertEqual(code, 500)


class TestPathTraversal(_Base):
    BAD_KEYS = ["../x.stl", "quote/../../etc/passwd", "/etc/passwd", "quote//x.stl",
                "quote/./x.stl", "quote\\..\\x.stl", "", "a\x00b.stl"]

    def test_is_safe_key(self):
        for k in self.BAD_KEYS:
            self.assertFalse(is_safe_key(k), repr(k))
        for k in ("a.stl", "quote/" + "a" * 64 + ".stl", "order/x.stl"):
            self.assertTrue(is_safe_key(k), k)

    def test_store_file_rejects_traversal_on_every_provider(self):
        for svc in (self.local_service(), self.gcs_service()):
            for k in self.BAD_KEYS:
                ok, err = svc.store_file(k, b"x", "x/y")
                self.assertFalse(ok, repr(k))
                self.assertIn("Security error", err)
        self.assertEqual(self.gcs.calls, [])
        self.assertEqual(list(Path(self.tmp).iterdir()), [])

    def test_get_rejects_traversal_with_400_before_touching_storage(self):
        for svc in (self.local_service(), self.gcs_service()):
            for k in self.BAD_KEYS:
                self.assertEqual(svc.get_file_content(k)[2], 400, repr(k))
        self.assertEqual(self.gcs.calls, [])

    def test_touch_and_promote_reject_traversal(self):
        svc = self.gcs_service()
        with self.assertRaises(StorageKeyError):
            svc.touch("quote/../../x")
        with self.assertRaises(StorageKeyError):
            svc.promote_to_order("quote/../../x")
        self.assertEqual(self.gcs.calls, [])

    def test_local_provider_second_layer_rejects_escape(self):
        # Belt and braces: even if a caller skipped is_safe_key, the provider
        # itself refuses a path that resolves outside upload_dir.
        provider = ss._LocalProvider(Path(self.tmp).resolve())
        with self.assertRaises(StorageKeyError):
            provider.put("../escape.stl", b"x", "x/y")
        self.assertFalse((Path(self.tmp).parent / "escape.stl").exists())


class TestKeyFromFileUrl(unittest.TestCase):

    def test_slash_key_after_api_files_marker(self):
        url = "https://api.example.com/api/files/quote/" + "a" * 64 + ".stl"
        self.assertEqual(key_from_file_url(url), "quote/" + "a" * 64 + ".stl")

    def test_legacy_flat_url_and_urls_without_marker_use_last_segment(self):
        self.assertEqual(key_from_file_url("https://h/api/files/uuid-1.stl"), "uuid-1.stl")
        self.assertEqual(key_from_file_url("http://testserver/files/uuid-2.stl"), "uuid-2.stl")
        self.assertEqual(key_from_file_url("uploads/uuid-3.stl"), "uuid-3.stl")

    def test_query_string_is_ignored_and_empty_is_empty(self):
        self.assertEqual(key_from_file_url("https://h/api/files/quote/a.stl?x=1#y"), "quote/a.stl")
        self.assertEqual(key_from_file_url(""), "")


if __name__ == "__main__":
    unittest.main()
