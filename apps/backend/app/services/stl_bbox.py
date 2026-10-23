"""The bounding box of an STL, read straight from its bytes.

/pricing/calculate picks the machine (the cheapest available one the part
fits on and that can print the material) from the part's size, before it
slices. Upload stores no geometry and the slice writes it back only
afterwards, so on a file's first Calculate there was no size: the price fell
back to the flat default machine rate and the default printer, and every
later Calculate of the same file priced differently (found 2026-10-23 on
staging: the same ULTEM part ₹310.27 first, ₹368.66 after).

Reads vertex coordinates only (no mesh is built), so even a 50 MB file stays
cheap on the busiest endpoint. Same extents as the slicer's own geometry
(the un-rotated mesh); machine_selection applies the rotation itself.
"""

import re
from typing import Optional

import numpy as np

_BINARY_TRIANGLE = np.dtype([("normal", "<f4", (3,)), ("v", "<f4", (3, 3)), ("attr", "<u2")])
_ASCII_VERTEX = re.compile(rb"vertex\s+(\S+)\s+(\S+)\s+(\S+)")


def stl_bounding_box(content: bytes) -> Optional[list[float]]:
    """[x, y, z] extents in the file's units (mm), or None if it can't be read."""
    try:
        vertices = _binary_vertices(content)
        if vertices is None:
            vertices = _ascii_vertices(content)
        if vertices is None:
            return None
        vertices = vertices[np.isfinite(vertices).all(axis=1)]
        if len(vertices) == 0:
            return None
        extents = vertices.max(axis=0) - vertices.min(axis=0)
        return [round(float(e), 4) for e in extents]
    except Exception:
        return None


def _binary_vertices(content: bytes) -> Optional[np.ndarray]:
    if len(content) < 84:
        return None
    count = int.from_bytes(content[80:84], "little")
    size = 84 + count * _BINARY_TRIANGLE.itemsize
    # Exactly the declared size, or a header that isn't ASCII ("solid ...
    # facet ...") with that many triangles present (some exporters pad).
    if count == 0 or len(content) < size:
        return None
    if len(content) != size and _looks_ascii(content):
        return None
    triangles = np.frombuffer(content, dtype=_BINARY_TRIANGLE, count=count, offset=84)
    return triangles["v"].reshape(-1, 3).astype(np.float64)


def _looks_ascii(content: bytes) -> bool:
    head = content[:4096]
    return head.lstrip().lower().startswith(b"solid") and b"\x00" not in head and b"facet" in head.lower()


def _ascii_vertices(content: bytes) -> Optional[np.ndarray]:
    found = _ASCII_VERTEX.findall(content)
    if not found:
        return None
    return np.array([[float(x), float(y), float(z)] for x, y, z in found])
