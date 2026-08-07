FROM --platform=linux/amd64 ubuntu:24.04

ENV DEBIAN_FRONTEND=noninteractive

RUN apt-get update && apt-get install -y \
    curl \
    ca-certificates \
    libgomp1 \
    patchelf \
    && rm -rf /var/lib/apt/lists/*

RUN curl -LsSf https://astral.sh/uv/install.sh | sh
ENV PATH="/root/.local/bin:$PATH"

WORKDIR /app

# Unpack CuraEngine + bundled libs from cura-env tarball
# This places the executable at /app/bin/CuraEngine
ADD bin/cura-env.tar.gz /app/bin/

COPY bin/squashfs-root/*.so* /app/bin

RUN patchelf --set-interpreter /lib64/ld-linux-x86-64.so.2 /app/bin/CuraEngine

# Point the dynamic linker at all locations where .so files were extracted
ENV LD_LIBRARY_PATH="/app/bin:/app/bin/usr/lib:/app/bin/usr/lib/x86_64-linux-gnu:/app/bin/lib:/app/bin/lib/x86_64-linux-gnu"

# Set the search paths for Fracktal configurations
ENV CURA_ENGINE_SEARCH_PATH="/app/profiles/definitions:/app/profiles/extruders"

COPY profiles/ /app/profiles/

# Additive: the new quality/nozzle-resolution modules + their resources data
# (PR #97, 2026-08-06) — copied into the image so they can actually be
# tested against a real deployed-shape container. Nothing below reads
# these yet: main.py/slicer.py are unchanged, and CURA_ENGINE_SEARCH_PATH
# above still points only at the live /app/profiles tree. Do not remove
# `COPY profiles/ /app/profiles/` above or repoint CURA_ENGINE_SEARCH_PATH
# until main.py is actually wired to the new modules for real — see
# docs/TEAM-TASKS.md's Reeban section for why that wiring is still
# blocked (profiles.py's resolve_printer_profile() currently only
# resolves one hardcoded default definition per printer *family*, not
# per real Machine/variant — wiring it in today would silently collapse
# distinct, differently-priced machines like Julia Basic vs. Julia
# Extended to the same default).
COPY resources/ /app/resources/

COPY pyproject.toml uv.lock ./
RUN uv sync --frozen

COPY main.py models.py slicer.py geometry.py materials.py ./
COPY profiles.py nozzle_selector.py extruders.py material_quality.py cura_command.py ./

EXPOSE 8002

# Entrypoint — reads $PORT (Railway) with a fallback to 8002
CMD uv run uvicorn main:app --host 0.0.0.0 --port ${PORT:-8002}