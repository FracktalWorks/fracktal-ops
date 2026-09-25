import logging
import math
import subprocess
import tempfile
import os
from typing import Any, Optional
from fastapi import HTTPException

from cura_command import SlicerJobConfig, build_cura_command

logger = logging.getLogger("uvicorn")

try:
    # POSIX only (not available on Windows) -- this service's deploy target
    # is a Linux container, but local/dev machines here are Windows, so this4
    # import must not be load-bearing for the module to import at all.
    import resource
    _HAS_RESOURCE_MODULE = True
except ImportError:
    _HAS_RESOURCE_MODULE = False

# Cloud Run service upgraded to 4Gi memory (see docs/GCP-CLOUD-RUN-DEPLOY.md).
# CuraEngine subprocess capped at 3GB, leaving ~1GB headroom for the
# Python/FastAPI parent process to load and hold meshes in memory.
#
# IMPORTANT: previously set to 350MB/512MB-ceiling era (Render). Raised to 3GB
# after a confirmed production std::bad_alloc abort during a valid customer
# slice on 2026-09-09. This value was accidentally reverted to the old
# 350MB comment / 2GB constant in a bad merge on 2026-09-10 (see git blame) —
# if you're touching this line, check current Cloud Run memory allocation
# before changing it again.
_CURA_ENGINE_MEMORY_LIMIT_BYTES = 3 * 1024 * 1024 * 1024


# CuraEngine wall-clock budget (see slice_object's long timeout comment for
# the 60 s rationale). Supports get a larger budget: the 2026-09-21 real-
# binary check measured tree supports (FC-1's support_structure=tree) at ~3x
# the wall time of normal supports on the same organic mesh -- 82k-triangle
# watertight parts took 59-60 s locally (right at the old cap, and issue #232
# documented >181 s for this class of part on Cloud Run's slower vCPU, though
# such parts are now cleanly rejected by check_slicing_feasibility before slicing),
# versus 12.6 s for the identical mesh with no supports. Without this, making
# support_enable actually reach the engine (it never did on main after FC-1)
# turns every support-heavy organic quote into a 504. Bounded well under the
# backend's 300 s httpx timeout (apps/backend/app/api/routes/slicer.py).
# Both are env-tunable so ops can adjust without a code change.
DEFAULT_SLICE_TIMEOUT_S = 60
DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S = 180

# The hosting platform's own request deadline -- Cloud Run's `--timeout` for
# this service (docs/GCP-CLOUD-RUN-DEPLOY.md §4). It MUST stay in step with
# that deploy flag; test_slice_timeout.py reads the doc and fails if they
# drift. Why it matters (issue #246 gate 1): with both at 180 s, Cloud Run
# killed the *request* at 180 s while CuraEngine was still running, so the
# subprocess timeout below could never fire first -- the informative 504
# became Cloud Run's generic one, the CuraEngine child kept burning CPU in
# a slot nobody was waiting on (`asyncio.to_thread` doesn't stop it), and
# three of those 5xx responses trip the backend's circuit breaker for every
# customer. Upload, mesh parse, geometry analysis and grounding all run
# *before* the subprocess starts and the response is built after it, so the
# CuraEngine budget must leave head-room under the deadline.
DEFAULT_REQUEST_DEADLINE_S = 240
DEADLINE_MARGIN_S = 30


def request_deadline_seconds() -> int:
    """The deploy's request deadline; override with REQUEST_DEADLINE_S if the
    service is ever deployed with a different --timeout."""
    try:
        value = int(os.environ.get("REQUEST_DEADLINE_S", DEFAULT_REQUEST_DEADLINE_S))
    except ValueError:
        return DEFAULT_REQUEST_DEADLINE_S
    return value if value > 0 else DEFAULT_REQUEST_DEADLINE_S


def slice_timeout_seconds(support_enabled: bool) -> int:
    name = "SLICE_TIMEOUT_SUPPORT_S" if support_enabled else "SLICE_TIMEOUT_S"
    default = DEFAULT_SLICE_TIMEOUT_WITH_SUPPORT_S if support_enabled else DEFAULT_SLICE_TIMEOUT_S
    try:
        value = int(os.environ.get(name, default))
    except ValueError:
        return default
    if value <= 0:
        return default
    # An env override must not be able to recreate the gate-1 failure: cap
    # the CuraEngine budget below the request deadline.
    ceiling = max(request_deadline_seconds() - DEADLINE_MARGIN_S, 1)
    if value > ceiling:
        logger.warning(
            f"{name}={value}s exceeds the request deadline "
            f"({request_deadline_seconds()}s) minus a {DEADLINE_MARGIN_S}s margin; using {ceiling}s"
        )
        return ceiling
    return value


