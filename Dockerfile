# Mock platform API image. The notebook/client runs on the host, not in this image.
FROM python:3.13-slim

COPY --from=ghcr.io/astral-sh/uv:0.11 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    PYTHONUNBUFFERED=1 \
    PATH="/app/.venv/bin:$PATH"

WORKDIR /app

# Dependencies first, so this layer is cached until pyproject.toml / uv.lock change.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev --no-group client --no-install-project

COPY api ./api

# Run as an unprivileged user; /app/data holds the SQLite file (mounted as a volume).
RUN useradd --system --uid 10001 --no-create-home app \
    && mkdir -p /app/data && chown app /app/data
USER app

ENV DATABASE_URL=sqlite:////app/data/platform.db
EXPOSE 8000

HEALTHCHECK --interval=10s --timeout=3s --start-period=5s --retries=3 \
    CMD ["python", "-c", "import urllib.request as u; u.urlopen('http://127.0.0.1:8000/health', timeout=2)"]

CMD ["uvicorn", "api.mock_platform.main:app_factory", "--factory", "--host", "0.0.0.0", "--port", "8000"]
