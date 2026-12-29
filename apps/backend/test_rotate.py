"""
Tests for app/api/routes/rotate.py -- the "Optimise Model" rotation-bake
endpoint (PR #178). Added because the endpoint shipped with zero test
coverage despite mutating storage/DB state and depending on a rotation
composition order that must match apps/dfm and slicer-service exactly
(see rotate.py's own module docstring on Rz*Ry*Rx).

Two layers, matching this repo's existing convention (test_geometry.py,
test_pricing_engine.py):
  - Pure math/geometry helpers (_rotation_matrix_3x3, _apply_rotation_and_export)
    tested directly, no mocking.
  - The HTTP endpoint tested via httpx.AsyncClient + ASGITransport, mocking
    db/storage_service the same way test_routes_integration.py does for
    upload.py/pricing.py.
"""
import math
import unittest
import uuid
from io import BytesIO
from unittest.mock import AsyncMock, MagicMock, patch

import numpy as np
import trimesh
from httpx import ASGITransport, AsyncClient

from app.api.routes.rotate import _apply_rotation_and_export, _rotation_matrix_3x3
from main import app


def _box_stl_bytes(extents=(10.0, 20.0, 30.0)) -> bytes:
    """A real, valid binary STL for a box, used as rotation input."""
    mesh = trimesh.creation.box(extents=extents)
    return mesh.export(file_obj=None, file_type="stl")


class TestRotationMatrix(unittest.TestCase):
    """_rotation_matrix_3x3 -- pure math, no mocking needed."""

    def test_zero_rotation_is_identity(self):
        m = np.array(_rotation_matrix_3x3(0.0, 0.0, 0.0))
        np.testing.assert_allclose(m, np.eye(3), atol=1e-12)

    def test_90deg_about_z_rotates_x_axis_to_y_axis(self):
        m = np.array(_rotation_matrix_3x3(0.0, 0.0, 90.0))
        rotated = m @ np.array([1.0, 0.0, 0.0])
        np.testing.assert_allclose(rotated, [0.0, 1.0, 0.0], atol=1e-9)

    def test_90deg_about_x_rotates_y_axis_to_z_axis(self):
        m = np.array(_rotation_matrix_3x3(90.0, 0.0, 0.0))
        rotated = m @ np.array([0.0, 1.0, 0.0])
        np.testing.assert_allclose(rotated, [0.0, 0.0, 1.0], atol=1e-9)

    def test_composition_order_is_rz_ry_rx(self):
        """
        rotate.py's docstring claims Rz.Ry.Rx specifically (matching
        apps/dfm and slicer-service) -- a real, previously-fixed bug class
        in this codebase was rotation order mismatches producing a silently
        different pose than what DFM scored. Verify the matrix product
        order directly rather than trusting the docstring.
        """
        rx, ry, rz = 30.0, 45.0, 60.0
        actual = np.array(_rotation_matrix_3x3(rx, ry, rz))

        def axis_matrix(axis: str, deg: float) -> np.ndarray:
            t = math.radians(deg)
            c, s = math.cos(t), math.sin(t)
            if axis == "x":
                return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])
            if axis == "y":
                return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])
            return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])

        expected = axis_matrix("z", rz) @ axis_matrix("y", ry) @ axis_matrix("x", rx)
        np.testing.assert_allclose(actual, expected, atol=1e-9)

        # A different order (Rx.Ry.Rz) must NOT match -- this is the exact
        # failure mode the docstring warns about.
        wrong_order = axis_matrix("x", rx) @ axis_matrix("y", ry) @ axis_matrix("z", rz)
        self.assertFalse(np.allclose(actual, wrong_order, atol=1e-6))


class TestApplyRotationAndExport(unittest.TestCase):
    """_apply_rotation_and_export -- real trimesh geometry, no mocking."""

    def test_regrounds_mesh_so_min_bound_is_origin(self):
        content = _box_stl_bytes()
        rotated_bytes = _apply_rotation_and_export(content, 37.0, 12.0, 81.0)

        mesh = trimesh.load(BytesIO(rotated_bytes), file_type="stl", force="mesh")
        np.testing.assert_allclose(mesh.bounds[0], [0.0, 0.0, 0.0], atol=1e-6)

    def test_preserves_topology(self):
        content = _box_stl_bytes()
        original = trimesh.load(BytesIO(content), file_type="stl", force="mesh")

        rotated_bytes = _apply_rotation_and_export(content, 15.0, 0.0, 0.0)
        rotated = trimesh.load(BytesIO(rotated_bytes), file_type="stl", force="mesh")

        self.assertEqual(len(rotated.faces), len(original.faces))
        self.assertEqual(len(rotated.vertices), len(original.vertices))

    def test_zero_rotation_still_reground_but_shape_unchanged(self):
        # Box centered at the origin by default -- zero rotation should
        # still re-ground it flush to Z=0 (and X/Y=0), not leave it
        # straddling negative coordinates.
        content = _box_stl_bytes(extents=(10.0, 10.0, 10.0))
        rotated_bytes = _apply_rotation_and_export(content, 0.0, 0.0, 0.0)
        mesh = trimesh.load(BytesIO(rotated_bytes), file_type="stl", force="mesh")

        np.testing.assert_allclose(mesh.bounds[0], [0.0, 0.0, 0.0], atol=1e-6)
        np.testing.assert_allclose(mesh.extents, [10.0, 10.0, 10.0], atol=1e-6)

    def test_raises_value_error_on_empty_or_corrupt_content(self):
        with self.assertRaises(Exception):
            _apply_rotation_and_export(b"not a real stl file", 10.0, 0.0, 0.0)


