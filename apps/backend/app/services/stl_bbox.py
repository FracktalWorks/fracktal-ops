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

import hashlib
import re
from dataclasses import dataclass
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


# ── Streaming inspection (direct uploads, up to 300 MB) ─────────────────────
# A direct upload is checked where it lands in the bucket, without ever
# holding the whole file: the same header rules as above, the bounding box
# and the SHA-256, all from one pass over fixed-size chunks.


_HEAD_BYTES = 4096
# The longest unbroken run (no line break, no space) an ASCII STL may hold.
# No real token ("vertex", a number, a solid name) comes near it; anything
# longer is not an STL, and refusing it keeps the carry-over (and so memory)
# bounded however the bytes arrive.
_MAX_ASCII_CARRY = 64 * 1024


class NotAnStl(ValueError):
    """The bytes don't look like a binary or an ASCII STL."""


@dataclass(frozen=True)
class StlInspection:
    kind: str  # "binary" | "ascii"
    triangle_count: int
    bbox: Optional[list[float]]
    sha256: str
    size_bytes: int


def classify_stl_head(head: bytes, total_size: int) -> tuple[str, int]:
    """("binary", triangle_count) or ("ascii", 0) from the first bytes of a
    file of ``total_size`` bytes; raises NotAnStl. Same rules as
    ``_binary_vertices``: the declared triangle count must fit the size, and a
    padded binary must not look like ASCII."""
    if total_size >= 84 and len(head) >= 84:
        count = int.from_bytes(head[80:84], "little")
        size = 84 + count * _BINARY_TRIANGLE.itemsize
        if count > 0 and total_size >= size and (total_size == size or not _looks_ascii(head)):
            return "binary", count
    stripped = head.lstrip().lower()
    if stripped.startswith(b"solid") and b"\x00" not in head:
        return "ascii", 0
    raise NotAnStl("The file is not a binary or ASCII STL.")


class StlStreamInspector:
    """Feed the file in chunks of any size; ``finish()`` returns StlInspection.

    Memory stays at about one chunk: binary triangles are reduced to a running
    min/max per chunk, ASCII vertices likewise, and only a partial record (or
    line) is carried to the next chunk.
    """

    def __init__(self, total_size: int):
        self.total_size = total_size
        self._sha = hashlib.sha256()
        self._seen = 0
        self._head = bytearray()
        self._kind: Optional[str] = None
        self._count = 0
        self._carry = b""
        self._tri_bytes_left = 0
        self._ascii_vertices = 0
        self._min = np.full(3, np.inf)
        self._max = np.full(3, -np.inf)

    @property
    def kind(self) -> Optional[str]:
        return self._kind

    def feed(self, chunk: bytes) -> None:
        if not chunk:
            return
        self._sha.update(chunk)
        self._seen += len(chunk)
        if self._kind is None:
            self._head += chunk
            if len(self._head) < min(_HEAD_BYTES, self.total_size):
                return
            self._kind, self._count = classify_stl_head(bytes(self._head), self.total_size)
            pending = bytes(self._head)
            self._head = bytearray()
            if self._kind == "binary":
                self._tri_bytes_left = self._count * _BINARY_TRIANGLE.itemsize
                pending = pending[84:]
            self._consume(pending)
            return
        self._consume(chunk)

    def _consume(self, data: bytes) -> None:
        if self._kind == "binary":
            self._consume_binary(data)
        else:
            self._consume_ascii(data)

    def _update_bounds(self, vertices: np.ndarray) -> None:
        vertices = vertices[np.isfinite(vertices).all(axis=1)]
        if len(vertices):
            self._min = np.minimum(self._min, vertices.min(axis=0))
            self._max = np.maximum(self._max, vertices.max(axis=0))

    def _consume_binary(self, data: bytes) -> None:
        if self._tri_bytes_left <= 0:
            return  # padding after the declared triangles
        data = self._carry + data[: self._tri_bytes_left - len(self._carry)]
        whole = (len(data) // _BINARY_TRIANGLE.itemsize) * _BINARY_TRIANGLE.itemsize
        if whole:
            triangles = np.frombuffer(data, dtype=_BINARY_TRIANGLE, count=whole // _BINARY_TRIANGLE.itemsize)
            self._update_bounds(triangles["v"].reshape(-1, 3).astype(np.float64))
            self._tri_bytes_left -= whole
        self._carry = data[whole:]

    def _consume_ascii(self, data: bytes, final: bool = False) -> None:
        data = self._carry + data
        if final:
            cut = len(data)
        else:
            cut = data.rfind(b"\n") + 1
            if cut == 0:
                # No line break yet: fall back to the last space or tab.
                cut = max(data.rfind(b" "), data.rfind(b"\t"), data.rfind(b"\r")) + 1
        carry = data[cut:]
        if len(carry) > _MAX_ASCII_CARRY:
            # Never kept: a run this long means it isn't an ASCII STL.
            raise NotAnStl("The ASCII STL has a run of more than 64 KB with no line break or space.")
        self._carry = carry
        found = _ASCII_VERTEX.findall(data[:cut])
        if found:
            try:
                vertices = np.array(found).astype(np.float64)
            except ValueError:
                vertices = np.array(
                    [[_float_or_nan(c) for c in v] for v in found], dtype=np.float64
                )
            self._ascii_vertices += len(vertices)
            self._update_bounds(vertices)

    def finish(self) -> StlInspection:
        if self._kind is None:
            # A file smaller than the head buffer.
            self._kind, self._count = classify_stl_head(bytes(self._head), self.total_size)
            pending = bytes(self._head)
            self._head = bytearray()
            if self._kind == "binary":
                self._tri_bytes_left = self._count * _BINARY_TRIANGLE.itemsize
                pending = pending[84:]
            self._consume(pending)
        if self._kind == "ascii":
            self._consume_ascii(b"", final=True)
            if self._ascii_vertices < 3:
                # Not even one facet (three vertices).
                raise NotAnStl("The ASCII STL has no complete facet.")
            count = self._ascii_vertices // 3
        else:
            if self._tri_bytes_left > 0:
                raise NotAnStl("The binary STL is shorter than its triangle count says.")
            count = self._count
        bbox = None
        if np.isfinite(self._min).all() and np.isfinite(self._max).all():
            bbox = [round(float(e), 4) for e in (self._max - self._min)]
        return StlInspection(
            kind=self._kind,
            triangle_count=count,
            bbox=bbox,
            sha256=self._sha.hexdigest(),
            size_bytes=self._seen,
        )


def _float_or_nan(raw: bytes) -> float:
    try:
        return float(raw)
    except ValueError:
        return float("nan")
