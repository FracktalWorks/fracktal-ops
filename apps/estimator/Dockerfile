# apps/estimator — Tier 1 geometry estimator.
#
# BUILD CONTEXT IS THE REPO ROOT (it must reach apps/slicer-service/resources):
#   docker build -f apps/estimator/Dockerfile -t estimator .
#
# The whole point of this service, per ESTIMATION-ENGINE.md §6, is that it
# has NO vendored slicer: "confined to the Tier 2 container so the estimator
# image stays small and the rest of the stack builds without it". There is no
# AppImage, no CuraEngine, no Qt — just Python, numpy/scipy, trimesh and
# shapely. That is also why FDM-COSTING-RESEARCH.md §3.2 sizes this at
# 1 vCPU / 512 MiB where the slicer needs 2 vCPU / 4 GiB.

FROM --platform=linux/amd64 python:3.11-slim-bookworm

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy

# `trimesh` and `shapely` ship manylinux wheels, so no build toolchain is
# needed; `libgomp1` is what numpy/scipy's threaded kernels link against.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libgomp1 \
    && rm -rf /var/lib/apt/lists/*

COPY --from=ghcr.io/astral-sh/uv:0.5.11 /uv /usr/local/bin/uv

WORKDIR /app

# Dependencies first so a source-only change does not re-resolve them.
COPY apps/estimator/pyproject.toml apps/estimator/uv.lock* ./
RUN uv sync --frozen --no-dev --no-install-project 2>/dev/null \
    || uv sync --no-dev --no-install-project

COPY apps/estimator/*.py ./

# The machine-class seeds and material library live in apps/slicer-service
# (FC-1 put them there so the slicer works with no DB) and are COPIED into this
# image from the same checkout, so they are by construction the SAME revision
# the slicer-service image built from that commit carries. Tier 2 (E11) needs
# them: tier2_settings.py resolves the material key and verifies the slicer's
# settings (contract §5) against these exact files; without them every Tier 2
# call is refused as unverifiable. GET /estimator/profiles reads them too.
COPY apps/slicer-service/resources /app/resources
ENV ESTIMATOR_RESOURCES_DIR=/app/resources

ENV PATH="/app/.venv/bin:$PATH" \
    PORT=8003

EXPOSE 8003

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD python -c "import urllib.request,os; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\",8003)}/health').read()" || exit 1

# Single worker: every request is CPU-bound geometry, so concurrency belongs
# to the platform (Cloud Run's --concurrency) rather than to in-process
# workers competing for the same core.
CMD ["sh", "-c", "uvicorn main:app --host 0.0.0.0 --port ${PORT:-8003} --workers 1"]