async def _no_rate_limit(self, request):
    return None


class TestRotateAndSaveEndpoint(unittest.IsolatedAsyncioTestCase):
    """POST /api/files/rotate-and-save -- HTTP-level, db/storage mocked."""

    async def asyncSetUp(self):
        # Endpoint behaviour, not the limiter (covered below): many calls here.
        limiter = patch("app.api.core.rate_limit.ComputeRateLimit.__call__", new=_no_rate_limit)
        limiter.start()
        self.addCleanup(limiter.stop)
        self.transport = ASGITransport(app=app)
        self.base_url = "http://testserver"
        self.file_id = str(uuid.uuid4())
        # The file's link -- its key is the content hash (H1: no bare ids).
        self.file_url = "http://testserver/api/files/quote/" + "cd" * 32 + ".stl"

    def _uploaded_file(self, file_type=".stl"):
        return MagicMock(
            id=self.file_id,
            fileType=file_type,
            fileUrl=self.file_url,
            originalName="bracket.stl",
        )

    async def test_rejects_zero_rotation(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            res = await client.post("/api/files/rotate-and-save", json={
                "fileUrl": self.file_url,
                "rotationXDeg": 0.0, "rotationYDeg": 0.0, "rotationZDeg": 0.0,
            })
        self.assertEqual(res.status_code, 400)
        self.assertIn("non-zero", res.json()["detail"])

    async def test_rejects_a_link_that_is_not_an_uploaded_file(self):
        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            res = await client.post("/api/files/rotate-and-save", json={
                "fileUrl": "https://evil.example/model.stl",
                "rotationXDeg": 45.0,
            })
        self.assertEqual(res.status_code, 400)

    async def test_a_bare_file_id_is_no_longer_accepted(self):
        # H1: an UploadedFile id alone (they appear in other responses) must
        # not be enough to rotate and copy someone's model.
        async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
            res = await client.post("/api/files/rotate-and-save", json={
                "uploadedFileId": self.file_id, "rotationXDeg": 45.0,
            })
        self.assertEqual(res.status_code, 422)

    async def test_404_when_file_not_found(self):
        with patch("app.api.routes.rotate.db") as mock_db:
            mock_db.uploadedfile.find_first = AsyncMock(return_value=None)
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/files/rotate-and-save", json={
                    "fileUrl": self.file_url,
                    "rotationXDeg": 45.0,
                })
        self.assertEqual(res.status_code, 404)

    async def test_422_for_non_stl_file(self):
        with patch("app.api.routes.rotate.db") as mock_db:
            mock_db.uploadedfile.find_first = AsyncMock(
                return_value=self._uploaded_file(file_type=".step")
            )
            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/files/rotate-and-save", json={
                    "fileUrl": self.file_url,
                    "rotationXDeg": 45.0,
                })
        self.assertEqual(res.status_code, 422)

    async def test_success_creates_new_record_with_pending_geometry(self):
        content = _box_stl_bytes()
        new_record = MagicMock(id="new-file-id-1")

        with patch("app.api.routes.rotate.db") as mock_db, \
             patch("app.api.routes.rotate.storage_service") as mock_storage:

            mock_db.uploadedfile.find_first = AsyncMock(return_value=self._uploaded_file())
            mock_db.uploadedfile.create = AsyncMock(return_value=new_record)
            mock_storage.get_file_content.return_value = (content, None, 200)
            mock_storage.store_deduped.return_value = (True, "quote/" + "ab" * 32 + ".stl", None)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/files/rotate-and-save", json={
                    "fileUrl": self.file_url,
                    "rotationXDeg": 30.0, "rotationYDeg": 0.0, "rotationZDeg": 90.0,
                })

        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertEqual(body["uploadedFileId"], "new-file-id-1")
        # The new file's link, so pricing uses the rotated model.
        self.assertIn("/api/files/quote/", body["fileUrl"])
        self.assertEqual(mock_db.uploadedfile.find_first.call_args.kwargs["where"], {"fileUrl": self.file_url})
        self.assertEqual(body["originalFileId"], self.file_id)
        self.assertEqual(body["storedFilename"], "bracket_opt.stl")
        self.assertEqual(body["appliedRotation"], [30.0, 0.0, 90.0])

        # Geometry fields must be null / pending -- re-analyzed at
        # /pricing/calculate time under the single-slice architecture, not
        # baked in here.
        create_kwargs = mock_db.uploadedfile.create.call_args.kwargs["data"]
        self.assertIsNone(create_kwargs["volumeMm3"])
        self.assertIsNone(create_kwargs["isManifold"])
        self.assertEqual(create_kwargs["analysisStatus"], "pending")
        self.assertEqual(create_kwargs["originalName"], "bracket_opt.stl")

    async def test_500_when_storage_write_fails(self):
        content = _box_stl_bytes()
        with patch("app.api.routes.rotate.db") as mock_db, \
             patch("app.api.routes.rotate.storage_service") as mock_storage:

            mock_db.uploadedfile.find_first = AsyncMock(return_value=self._uploaded_file())
            mock_storage.get_file_content.return_value = (content, None, 200)
            mock_storage.store_deduped.return_value = (False, None, "disk full")

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/files/rotate-and-save", json={
                    "fileUrl": self.file_url,
                    "rotationXDeg": 45.0,
                })

        self.assertEqual(res.status_code, 500)
        # Logged, never sent to the caller (H2).
        self.assertNotIn("disk full", res.json()["detail"])

    async def test_provider_error_reading_original_is_500_with_old_message_but_missing_is_404(self):
        """Legacy-path status semantics: a provider outage must not look like a
        missing file (500 + the old "Failed to download original file: ..."
        message), while a genuinely missing file is a 404."""
        for result, expected_status, expected_text in (
            ((None, "connection reset by peer", 500), 500, "Could not read the original file"),
            ((None, "File not found in storage.", 404), 404, "not found"),
        ):
            with patch("app.api.routes.rotate.db") as mock_db, \
                 patch("app.api.routes.rotate.storage_service") as mock_storage:
                mock_db.uploadedfile.find_first = AsyncMock(return_value=self._uploaded_file())
                mock_storage.get_file_content.return_value = result
                async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                    res = await client.post("/api/files/rotate-and-save", json={
                        "fileUrl": self.file_url, "rotationXDeg": 45.0,
                    })
            self.assertEqual(res.status_code, expected_status)
            self.assertIn(expected_text, res.json()["detail"])

    async def test_400_when_uploaded_content_is_not_a_valid_mesh(self):
        with patch("app.api.routes.rotate.db") as mock_db, \
             patch("app.api.routes.rotate.storage_service") as mock_storage:

            mock_db.uploadedfile.find_first = AsyncMock(return_value=self._uploaded_file())
            mock_storage.get_file_content.return_value = (b"garbage, not an stl", None, 200)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/files/rotate-and-save", json={
                    "fileUrl": self.file_url,
                    "rotationXDeg": 45.0,
                })

        self.assertEqual(res.status_code, 400)

    async def test_422_when_uploaded_mesh_exceeds_complexity_ceiling(self):
        """A sub-30 MB STL declaring > 3M triangles must be rejected with 422 before trimesh parses it."""
        import struct
        header = b"test header".ljust(80, b"\x00")
        oversized_content = header + struct.pack("<I", 3_500_000)

        with patch("app.api.routes.rotate.db") as mock_db, \
             patch("app.api.routes.rotate.storage_service") as mock_storage, \
             patch("trimesh.load") as mock_trimesh_load:

            mock_db.uploadedfile.find_first = AsyncMock(return_value=self._uploaded_file())
            mock_storage.get_file_content.return_value = (oversized_content, None, 200)

            async with AsyncClient(transport=self.transport, base_url=self.base_url) as client:
                res = await client.post("/api/files/rotate-and-save", json={
                    "fileUrl": self.file_url,
                    "rotationXDeg": 45.0,
                })

            # Assert 422 Unprocessable Entity
            self.assertEqual(res.status_code, 422)
            self.assertIn("3,500,000", res.json()["detail"])
            self.assertIn("limit", res.json()["detail"])
            # Assert trimesh.load was never called (no memory blowup)
            mock_trimesh_load.assert_not_called()