def _limit_child_memory() -> None:
    """preexec_fn target: runs in the forked child, before exec, POSIX-only."""
    try:
        resource.setrlimit(
            resource.RLIMIT_AS,
            (_CURA_ENGINE_MEMORY_LIMIT_BYTES, _CURA_ENGINE_MEMORY_LIMIT_BYTES),
        )
    except Exception:
        # Never let a memory-limit failure block the actual slice -- this is
        # a best-effort safety net, not a correctness requirement.
        pass


def _rotation_matrix_3x3(rx_deg: float, ry_deg: float, rz_deg: float) -> list[list[float]]:
    """
    Composes a 3x3 rotation matrix as Rz * Ry * Rx (rotate about X first,
    then Y, then Z) — MUST match apps/dfm/checks/orientation.py's
    _rotation_matrix() composition order exactly. That module's own
    HOW_IT_WORKS.md §3.9 documents this explicitly: a different order
    (e.g. Rx*Ry*Rz) produces a genuinely different final pose for the same
    (rx, ry, rz) triple whenever more than one axis is non-zero, so DFM's
    scored "best orientation" would silently NOT be what actually gets
    sliced if this drifted from that convention.
    """
    rx, ry, rz = math.radians(rx_deg), math.radians(ry_deg), math.radians(rz_deg)

    cx, sx = math.cos(rx), math.sin(rx)
    cy, sy = math.cos(ry), math.sin(ry)
    cz, sz = math.cos(rz), math.sin(rz)

    # Rx
    rx_m = [[1.0, 0.0, 0.0], [0.0, cx, -sx], [0.0, sx, cx]]
    # Ry
    ry_m = [[cy, 0.0, sy], [0.0, 1.0, 0.0], [-sy, 0.0, cy]]
    # Rz
    rz_m = [[cz, -sz, 0.0], [sz, cz, 0.0], [0.0, 0.0, 1.0]]

    def matmul(a, b):
        return [
            [sum(a[i][k] * b[k][j] for k in range(3)) for j in range(3)]
            for i in range(3)
        ]

    # Rz . Ry . Rx
    return matmul(matmul(rz_m, ry_m), rx_m)


