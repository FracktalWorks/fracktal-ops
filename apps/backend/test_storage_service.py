"""
StorageService Unit Tests
==========================
Tests local disk fallback, Supabase storage calls, loud failure mode, path traversal security,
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
        self.storage = StorageService(upload_dir=self.temp_dir, bucket_name="test-bucket")

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    def test_store_and_retrieve_file_local_fallback(self):
        filename = "test_cube.stl"
        content = b"fake-stl-binary-data"
        content_type = "model/stl"

        # Force Supabase client to None to test local fallback
        with patch.object(self.storage, "_get_supabase_client", return_value=None):
            success, err_msg = self.storage.store_file(filename, content, content_type)
            self.assertTrue(success)
            self.assertIsNone(err_msg)

            # Retrieve content
            read_content, err, code = self.storage.get_file_content(filename)
            self.assertEqual(code, 200)
            self.assertIsNone(err)
            self.assertEqual(read_content, content)

    def test_retrieve_non_existent_file_returns_404(self):
        with patch.object(self.storage, "_get_supabase_client", return_value=None):
            read_content, err, code = self.storage.get_file_content("non_existent.stl")
            self.assertEqual(code, 404)
            self.assertIsInstance(err, str)
            self.assertIsNone(read_content)

    def test_path_traversal_security_rejected(self):
        with patch.object(self.storage, "_get_supabase_client", return_value=None):
            filename = "../../../etc/passwd"
            content = b"malicious-payload"
            success, err_msg = self.storage.store_file(filename, content, "application/octet-stream")
            self.assertFalse(success)
            self.assertIsNotNone(err_msg)
            self.assertIn("Security error", err_msg or "")

    def test_supabase_storage_upload_and_download(self):
        mock_supabase = MagicMock()
        mock_bucket = MagicMock()
        mock_supabase.storage.from_.return_value = mock_bucket

        filename = "cloud_model.stl"
        content = b"cloud-stl-bytes"

        mock_bucket.upload.return_value = {"path": filename}
        mock_bucket.download.return_value = content

        with patch.object(self.storage, "_get_supabase_client", return_value=mock_supabase):
            success, err = self.storage.store_file(filename, content, "model/stl")
            self.assertTrue(success)
            self.assertIsNone(err)
            mock_bucket.upload.assert_called_once()

            read_content, err, code = self.storage.get_file_content(filename)
            self.assertEqual(code, 200)
            self.assertEqual(read_content, content)
            mock_bucket.download.assert_called_once_with(filename)

    def test_supabase_upload_failure_fails_loudly(self):
        """When Supabase is configured but upload throws, store_file must fail loudly (False, error)
        rather than silently writing to ephemeral local disk."""
        mock_supabase = MagicMock()
        mock_bucket = MagicMock()
        mock_supabase.storage.from_.return_value = mock_bucket
        mock_bucket.upload.side_effect = Exception("Bucket quota exceeded or credential expired")

        filename = "failed_cloud_model.stl"
        content = b"bytes"

        with patch.object(self.storage, "_get_supabase_client", return_value=mock_supabase), \
             patch("app.services.storage_service.logger") as mock_logger:
            success, err_msg = self.storage.store_file(filename, content, "model/stl")
            self.assertFalse(success, "Must not return success when cloud upload fails")
            self.assertIsNotNone(err_msg)
            self.assertIn("Supabase storage upload failed", err_msg or "")
            # Ensure local disk fallback file was NOT created
            local_file = Path(self.temp_dir) / filename
            self.assertFalse(local_file.exists(), "Must not write to ephemeral local disk on cloud failure")
            mock_logger.error.assert_called_once()

    def test_supabase_upload_quota_exceeded_attribute_error_regression(self):
        """When Supabase storage3 crashes with AttributeError ('dict' object has no attribute 'text')
        due to 402 quota exceeded, store_file must return the user-friendly quota message and not fall back to local disk."""
        mock_supabase = MagicMock()
        mock_bucket = MagicMock()
        mock_supabase.storage.from_.return_value = mock_bucket
        # Simulate exact storage3 AttributeError signature on 402 exceed_storage_size_quota
        mock_bucket.upload.side_effect = AttributeError("'dict' object has no attribute 'text'")

        filename = "quota_exceeded_model_attr.stl"
        content = b"fake-stl-bytes"

        with patch.object(self.storage, "_get_supabase_client", return_value=mock_supabase), \
             patch("app.services.storage_service.logger") as mock_logger:
            success, err_msg = self.storage.store_file(filename, content, "model/stl")
            self.assertFalse(success, "Must return False as success value on quota failure")
            self.assertEqual(
                err_msg,
                "Supabase storage upload failed: Supabase rejected the upload (likely 402 exceed_storage_size_quota). Please check your Supabase project's storage usage."
            )
            # Ensure local disk fallback file was NOT created
            local_file = Path(self.temp_dir) / filename
            self.assertFalse(local_file.exists(), "Must not write to local disk when Supabase upload fails")
            mock_logger.error.assert_called_once()

    def test_supabase_upload_quota_exceeded_proper_api_error(self):
        """When Supabase returns a proper 402 quota error or exceed_storage_size_quota,
        store_file must correctly identify it and return the user-friendly message."""
        mock_supabase = MagicMock()
        mock_bucket = MagicMock()
        mock_supabase.storage.from_.return_value = mock_bucket
        
        class FakeStorageApiError(Exception):
            def __init__(self):
                self.status = 402
                super().__init__('{"message": "exceed_storage_size_quota"}')
                
        mock_bucket.upload.side_effect = FakeStorageApiError()

        filename = "quota_exceeded_model_api.stl"
        content = b"fake-stl-bytes"

        with patch.object(self.storage, "_get_supabase_client", return_value=mock_supabase), \
             patch("app.services.storage_service.logger") as mock_logger:
            success, err_msg = self.storage.store_file(filename, content, "model/stl")
            self.assertFalse(success, "Must return False as success value on quota failure")
            self.assertEqual(
                err_msg,
                "Supabase storage upload failed: Supabase rejected the upload (likely 402 exceed_storage_size_quota). Please check your Supabase project's storage usage."
            )
            local_file = Path(self.temp_dir) / filename
            self.assertFalse(local_file.exists())
            mock_logger.error.assert_called_once()


if __name__ == "__main__":
    unittest.main()
