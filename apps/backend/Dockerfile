FROM python:3.11-slim

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Install libatomic1 for Prisma (Node.js engine dependency) + ca-certificates for SSL
RUN apt-get update && apt-get install -y libatomic1 ca-certificates && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy dependency files first for Docker layer caching
COPY apps/backend/pyproject.toml apps/backend/uv.lock ./

# Install dependencies (frozen = exact versions from uv.lock)
RUN uv sync --frozen

# Copy source code (build context = repo root, so paths are prefixed)
COPY apps/backend/ .

# Generate Prisma Client
RUN uv run prisma generate

# Railway provides the PORT env var dynamically
EXPOSE 8001

# Entrypoint — reads $PORT (Railway) with a fallback to 8001
CMD uv run uvicorn main:app --host 0.0.0.0 --port ${PORT:-8001}
