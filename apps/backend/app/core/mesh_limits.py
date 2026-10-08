"""
Mesh complexity limits and pre-load validation helpers.
Guards the server against out-of-memory crashes and resource exhaustion
from multi-million triangle models before trimesh.load() parses them into RAM.

This is a separate copy of apps/slicer-service/geometry.py's
check_mesh_complexity_preload() and its limits, not shared code: the two
services deploy independently. Keep MAX_TRIANGLE_COUNT,
NON_WATERTIGHT_TRIANGLE_LIMIT and the parsing rules in step with that file
(and apps/frontend/src/lib/safeStlLoad.ts) by hand when changing either.
"""

import io
import re
import struct
from pathlib import Path
from typing import BinaryIO, Optional, Union

NON_WATERTIGHT_TRIANGLE_LIMIT = 20_000
MAX_TRIANGLE_COUNT = 3_000_000


class MeshTooComplexError(ValueError):
    """
    Raised when a mesh exceeds complexity limits (e.g. triangle count ceiling).
    Subclasses ValueError for compatibility with generic 4xx handlers while allowing
    explicit 422 mapping.
    """

    def __init__(
        self,
        message: str,
        *,
        triangle_count: Optional[int] = None,
        limit: Optional[int] = None,
        code: str = "MESH_TRIANGLE_LIMIT",
    ):
        super().__init__(message)
        self.triangle_count = triangle_count
        self.limit = limit
        self.code = code


def _scan_ascii_stream(stream: BinaryIO, max_triangles: int) -> int:
    """
    Stream line-by-line through an ASCII STL without reading the entire file into memory.
    Counts lines starting with 'facet'.
    Raises MeshTooComplexError immediately if count exceeds max_triangles.
    """
    count = 0
    while True:
        line = stream.readline(65536)
        if not line:
            break
        stripped = line.lstrip().lower()
        if stripped.startswith(b"facet"):
            count += 1
            if count > max_triangles:
                raise MeshTooComplexError(
                    f"This mesh has at least {count:,} triangles, above the "
                    f"{max_triangles:,}-triangle limit — please simplify/decimate the mesh, "
                    "or contact support if this is a legitimate part that needs to be quoted.",
                    triangle_count=count,
                    limit=max_triangles,
                )
    return count


def _check_stream_complexity_preload(
    stream: BinaryIO,
    file_size: int,
    max_triangles: int,
) -> Optional[int]:
    """
    Inspects a binary or ASCII STL stream to check triangle count before trimesh.load().
    """
    if file_size < 84:
        stream.seek(0)
        sample = stream.read(84)
        if sample.lstrip().lower().startswith(b"solid"):
            stream.seek(0)
            return _scan_ascii_stream(stream, max_triangles)
        return 0

    header = stream.read(84)
    if len(header) < 84:
        return 0

    raw_count = struct.unpack("<I", header[80:84])[0]
    expected_binary_size = 84 + raw_count * 50

    # 1. Exact size match for binary STL: definitive binary format
    if file_size == expected_binary_size:
        if raw_count > max_triangles:
            raise MeshTooComplexError(
                f"This mesh specifies {raw_count:,} triangles, above the "
                f"{max_triangles:,}-triangle limit — please simplify/decimate the mesh, "
                "or contact support if this is a legitimate part that needs to be quoted.",
                triangle_count=raw_count,
                limit=max_triangles,
            )
        return raw_count

    # 2. Check if file starts with 'solid'
    starts_with_solid = header[:6].lstrip().lower().startswith(b"solid")

    if not starts_with_solid:
        # Binary (or malformed binary)
        if raw_count > max_triangles:
            raise MeshTooComplexError(
                f"This mesh specifies {raw_count:,} triangles, above the "
                f"{max_triangles:,}-triangle limit — please simplify/decimate the mesh, "
                "or contact support if this is a legitimate part that needs to be quoted.",
                triangle_count=raw_count,
                limit=max_triangles,
            )
        return raw_count

    # 3. Starts with 'solid'. Disambiguate ASCII STL vs binary STL starting with "solid".
    stream.seek(0)
    sample = stream.read(4096)
    has_null_bytes = b"\x00" in sample
    has_facet_keyword = bool(re.search(rb"\bfacet\b", sample, re.IGNORECASE))

    if has_null_bytes or not has_facet_keyword:
        if raw_count > max_triangles:
            raise MeshTooComplexError(
                f"This mesh specifies {raw_count:,} triangles, above the "
                f"{max_triangles:,}-triangle limit — please simplify/decimate the mesh, "
                "or contact support if this is a legitimate part that needs to be quoted.",
                triangle_count=raw_count,
                limit=max_triangles,
            )
        return raw_count

    # True ASCII STL
    stream.seek(0)
    return _scan_ascii_stream(stream, max_triangles)


def check_mesh_complexity_preload(
    source: Union[str, Path, bytes, BinaryIO],
    max_triangles: int = MAX_TRIANGLE_COUNT,
) -> Optional[int]:
    """
    Inspects an STL file, bytes, or buffer to reject oversized meshes BEFORE
    calling trimesh.load().
    """
    if isinstance(source, (str, Path)):
        file_path = Path(source)
        if not file_path.exists():
            return None
        file_size = file_path.stat().st_size
        if file_size == 0:
            raise ValueError(
                "The STL file has no valid geometry (empty or corrupted mesh) — "
                "re-export the STL and try again."
            )
        with open(file_path, "rb") as f:
            return _check_stream_complexity_preload(f, file_size, max_triangles)
    elif isinstance(source, (bytes, bytearray)):
        file_size = len(source)
        if file_size == 0:
            raise ValueError(
                "The STL file has no valid geometry (empty or corrupted mesh) — "
                "re-export the STL and try again."
            )
        bio = io.BytesIO(source)
        return _check_stream_complexity_preload(bio, file_size, max_triangles)
    elif hasattr(source, "read") and hasattr(source, "seek"):
        pos = source.tell()
        source.seek(0, 2)
        file_size = source.tell() - pos
        source.seek(pos)
        if file_size == 0:
            raise ValueError(
                "The STL file has no valid geometry (empty or corrupted mesh) — "
                "re-export the STL and try again."
            )
        result = _check_stream_complexity_preload(source, file_size, max_triangles)
        source.seek(pos)
        return result
    return None
