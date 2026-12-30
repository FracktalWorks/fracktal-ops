# ── Stage 1: extract just the CuraEngine binary + its real dependencies ─────
# docs/FDM-COSTING-RESEARCH.md §3.3 (`ldd` on the patched binary): CuraEngine
# needs exactly four bundled shared objects from the ~1.3GB AppImage —
# libArcus.so, libpolyclipping.so.22, libssl.so.3, libcrypto.so.3 (9.4MB
# total) — plus system libgomp/libstdc++, which the final stage already gets
# from apt/the base image. Everything else in the AppImage (Qt6, PyQt6,
# Python 3.10, Charon, the whole desktop GUI) is dead weight in a headless
# CLI-only image. This stage downloads/extracts/patches in a throwaway
# layer so none of that 1.3GB ever reaches the final image — only
# /out/bin/CuraEngine and /out/libs/<the 4 libs> get copied out of it below.
FROM --platform=linux/amd64 ubuntu:24.04 AS cura-extractor

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    ca-certificates \
    patchelf \
    wget \
    && rm -rf /var/lib/apt/lists/*

# The exact 4 libraries CuraEngine's ELF needs, per the `ldd` measurement
# above — kept as one list so the "copy" and "verify" steps below can't
# silently drift apart from each other.
ENV CURA_ENGINE_REQUIRED_LIBS="libArcus.so libpolyclipping.so.22 libssl.so.3 libcrypto.so.3"

# Copy each lib from the AppImage ROOT, next to CuraEngine -- never "first
# match anywhere". The AppImage ships two libcrypto.so.3: the root one
# (OpenSSL 3.2.0, the build CuraEngine and libssl.so.3 were linked against)
# and usr/lib/x86_64-linux-gnu/libcrypto.so.3 (3.0.3, for the GUI's Python).
# `find | head -n1` returned whichever the filesystem listed first: a local
# Docker build happened to get 3.2.0, Cloud Build got 3.0.3 and the image
# failed `version OPENSSL_3.2.0 not found` (2026-10-05). Verified layout of
# Cura 5.9.0: all four libs sit at the root.
RUN mkdir -p /out/bin /out/libs && \
    wget -q -O /tmp/UltiMaker-Cura.AppImage https://github.com/Ultimaker/Cura/releases/download/5.9.0/UltiMaker-Cura-5.9.0-linux-X64.AppImage && \
    chmod +x /tmp/UltiMaker-Cura.AppImage && \
    cd /tmp && \
    /tmp/UltiMaker-Cura.AppImage --appimage-extract >/dev/null 2>&1 && \
    cp /tmp/squashfs-root/CuraEngine /out/bin/CuraEngine && \
    patchelf --set-interpreter /lib64/ld-linux-x86-64.so.2 /out/bin/CuraEngine && \
    for lib in $CURA_ENGINE_REQUIRED_LIBS; do \
        found="/tmp/squashfs-root/$lib"; \
        if [ ! -e "$found" ]; then \
            echo "ERROR: required lib $lib not found at the AppImage root (next to CuraEngine); copies elsewhere:" >&2; \
            find /tmp/squashfs-root -name "$lib" >&2; \
            exit 1; \
        fi; \
        cp -L "$found" "/out/libs/$lib"; \
    done && \
    rm -rf /tmp/UltiMaker-Cura.AppImage /tmp/squashfs-root

# Build-time verification, not just a hope: fail the image build (loudly,
# with the full ldd output) if the slimmed-down lib set leaves any symbol
# unresolved — e.g. a future Cura release adding a 5th dependency — instead
# of shipping a CuraEngine that only fails at request time in production.
RUN LD_LIBRARY_PATH=/out/libs ldd /out/bin/CuraEngine; \
    if LD_LIBRARY_PATH=/out/libs ldd /out/bin/CuraEngine | grep -qi "not found"; then \
        echo "ERROR: CuraEngine has an unresolved shared library dependency against the slimmed lib set:" >&2; \
        LD_LIBRARY_PATH=/out/libs ldd /out/bin/CuraEngine >&2; \
        exit 1; \
    fi

# ── Stage 2: the actual service image ───────────────────────────────────────
FROM --platform=linux/amd64 ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

# Install uv directly from official image (matches apps/backend/Dockerfile pattern)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# System packages required for CuraEngine runtime only — patchelf/wget were
# build-time-only tools (cura-extractor stage above) and never belonged in
# the runtime image to begin with.
RUN apt-get update && apt-get install -y \
    ca-certificates \
    libgomp1 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# ── CuraEngine binary + minimal libs (from cura-extractor stage) ───────────
COPY --from=cura-extractor /out/bin/CuraEngine /app/bin/CuraEngine
COPY --from=cura-extractor /out/libs/ /app/bin/libs/

ENV LD_LIBRARY_PATH="/app/bin/libs"

# ── Python dependencies ──────────────────────────────────────────────────────
# .python-version pins the interpreter uv installs. Without it uv picks the
# newest Python that satisfies requires-python (>=3.11); when 3.15.0 shipped
# that had no numpy wheel, uv tried to compile numpy from source, and this
# image has no C compiler, so every slicer deploy failed (2026-10-12).
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --frozen

# ── Fracktal resources ───────────────────────────────────────────────────────
# resources/ contains:
#   profiles/          → per-family printer .def.json + extruder .def.json + nozzle variants
#   quality/           → base_fracktal_printer global + per-material/per-nozzle quality .inst.cfg
#   process/FDM/       → fdmextruder.def.json AND fdmprinter.def.json base process definitions
#   base-configs/      → base_fracktal_printer.def.json and variants
#   bundled_packages/  → Cura bundled material XMLs
COPY resources/ /app/resources/

# Legacy /app/profiles path: extruders.py & profiles.py fall back to this path
# when running inside the container (get_base_resources_dir → /app/resources).
# For backwards-compatibility with any existing callers that still pass paths
# under /app/profiles, create a symlink.
RUN ln -sf /app/resources/profiles /app/profiles

# ── Application source ───────────────────────────────────────────────────────
# Core service modules
COPY main.py models.py geometry.py materials.py transforms.py ./

# Task 1: Printer whitelist validation & .def.json / .inst.cfg path resolution
COPY profiles.py ./

# Task 4 (Part 1): FDM nozzle selection physics engine & profile guards
COPY nozzle_selector.py ./

# Task 2: Extruder definition mapping & architecture classification (Base/IDEX/Dual)
COPY extruders.py ./

# Task 3: Fracktal material engine & CuraEngine CLI command generation
COPY material_quality.py cura_command.py slicer.py ./

# Inheritance resolver: flattens .def.json chains for headless CuraEngine
COPY def_json_resolver.py ./

# FC-1: machine-class settings record loader (imported by cura_command.py).
# Was missing from this COPY list on main after PR #228 -- the image built
# fine but every /analyze died with ModuleNotFoundError at import time.
# test_dockerfile_modules.py guards against this drifting again.
COPY machine_classes.py ./
# Reads a model from the uploads bucket by its storage key (storageKey on /analyze).
COPY storage_source.py ./

# ── Runtime configuration ────────────────────────────────────────────────────
# Tell cura_command.py where the CuraEngine binary lives
ENV CURA_ENGINE_BIN="/app/bin/CuraEngine"

# CuraEngine search paths for printer definitions, extruder definitions, and base configs
ENV CURA_ENGINE_SEARCH_PATH="/app/resources/profiles/Extruders:/app/resources/process/FDM:/app/resources/base-configs/Definitions:/app/resources/profiles/Julia/Definition:/app/resources/profiles/Dragon/Definition:/app/resources/profiles/Twin-Dragon/Definition:/app/resources/profiles/Snowflake/Definition:/app/resources/profiles/Volterra/Definition"

EXPOSE 8002

# Entrypoint — reads $PORT (Railway) with fallback to 8002
CMD uv run uvicorn main:app --host 0.0.0.0 --port ${PORT:-8002}
