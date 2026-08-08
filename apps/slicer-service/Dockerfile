FROM --platform=linux/amd64 ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

# Install uv directly from official image (matches apps/backend/Dockerfile pattern)
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# System packages required for CuraEngine runtime & patch operations
RUN apt-get update && apt-get install -y \
    ca-certificates \
    libgomp1 \
    patchelf \
    wget \
    && rm -rf /var/lib/apt/lists/*



WORKDIR /app

# ── CuraEngine binary ────────────────────────────────────────────────────────
# Download Ultimaker Cura 5.9 AppImage and extract the native CuraEngine binary + bundled libs
RUN mkdir -p /app/bin/usr /app/bin/lib && \
    wget -q -O /tmp/UltiMaker-Cura.AppImage https://github.com/Ultimaker/Cura/releases/download/5.9.0/UltiMaker-Cura-5.9.0-linux-X64.AppImage && \
    chmod +x /tmp/UltiMaker-Cura.AppImage && \
    cd /tmp && \
    /tmp/UltiMaker-Cura.AppImage --appimage-extract >/dev/null 2>&1 && \
    cp /tmp/squashfs-root/CuraEngine /app/bin/CuraEngine && \
    (cp -a /tmp/squashfs-root/usr/lib* /app/bin/usr/ 2>/dev/null || true) && \
    (cp -a /tmp/squashfs-root/lib* /app/bin/lib/ 2>/dev/null || true) && \
    (cp -a /tmp/squashfs-root/*.so* /app/bin/ 2>/dev/null || true) && \
    patchelf --set-interpreter /lib64/ld-linux-x86-64.so.2 /app/bin/CuraEngine && \
    rm -rf /tmp/UltiMaker-Cura.AppImage /tmp/squashfs-root

ENV LD_LIBRARY_PATH="/app/bin:/app/bin/usr/lib:/app/bin/usr/lib/x86_64-linux-gnu:/app/bin/lib:/app/bin/lib/x86_64-linux-gnu"
# ── Python dependencies ──────────────────────────────────────────────────────
COPY pyproject.toml uv.lock ./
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
COPY main.py models.py geometry.py materials.py ./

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

# ── Runtime configuration ────────────────────────────────────────────────────
# Tell cura_command.py where the CuraEngine binary lives
ENV CURA_ENGINE_BIN="/app/bin/CuraEngine"

# CuraEngine search paths for printer definitions, extruder definitions, and base configs
ENV CURA_ENGINE_SEARCH_PATH="/app/resources/profiles/Extruders:/app/resources/process/FDM:/app/resources/base-configs/Definitions:/app/resources/profiles/Julia/Definition:/app/resources/profiles/Dragon/Definition:/app/resources/profiles/Twin-Dragon/Definition:/app/resources/profiles/Snowflake/Definition:/app/resources/profiles/Volterra/Definition"

EXPOSE 8002

# Entrypoint — reads $PORT (Railway) with fallback to 8002
CMD uv run uvicorn main:app --host 0.0.0.0 --port ${PORT:-8002}