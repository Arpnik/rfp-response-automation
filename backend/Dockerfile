# Built with the repo root as context so the image includes models/ and ai_workflows/ (design §4.1).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
# Dependencies install from prebuilt wheels only (--no-build); our workspace packages are imported
# from /app, so `uv run` must not re-sync and build them.
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_NO_SYNC=1 PYTHONPATH=/app

# 1. Dependencies first, from the lock and the pyproject files only. This layer is reused until a
#    dependency changes, so editing source code no longer reinstalls every package. The uv cache mount
#    keeps downloaded wheels between builds, so even a dependency change only fetches what is new.
COPY pyproject.toml uv.lock .python-version ./
COPY models/pyproject.toml ./models/
COPY ai_workflows/pyproject.toml ./ai_workflows/
COPY backend/pyproject.toml ./backend/
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-build --no-install-workspace

# 2. Then the source, which changes often and is cheap to copy.
COPY models ./models
COPY ai_workflows ./ai_workflows
COPY backend ./backend
EXPOSE 8000
CMD ["uv", "run", "--no-dev", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
