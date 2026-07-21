FROM python:3.11-slim

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

RUN apt-get update && apt-get install -y ca-certificates && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy dependency files first for Docker layer caching
COPY pyproject.toml uv.lock ./

# Install dependencies (frozen = exact versions from uv.lock)
RUN uv sync --frozen

# Copy source code (build context = apps/dfm-v2, see railway.json rootDirectory)
COPY main.py models.py scoring.py ./
COPY checks/ ./checks/

# Railway provides the PORT env var dynamically
EXPOSE 8006

# Entrypoint — reads $PORT (Railway) with a fallback to 8006
CMD uv run uvicorn main:app --host 0.0.0.0 --port ${PORT:-8006}
