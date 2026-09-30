"""
Tier 2 backend — the real call to `apps/slicer-service` (E11).
==============================================================

`contracts/estimate.md` §1 makes CuraEngine the primary FDM engine and this
service the single entry point for it. `SlicerBackend.slice()` posts the
mesh to slicer-service's `POST /analyze`, and every way that can go wrong
becomes a `SlicerUnavailable` carrying the contract §4 `fallback` block
(`attemptedBackend` / `reason` / `detail` / `retryable` / `retryAfterS`),
classified from what actually happened on the wire:

| What happened | `reason` | `retryable` | `backend=slicer` status |
|---|---|---|---|
| no `SLICER_SERVICE_URL`, connection refused, DNS failure, 503 | `unavailable` | yes (no URL: no) | 503 |
| our client timeout (`timeoutMs`) | `timeout` | yes | 504 |
| slicer-service's own CuraEngine budget ran out (its 504) | `timeout` | no — the same mesh will run out again | 504 |
| any other 5xx | `error` | yes | 503 |
| 4xx (slicer rejected the call) | `error` | no | 503 |
| 2xx that is not a usable slice (bad JSON, missing fields, near-zero output, slicer 422) | `invalid_output` | no | 503 |

The request mapping (which contract field becomes which form field, and the
`materialKey` shape that actually resolves) lives in `tier2_settings.py`,
next to the settings verification it has to agree with.

`SLICER_SERVICE_URL` defaults to `http://localhost:8002` — the repo-wide
convention (`docker-compose.yml`, the backend's own default). Setting it to
an empty string disables Tier 2 explicitly.
"""

from __future__ import annotations

import os
import time
from dataclasses import dataclass
from typing import Optional

import httpx

from models import FallbackOut

_cached_tokens: dict[str, str] = {}
_token_expiries: dict[str, float] = {}

def get_cloud_run_identity_token(audience: str) -> Optional[str]:
    """
    WARNING: A duplicate of this OIDC fetch/cache logic exists in apps/backend/app/api/core/gcp_auth.py.
    Keep both in sync until extracted to a shared internal package.
    """
    global _cached_tokens, _token_expiries
    now = time.time()
    if audience in _cached_tokens and now < _token_expiries.get(audience, 0):
        return _cached_tokens[audience]
    try:
        from google.auth.transport.requests import Request
        import google.oauth2.id_token
        req = Request()
        token = google.oauth2.id_token.fetch_id_token(req, audience)
        _cached_tokens[audience] = token
        _token_expiries[audience] = now + (50 * 60)
        return token
    except Exception:
        return None

DEFAULT_SLICER_SERVICE_URL = "http://localhost:8002"

# Retry hints, in seconds. A refused connection is usually a cold start or a
# deploy; a timeout is load. Neither is a statement about the mesh.
RETRY_AFTER_UNAVAILABLE_S = 60
RETRY_AFTER_TIMEOUT_S = 300
RETRY_AFTER_ERROR_S = 120

# The fields pricing reads from /analyze's `slicer` block. A 2xx missing any
# of them is `invalid_output`, not a zero.
REQUIRED_SLICER_FIELDS = (
    "printTimeSeconds",
    "filamentVolumeMm3",
    "layers",
    "supportVolumeMm3",
    "infillVolumeMm3",
    "shellVolumeMm3",
)


class SlicerUnavailable(RuntimeError):
    """Tier 2 could not produce a number. Carries contract §4's fallback block."""

    def __init__(
        self,
        detail: str,
        reason: str = "unavailable",
        retryable: bool = True,
        retry_after_s: Optional[int] = RETRY_AFTER_UNAVAILABLE_S,
    ):
        super().__init__(detail)
        self.detail = detail
        self.reason = reason
        self.retryable = retryable
        self.retry_after_s = retry_after_s if retryable else None

    @property
    def http_status(self) -> int:
        """Contract §6 status when `backend=slicer` demanded Tier 2."""
        return 504 if self.reason == "timeout" else 503

    def as_fallback(self) -> FallbackOut:
        return FallbackOut(
            attemptedBackend="slicer",
            reason=self.reason,  # type: ignore[arg-type]
            detail=self.detail,
            retryable=self.retryable,
            retryAfterS=self.retry_after_s,
        )


@dataclass
class SliceResult:
    slicer: dict          # /analyze's `slicer` block, validated
    geometry: dict        # /analyze's `geometry` block
    elapsed_ms: float


def _detail(resp: httpx.Response) -> str:
    try:
        body = resp.json()
        d = body.get("detail", body) if isinstance(body, dict) else body
    except ValueError:
        d = resp.text
    s = str(d)
    return s if len(s) <= 500 else s[:500] + "…"


