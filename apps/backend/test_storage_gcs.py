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
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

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
        self.client.generation += 1
        self.client.objects[self.name] = {
            "data": bytes(data),
            "content_type": content_type,
            "custom_time": self.custom_time,
            "generation": self.client.generation,
            "metageneration": 1,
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
        obj = self.client.objects[self.name]
        obj["custom_time"] = self.custom_time
        # A metadata patch bumps the metageneration, as on real GCS.
        obj["metageneration"] = obj.get("metageneration", 1) + 1

    def delete(self, if_generation_match=None, if_metageneration_match=None):
        self.client.calls.append(("delete", self.name))
        if self.client.fail_with:
            raise self.client.fail_with
        if self.name not in self.client.objects:
            raise FakeNotFound("no such object")
        obj = self.client.objects[self.name]
        if if_generation_match is not None and obj.get("generation", 1) != if_generation_match:
            raise FakePreconditionFailed("generation changed")
        if if_metageneration_match is not None and obj.get("metageneration", 1) != if_metageneration_match:
            raise FakePreconditionFailed("metageneration changed")
        del self.client.objects[self.name]


class FakeBucket:
    def __init__(self, client, name):
        self.client = client
        self.name = name

    def blob(self, name):
        return FakeBlob(self.client, name)

    def get_blob(self, name):
        self.client.calls.append(("get_blob", name))
        obj = self.client.objects.get(name)
        if obj is None:
            return None
        blob = FakeBlob(self.client, name)
        blob.generation = obj.get("generation", 1)
        blob.metageneration = obj.get("metageneration", 1)
        return blob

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
        self.generation = 1000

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
    """Unset env means local disk; GCS is selected only by STORAGE_BACKEND=gcs."""

    def test_unset_uses_local_disk(self):
        svc = StorageService(upload_dir=self.tmp, gcs_client=self.gcs)
        with patch.object(ss, "settings", _settings("", "")):
            ok, err = svc.store_file("k.stl", b"x", "model/stl")
        self.assertTrue(ok, err)
        self.assertEqual((Path(self.tmp) / "k.stl").read_bytes(), b"x")
        self.assertEqual(self.gcs.calls, [])

    def test_unset_store_deduped_is_content_addressed_on_disk(self):
        svc = StorageService(upload_dir=self.tmp, gcs_client=self.gcs)
        with patch.object(ss, "settings", _settings("", "")):
            ok, key, err = svc.store_deduped(b"same bytes", ".stl", "model/stl")
        self.assertTrue(ok, err)
        self.assertEqual(key, f"quote/{sha(b'same bytes')}.stl")
        self.assertTrue((Path(self.tmp) / key).is_file())

    def test_gcs_bucket_alone_does_not_select_gcs(self):
        # GCS must be selected via STORAGE_BACKEND=gcs; a stray GCS_BUCKET is not enough.
        svc = StorageService(upload_dir=self.tmp, gcs_client=self.gcs)
        with patch.object(ss, "settings", _settings("", "some-bucket")):
            ok, _ = svc.store_file("k.stl", b"x", "model/stl")
        self.assertTrue(ok)
        self.assertEqual(self.gcs.calls, [])

    def test_gcs_selected_from_settings(self):
        svc = StorageService(upload_dir=self.tmp, gcs_client=self.gcs)
        with patch.object(ss, "settings", _settings("GCS", "prod-bucket")):  # case-insensitive
            ok, err = svc.store_file("k.stl", b"x", "model/stl")
        self.assertTrue(ok, err)
        self.assertIn("k.stl", self.gcs.objects)

    def test_gcs_without_bucket_fails_loudly(self):
        svc = StorageService(upload_dir=self.tmp, backend="gcs", gcs_client=self.gcs)
        with patch.object(ss, "settings", _settings("gcs", "")):
            ok, err = svc.store_file("k.stl", b"x", "model/stl")
        self.assertFalse(ok)
        self.assertIn("GCS_BUCKET", err)

    def test_supabase_is_no_longer_a_backend(self):
        # A stale STORAGE_BACKEND=supabase must fail loudly, not fall back to disk.
        svc = StorageService(upload_dir=self.tmp, backend="supabase")
        ok, err = svc.store_file("k.stl", b"x", "model/stl")
        self.assertFalse(ok)
        self.assertIn("STORAGE_BACKEND", err)
        self.assertFalse((Path(self.tmp) / "k.stl").exists())

    def test_unknown_backend_value_fails(self):
        svc = StorageService(upload_dir=self.tmp, backend="s3")
        ok, err = svc.store_file("k.stl", b"x", "model/stl")
        self.assertFalse(ok)
        self.assertIn("STORAGE_BACKEND", err)


class TestLegacyKeysUnderGcs(_Base):
    """
    Flat keys written before content addressing (<uuid>.stl) are read as-is from
    the bucket. Nothing else is consulted: a miss is a clean 404, an outage a 500.
    """

    LEGACY = "6f1c0d1e-2b3a-4c5d-8e9f-0a1b2c3d4e5f.stl"

    def test_legacy_key_is_read_from_gcs(self):
        svc = self.gcs_service()
        self.gcs.objects[self.LEGACY] = {"data": b"old file", "content_type": "x", "custom_time": None}
        self.assertEqual(svc.get_file_content(self.LEGACY), (b"old file", None, 200))

    def test_missing_legacy_key_is_a_clean_404(self):
        content, err, code = self.gcs_service().get_file_content(self.LEGACY)
        self.assertEqual((content, code), (None, 404))
        self.assertEqual(err, "File not found in storage.")
        self.assertEqual(self.gcs.ops("download"), [("download", self.LEGACY)])

    def test_gcs_outage_on_a_legacy_key_is_500_not_404(self):
        svc = self.gcs_service()
        self.gcs.fail_with = FakeForbidden("permission denied")
        content, err, code = svc.get_file_content(self.LEGACY)
        self.assertEqual((content, code), (None, 500))
        self.assertIn("permission denied", err)

    def test_promoting_a_legacy_key_warns_instead_of_silently_returning(self):
        svc = self.gcs_service()
        with patch.object(ss, "logger") as log:
            self.assertEqual(svc.promote_to_order(self.LEGACY), self.LEGACY)
        log.warning.assert_called_once()
        self.assertIn(self.LEGACY, log.warning.call_args.args[0])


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

    def test_touch_and_promote_are_noops_on_local(self):
        svc = self.local_service()
        self.assertTrue(svc.touch("quote/a.stl"))
        self.assertEqual(svc.promote_to_order("quote/a.stl"), "quote/a.stl")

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


class TestDeleteIfUnchanged(_Base):
    """The retention job deletes only what it saw: a touch (dedupe hit) or
    rewrite after it took the version makes the delete a 412 -> keep."""

    def _stored(self, svc, content=b"part"):
        ok, key, err = svc.store_deduped(content, ".stl", "model/stl")
        self.assertTrue(ok, err)
        return key

    def test_gcs_unchanged_object_is_deleted(self):
        svc = self.gcs_service()
        key = self._stored(svc)
        version = svc.object_version(key)
        self.assertEqual(svc.delete_if_unchanged(key, version), "deleted")
        self.assertNotIn(key, self.gcs.objects)

    def test_gcs_a_re_upload_after_the_version_was_taken_keeps_the_object(self):
        svc = self.gcs_service()
        key = self._stored(svc)
        version = svc.object_version(key)
        self._stored(svc)  # same bytes again: dedupe hit, touch -> metageneration + 1
        self.assertEqual(svc.delete_if_unchanged(key, version), "changed")
        self.assertIn(key, self.gcs.objects)

    def test_gcs_a_rewrite_after_the_version_was_taken_keeps_the_object(self):
        svc = self.gcs_service()
        key = self._stored(svc)
        version = svc.object_version(key)
        del self.gcs.objects[key]  # the lifecycle removed it ...
        self._stored(svc)          # ... and a customer uploaded it again
        self.assertEqual(svc.delete_if_unchanged(key, version), "changed")
        self.assertIn(key, self.gcs.objects)

    def test_an_object_absent_when_versioned_is_never_deleted(self):
        svc = self.gcs_service()
        self.assertIsNone(svc.object_version("quote/later.stl"))
        self.assertEqual(svc.delete_if_unchanged("quote/later.stl", None), "deleted")  # still absent
        key = self._stored(svc, b"later")
        self.assertEqual(svc.delete_if_unchanged(key, None), "changed")  # created since
        self.assertIn(key, self.gcs.objects)

    def test_a_provider_error_is_failed_not_deleted(self):
        svc = self.gcs_service()
        key = self._stored(svc)
        version = svc.object_version(key)
        self.gcs.fail_with = FakeForbidden("denied")
        self.assertEqual(svc.delete_if_unchanged(key, version), "failed")

    def test_local_uses_mtime(self):
        svc = self.local_service()
        key = self._stored(svc)
        version = svc.object_version(key)
        path = Path(self.tmp) / key
        os.utime(path, ns=(path.stat().st_atime_ns, path.stat().st_mtime_ns + 5_000_000_000))
        self.assertEqual(svc.delete_if_unchanged(key, version), "changed")
        self.assertTrue(path.is_file())
        self.assertEqual(svc.delete_if_unchanged(key, svc.object_version(key)), "deleted")
        self.assertFalse(path.is_file())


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