def _rotate_stl(
    stl_path: str,
    rx_deg: float,
    ry_deg: float,
    rz_deg: float,
    mesh: Optional[Any] = None,
) -> str:
    """
    Physically rotates the mesh's vertices and writes a new temp STL file,
    returning its path. The caller is responsible for cleaning it up.

    Pass `mesh` (an already-loaded trimesh.Trimesh, e.g. from
    geometry.py's load_mesh()) to reuse it instead of re-parsing `stl_path`
    from disk a second time in the same request — the mesh is copied before
    any transform is applied, so the caller's own mesh object is never
    mutated. Falls back to loading `stl_path` itself when no mesh is given
    (kept for callers/tests that only have a path).

    Root cause (2026-08-04): CuraEngine's own `mesh_rotation_matrix` CLI
    setting (fdmprinter.def.json's "command_line_settings" category,
    explicitly documented as "only used if CuraEngine isn't called from
    the Cura frontend") turned out to be non-functional in this vendored
    engine build (5.5.0) — confirmed empirically: passing
    `-s mesh_rotation_matrix="[[...]]"` scoped to the loaded mesh produced
    byte-identical G-code to no rotation at all, at every scope tried,
    despite the setting having no "value" formula (i.e. not the H1-style
    frozen-formula issue) and being correctly attached to the mesh object
    per the engine's own -v debug dump. The desktop Cura app evidently
    applies mesh transforms to the mesh data itself before ever handing it
    to the engine, rather than relying on the engine to apply a transform
    setting — so that's what this does too. Verified working: rotating a
    20mm test cube 45° about X changed print time 2559s -> 3247s and
    filament 2373mm^3 -> 2801mm^3 (previously identical either way).
    Re-grounds to the bed after rotating (2026-08-13): the rotation above is
    applied about the mesh's original coordinate origin, not its footprint,
    so an arbitrary (rx, ry, rz) routinely leaves the mesh sitting partly or
    entirely at Z<0 — invisible to CuraEngine, which only slices geometry
    above the bed plane. Confirmed live: DFM's own recommended orientation
    for a real customer file (a 10x34x36mm part, applied rotation
    [0, 90, 0]) put the whole mesh at Z in [-10, 0] post-rotation. CuraEngine
    (both our vendored 5.5.0 build and Fracktory's real 5.9.2) slices this
    "successfully" — exit code 0 — but produces genuinely empty G-code: 0
    print time, 0 filament, 0 layers. Nothing downstream treats that as a
    failure (pricing.py only checks the HTTP status, not whether the
    numbers are non-zero), so the customer sees a real "Measured (Slice)"
    badge and gets charged the minimum-price floor for a slice that never
    actually happened. Translating the mesh so its lowest point sits at
    Z=0 (the same convention every un-rotated upload already satisfies)
    fixes it — verified: the same file/rotation went from 0s/0mm^3 to a
    real 3738s/8278mm^3 slice once re-grounded.
    Extended to X/Y (2026-08-17): the original fix only translated Z, but
    fdmprinter.def.json's own `machine_center_is_zero` defaults to false
    (resources/process/FDM/fdmprinter.def.json:264) — the origin is a bed
    *corner*, not its center, so the printable region is X,Y in
    [0, machine_width/depth], the identical "must be non-negative"
    constraint the Z fix already handles. A rotation whose bounding-box
    minimum lands at negative X or Y (e.g. one that swaps Y into Z's old
    role) reproduces the exact same "exit 0, empty G-code" failure on a
    different axis, unguarded by the Z-only translation. Re-grounding all
    three axes is the general form of the same fix, not a new one.
    """
    if mesh is not None:
        working_mesh = mesh.copy()
    else:
        from geometry import load_mesh
        working_mesh = load_mesh(stl_path)

    matrix_3x3 = _rotation_matrix_3x3(rx_deg, ry_deg, rz_deg)
    transform_4x4 = [row + [0] for row in matrix_3x3] + [[0, 0, 0, 1]]
    working_mesh.apply_transform(transform_4x4)
    working_mesh.apply_translation(-working_mesh.bounds[0])

    fd, rotated_path = tempfile.mkstemp(suffix='.stl', prefix='slicer_rotated_')
    os.close(fd)
    working_mesh.export(rotated_path)
    return rotated_path


# A mesh whose bounding-box minimum is within this of the origin is already
# "on the bed" -- not worth re-exporting the STL for.
_GROUNDING_TOLERANCE_MM = 1e-3


def _ground_stl(stl_path: str, mesh: Optional[Any] = None) -> Optional[str]:
    """
    Puts an UN-ROTATED mesh on the bed the same way _rotate_stl() does for a
    rotated one: translates it so its bounding-box minimum sits at
    (0, 0, 0). Returns the path of a temp STL copy (the caller cleans it up),
    or None when the mesh is already grounded and can be sliced as uploaded.

    Issue #255: grounding only ever happened as a side effect of a requested
    rotation, so any un-rotated upload whose lowest point wasn't already at
    Z >= 0 was silently under-quoted. CuraEngine only slices geometry above
    the bed plane, so a cube centred on the origin (Z in [-10, 10] -- a
    completely normal way for a CAD tool to author an STL) sliced only its
    upper half: 49 layers instead of ~100, 195 s / 361 mm^3 instead of
    358 s / 603 mm^3, with exit code 0 and no warning anywhere. The same
    holds for X/Y (machine_center_is_zero is false, the origin is a bed
    corner -- see _rotate_stl()'s docstring), and a mesh *floating* above
    the bed is not a sensible thing to price either, so all three axes are
    brought to zero, exactly like the rotated path. It also makes the quote
    independent of where in the model space the STL happened to be authored.

    Checks the bounds before copying so an already-grounded mesh (the common
    case for the corpus and for most slicer-exported files) costs nothing.
    """
    if mesh is None:
        # load_mesh() runs the pre-load complexity ceiling (#203) before
        # trimesh parses anything, the same way _rotate_stl()'s fallback
        # does. A too-complex mesh must fail the request, not be caught
        # below and sliced as uploaded -- so that error is re-raised.
        from geometry import MeshTooComplexError, load_mesh
        try:
            mesh = load_mesh(stl_path)
        except MeshTooComplexError:
            raise
        except Exception as e:
            # Grounding is a correctness improvement and must never be the
            # thing that fails a request: hand the original path on and let
            # CuraEngine report its own, more precise error for an
            # unreadable file. (main.py always passes the already-loaded
            # mesh, so this only affects path-only callers.)
            logger.warning(f"Could not load {stl_path} to ground it ({e}); slicing it as uploaded")
            return None

    offset = mesh.bounds[0]
    if all(abs(float(c)) <= _GROUNDING_TOLERANCE_MM for c in offset):
        return None

    working_mesh = mesh.copy()
    working_mesh.apply_translation(-offset)

    fd, grounded_path = tempfile.mkstemp(suffix='.stl', prefix='slicer_grounded_')
    os.close(fd)
    try:
        working_mesh.export(grounded_path)
    except BaseException:
        # Don't leak a half-written temp STL (e.g. disk full) into a
        # long-lived container; the caller never learns this path.
        try:
            os.remove(grounded_path)
        except OSError:
            pass
        raise
    return grounded_path


