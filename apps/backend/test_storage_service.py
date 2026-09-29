"""
StorageService Unit Tests
==========================
Tests the local disk provider, GCS loud failure mode, path traversal security,
and error handling in app/services/storage_service.py.
"""

import unittest
import tempfile
import shutil
from pathlib import Path
from unittest.mock import MagicMock, patch

from app.services.storage_service import StorageService


class TestStorageService(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.mkdtemp()
        self.storage = StorageService(upload_dir=self.temp_dir, backend="local")

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_store_and_retrieve_file_local(self):
        filename = "test_cube.stl"
        content = b"fake-stl-binary-data"
        content_type = "model/stl"

        success, err_msg = self.storage.store_file(filename, content, content_type)
        self.assertTrue(success)
        self.assertIsNone(err_msg)

        read_content, err, code = self.storage.get_file_content(filename)
        self.assertEqual(code, 200)
        self.assertIsNone(err)
        self.assertEqual(read_content, content)

    def test_retrieve_non_existent_file_returns_404(self):
        read_content, err, code = self.storage.get_file_content("non_existent.stl")
        self.assertEqual(code, 404)
        self.assertIsInstance(err, str)
        self.assertIsNone(read_content)

    def test_path_traversal_security_rejected(self):
        filename = "../../../etc/passwd"
        content = b"malicious-payload"
        success, err_msg = self.storage.store_file(filename, content, "application/octet-stream")
        self.assertFalse(success)
        self.assertIsNotNone(err_msg)
        self.assertIn("Security error", err_msg or "")

    def test_gcs_upload_failure_fails_loudly(self):
        """When GCS is selected but the upload throws, store_file must fail loudly (False, error)
        rather than silently writing to ephemeral local disk."""
        client = MagicMock()
        client.bucket.return_value.blob.return_value.upload_from_string.side_effect = Exception(
            "Bucket quota exceeded or credential expired"
        )
        storage = StorageService(upload_dir=self.temp_dir, backend="gcs", gcs_bucket="b", gcs_client=client)

        filename = "failed_cloud_model.stl"
        with patch("app.services.storage_service.logger") as mock_logger:
            success, err_msg = storage.store_file(filename, b"bytes", "model/stl")
            self.assertFalse(success, "Must not return success when cloud upload fails")
            self.assertIn("GCS storage upload failed", err_msg or "")
            local_file = Path(self.temp_dir) / filename
            self.assertFalse(local_file.exists(), "Must not write to ephemeral local disk on cloud failure")
            mock_logger.error.assert_called_once()


if __name__ == "__main__":
    unittest.main()