class TestMeshLimitsCore(unittest.TestCase):
    def test_preload_rejects_oversized_binary_before_load(self):
        import struct
        from app.core.mesh_limits import check_mesh_complexity_preload, MeshTooComplexError, MAX_TRIANGLE_COUNT

        header = b"solid CAD model".ljust(80, b"\x00")
        data = header + struct.pack("<I", MAX_TRIANGLE_COUNT + 10)
        with self.assertRaises(MeshTooComplexError) as ctx:
            check_mesh_complexity_preload(data)
        self.assertIn(f"{MAX_TRIANGLE_COUNT:,}", str(ctx.exception))

    def test_preload_allows_normal_binary(self):
        import struct
        from app.core.mesh_limits import check_mesh_complexity_preload

        header = b"solid CAD model".ljust(80, b"\x00")
        data = header + struct.pack("<I", 500)
        count = check_mesh_complexity_preload(data)
        self.assertEqual(count, 500)


if __name__ == "__main__":
    unittest.main()


class TestRotateIsRateLimited(unittest.TestCase):
    def test_rotate_and_save_carries_the_compute_rate_limit(self):
        from app.api.core.rate_limit import ComputeRateLimit
        route = next(r for r in app.routes if getattr(r, "path", "") == "/api/files/rotate-and-save")
        limits = [d.call for d in route.dependant.dependencies if isinstance(d.call, ComputeRateLimit)]
        self.assertEqual([(l.route_type, l.fallback_budget) for l in limits], [("rotate", 10)])