class SlicerBackend:
    def __init__(
        self,
        base_url: Optional[str] = None,
        transport: Optional[httpx.BaseTransport] = None,
    ):
        self.base_url = (base_url or "").rstrip("/") or None
        # Injectable so tests can drive every failure class through the real
        # client code path (httpx.MockTransport) as well as real sockets.
        self._transport = transport

    def _client(self, timeout: httpx.Timeout) -> httpx.Client:
        return httpx.Client(timeout=timeout, transport=self._transport)

    def healthy(self) -> bool:
        if not self.base_url:
            return False
        try:
            with self._client(httpx.Timeout(3.0)) as c:
                return c.get(f"{self.base_url}/health").status_code == 200
        except Exception:  # noqa: BLE001 - health is best effort
            return False

    def slice(self, mesh_path: str, form: dict[str, str], timeout_s: float) -> SliceResult:
        """POST the mesh to /analyze. Raises SlicerUnavailable on any failure."""
        if not self.base_url:
            raise SlicerUnavailable(
                "no SLICER_SERVICE_URL configured", reason="unavailable", retryable=False
            )
        url = f"{self.base_url}/analyze"
        # Connect fast, read for as long as the caller allowed.
        timeout = httpx.Timeout(timeout_s, connect=min(10.0, timeout_s))
        started = time.perf_counter()
        try:
            headers = {}
            token = get_cloud_run_identity_token(self.base_url)
            if token:
                headers["Authorization"] = f"Bearer {token}"
            with open(mesh_path, "rb") as fh, self._client(timeout) as c:
                resp = c.post(
                    url,
                    files={"file": ("part.stl", fh, "model/stl")},
                    data=form,
                    headers=headers,
                )
        except httpx.TimeoutException as exc:
            raise SlicerUnavailable(
                f"no response from slicer-service in {int(timeout_s * 1000)} ms ({type(exc).__name__})",
                reason="timeout", retryable=True, retry_after_s=RETRY_AFTER_TIMEOUT_S,
            ) from exc
        except httpx.TransportError as exc:
            raise SlicerUnavailable(
                f"could not reach slicer-service at {self.base_url}: {type(exc).__name__}: {exc}",
                reason="unavailable", retryable=True, retry_after_s=RETRY_AFTER_UNAVAILABLE_S,
            ) from exc

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        status = resp.status_code
        if status == 504:
            raise SlicerUnavailable(
                f"slicer-service: CuraEngine exceeded its time budget — {_detail(resp)}",
                reason="timeout", retryable=False,
            )
        if status == 503:
            raise SlicerUnavailable(
                f"slicer-service returned 503: {_detail(resp)}",
                reason="unavailable", retryable=True, retry_after_s=RETRY_AFTER_UNAVAILABLE_S,
            )
        if status == 422:
            # slicer-service's 422s are "mesh too complex to slice" and
            # "exit 0 but near-zero output" — both deterministic for this
            # mesh, and the second is literally invalid output.
            raise SlicerUnavailable(
                f"slicer-service rejected the slice output: {_detail(resp)}",
                reason="invalid_output", retryable=False,
            )
        if status >= 500:
            raise SlicerUnavailable(
                f"slicer-service returned {status}: {_detail(resp)}",
                reason="error", retryable=True, retry_after_s=RETRY_AFTER_ERROR_S,
            )
        if status >= 400:
            raise SlicerUnavailable(
                f"slicer-service rejected the request ({status}): {_detail(resp)}",
                reason="error", retryable=False,
            )
        if status != 200:
            raise SlicerUnavailable(
                f"slicer-service returned unexpected status {status}",
                reason="invalid_output", retryable=False,
            )

        try:
            body = resp.json()
        except ValueError as exc:
            raise SlicerUnavailable(
                "slicer-service returned a 200 that is not JSON",
                reason="invalid_output", retryable=False,
            ) from exc
        slicer = body.get("slicer") if isinstance(body, dict) else None
        if not isinstance(slicer, dict):
            raise SlicerUnavailable(
                "slicer-service response has no `slicer` block",
                reason="invalid_output", retryable=False,
            )
        missing = [k for k in REQUIRED_SLICER_FIELDS if not isinstance(slicer.get(k), (int, float))]
        if missing:
            raise SlicerUnavailable(
                f"slicer-service response is missing numeric field(s) {missing}",
                reason="invalid_output", retryable=False,
            )
        if slicer["printTimeSeconds"] <= 0 or slicer["filamentVolumeMm3"] <= 0 or slicer["layers"] <= 0:
            raise SlicerUnavailable(
                "slicer-service returned a zero slice "
                f"(printTimeSeconds={slicer['printTimeSeconds']}, "
                f"filamentVolumeMm3={slicer['filamentVolumeMm3']}, layers={slicer['layers']})",
                reason="invalid_output", retryable=False,
            )
        return SliceResult(slicer=slicer, geometry=body.get("geometry") or {}, elapsed_ms=elapsed_ms)


def default_backend() -> SlicerBackend:
    return SlicerBackend(os.environ.get("SLICER_SERVICE_URL", DEFAULT_SLICER_SERVICE_URL))
