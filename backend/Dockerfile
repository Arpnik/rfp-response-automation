# Built with the repo root as context so the image includes models/ and ai_workflows/ (design §4.1).
FROM python:3.12-slim
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
# Dependencies install from prebuilt wheels only (--no-build); our workspace packages are imported
# from /app, so `uv run` must not re-sync and build them.
ENV UV_LINK_MODE=copy UV_COMPILE_BYTECODE=1 UV_NO_SYNC=1 PYTHONPATH=/app
COPY pyproject.toml uv.lock .python-version ./
COPY models ./models
COPY ai_workflows ./ai_workflows
COPY backend ./backend
RUN uv sync --frozen --no-dev --no-build --no-install-workspace
EXPOSE 8000
CMD ["uv", "run", "--no-dev", "uvicorn", "backend.app.main:app", "--host", "0.0.0.0", "--port", "8000"]