def slice_object(stl_path: str, config: dict[str, Any], mesh: Optional[Any] = None) -> dict[str, Any]:
    """
    Slices an STL file using CuraEngine via deterministic CLI command generation.
    Returns the path to the generated G-code file and the raw engine log output.
    The caller is responsible for cleaning up the G-code file after use.

    This call is synchronous and blocking (real subprocess.run against
    CuraEngine) — callers on the FastAPI request path should offload it via
    asyncio.to_thread/run_in_threadpool so the event loop (and /health)
    stays responsive for the full slice duration. See main.py.

    `mesh` (an already-loaded trimesh.Trimesh) is passed through to
    _rotate_stl() / _ground_stl(), so neither needs to re-parse `stl_path`
    from disk a second time — see load_mesh() in geometry.py, which the
    caller uses to load it once.
    """
    fd, gcode_path = tempfile.mkstemp(suffix=".gcode", prefix="slicer_gcode_")
    os.close(fd)

    printer_id = config.get('printerId', 'julia_200')
    quality_type = config.get('qualityType', 'normal')
    material_key = config.get('materialKey', 'fracktal_pla_175')
    layer_height = config.get('layerHeight')
    infill_percent = float(config.get('infillPercent', 20.0))
    support_enabled = bool(config.get('supportEnabled', False))
    speed_print = config.get('speedPrint')
    nozzle_size_mm = config.get('nozzleSizeMm')
    bed_temperature = config.get('bedTemperature')
    print_temperature = config.get('printTemperature')
    material_settings = config.get('materialSettings') or {}

    # Applies DFM's accepted auto-orient recommendation before slicing, so
    # the pricing-determining slice actually reflects the orientation DFM
    # scored as low-overhang — previously the part always sliced exactly
    # as uploaded regardless of what DFM recommended (2026-08-04). Rotates
    # the mesh itself rather than passing CuraEngine's mesh_rotation_matrix
    # CLI setting — see _rotate_stl()'s docstring for why that setting
    # turned out to be non-functional despite being the documented
    # mechanism. prepared_stl_path is cleaned up in the finally block below.
    rotation_x = float(config.get('rotationXDeg') or config.get('rotationX') or 0.0)
    rotation_y = float(config.get('rotationYDeg') or config.get('rotationY') or 0.0)
    rotation_z = float(config.get('rotationZDeg') or config.get('rotationZ') or 0.0)
    # Every mesh is grounded before slicing (issue #255), not only rotated
    # ones: _rotate_stl() grounds as part of rotating, _ground_stl() covers
    # the un-rotated case (and returns None -- slice the upload as-is --
    # when it already sits on the bed).
    if rotation_x or rotation_y or rotation_z:
        prepared_stl_path = _rotate_stl(stl_path, rotation_x, rotation_y, rotation_z, mesh=mesh)
    else:
        prepared_stl_path = _ground_stl(stl_path, mesh=mesh)
    effective_stl_path = prepared_stl_path or stl_path

    try:
        job_config = SlicerJobConfig(
            stl_path=effective_stl_path,
            gcode_path=gcode_path,
            printer_id=printer_id,
            material_key=material_key,
            quality_tier=quality_type,
            layer_height_mm=layer_height,
            nozzle_size_mm=nozzle_size_mm,
            infill_percent=infill_percent,
            support_enabled=support_enabled,
            speed_print=speed_print,
            bed_temperature=bed_temperature,
            print_temperature=print_temperature,
            material_overrides=material_settings,
        )

        generated = build_cura_command(job_config)
        logger.info(f"CURA COMMAND: {generated.command_line}")

        # No timeout previously -- a CuraEngine hang on a pathological
        # geometry (e.g. a degenerate mesh from STEP tessellation) blocked
        # this call forever. Since slicing runs synchronously in the
        # request path, that didn't just fail one request: it starved the
        # whole service, including /health, until the hosting platform's
        # own health check gave up and force-restarted the container --
        # a full outage for every other customer's request in flight
        # during that window. Found live 2026-08-19 (on the platform this
        # service ran on before moving to Cloud Run): slicer-service logs
        # showed a ~9-minute gap with zero log lines (not even /health)
        # immediately followed by a fresh "Started server process", while
        # the platform's own memory metrics stayed flat at ~71MB the whole
        # time (ruling out OOM) -- a hung subprocess, not a crash, explains
        # both the silence and the eventual forced restart.
        #
        # Dropped from 180s to 60s (FC-2 / issue #219,
        # docs/FDM-COSTING-RESEARCH.md §3.1/§3.3): the measured pathological
        # case is a non-watertight mesh stuck in CuraEngine's O(n^3)
        # contour-stitch phase (49.6-82.7s on a 43k-triangle dirty mesh in
        # the research corpus) -- 60s comfortably covers that and every
        # legitimate slice observed (median 1.5s, worst legitimate case
        # ~12s), while capping how long one pathological request can hold a
        # shared --concurrency=2 container hostage from a sibling
        # customer's unrelated request. geometry.py's check_slicing_feasibility()
        # pre-gate (called from main.py before this function is ever
        # reached) should catch most of these before they get here at all --
        # this timeout is the backstop for whatever the pre-gate's
        # threshold doesn't catch.
        timeout_s = slice_timeout_seconds(support_enabled)
        try:
            result = subprocess.run(
                generated.args,
                capture_output=True,
                text=True,
                timeout=timeout_s,
                # POSIX-only address-space cap on the CuraEngine child (see
                # _limit_child_memory's docstring) -- silently omitted on
                # Windows dev machines where the `resource` module doesn't
                # exist, since preexec_fn itself isn't supported there either.
                preexec_fn=_limit_child_memory if _HAS_RESOURCE_MODULE else None,
            )
        except subprocess.TimeoutExpired:
            if os.path.exists(gcode_path):
                os.remove(gcode_path)
            raise HTTPException(
                status_code=504,
                detail=f"CuraEngine did not finish within {timeout_s}s -- the model is likely too complex or the geometry has a "
                       f"problem (e.g. degenerate faces from format conversion). Command: {generated.command_line}"
            )

        if result.returncode != 0:
            if os.path.exists(gcode_path):
                os.remove(gcode_path)
            error_details = (result.stderr or result.stdout or f"Process exited with code {result.returncode}").strip()
            # Previously never logged server-side -- the only trace of a
            # real failure was uvicorn's bare "500 Internal Server Error"
            # access-log line; the actual cause only ever reached the
            # caller, buried in a very long HTTPException detail (CuraEngine's
            # own startup banner + full "-p" settings dump, since that's
            # whatever's in stdout/stderr when it exits). Found live
            # 2026-09-09 investigating a real production failure with
            # nothing to go on in Cloud Run logs. A negative returncode
            # (POSIX: killed by signal -N, e.g. -9 for SIGKILL) means
            # _limit_child_memory's RLIMIT_AS cap fired, not a genuine
            # CuraEngine error -- log it explicitly so that's diagnosable
            # from logs alone next time, without needing the caller to
            # paste back a 50KB error body.
            logger.error(
                f"CuraEngine exited with code {result.returncode}"
                f"{' (likely SIGKILL from the RLIMIT_AS memory cap)' if result.returncode < 0 else ''} "
                f"for command: {generated.command_line}\n--- stdout+stderr tail ---\n{error_details[-4000:]}"
            )
            raise HTTPException(
                status_code=500,
                detail=f"CuraEngine error: {error_details}\nCommand: {generated.command_line}"
            )

        return {
            "gcodePath": gcode_path,
            "logOutput": result.stdout,
            "command": generated.command_line,
        }
    finally:
        # Clean up rotated STL temp file
        if prepared_stl_path and os.path.exists(prepared_stl_path):
            try:
                os.remove(prepared_stl_path)
            except Exception:
                pass
        # Clean up flattened definition temp files
        if 'generated' in dir():
            for tmp in generated.temp_files:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
