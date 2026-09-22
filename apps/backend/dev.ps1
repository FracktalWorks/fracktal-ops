$env:UV_NO_SYNC = "1"
uv run uvicorn main:app --reload --reload-dir app --port 8001
