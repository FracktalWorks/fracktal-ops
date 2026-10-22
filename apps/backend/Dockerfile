FROM python:3.11-slim

# Install uv
COPY --from=ghcr.io/astral-sh/uv:latest /uv /uvx /bin/

# Install libatomic1 for Prisma (Node.js engine dependency) + ca-certificates for SSL
RUN apt-get update && apt-get install -y libatomic1 ca-certificates && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy dependency files first for Docker layer caching
COPY pyproject.toml uv.lock ./

# Install dependencies (frozen = exact versions from uv.lock)
RUN uv sync --frozen

# Copy source code (build context = apps/backend, see railway.json rootDirectory)
COPY . .

# Generate Prisma Client
RUN uv run prisma generate

# Railway provides the PORT env var dynamically
EXPOSE 8001

# Entrypoint — reads $PORT (Railway) with a fallback to 8001
# --proxy-headers --forwarded-allow-ips='*': Cloud Run (and Render before it)
# terminates TLS at its own edge and forwards plain HTTP to this container --
# the container is not directly internet-reachable, only through that trusted
# proxy, so trusting its X-Forwarded-Proto/-For from any IP is the standard,
# safe pattern here. Without this, request.url.scheme (and therefore
# request.url_for(), used by upload.py to build the file-proxy URL stored in
# UploadedFile.fileUrl) always reads "http" regardless of the real public
# scheme -- every file uploaded since the Cloud Run cutover (2026-09-02) was
# silently stored with an http:// URL, which browsers then block as mixed
# content on the https:// frontend. Found live the same day via a real
# customer checkout console error.
#
# Trusted range is Cloud Run's proxy (169.254.0.0/16), NOT '*' (2026-10-22):
# with '*' uvicorn takes the LEFTMOST X-Forwarded-For entry, which the caller
# sets -- a request sending "X-Forwarded-For: 203.0.113.77" was logged and
# rate-limited as 203.0.113.77, so the login, compute and resume-link limits
# could be bypassed with one header. With only the proxy trusted, uvicorn
# takes the last non-proxy entry: the real client, appended by Google's front
# end. X-Forwarded-Proto (https) still comes from that trusted proxy.
CMD uv run uvicorn main:app --host 0.0.0.0 --port ${PORT:-8001} --proxy-headers --forwarded-allow-ips=169.254.0.0/16
