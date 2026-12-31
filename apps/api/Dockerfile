# Build context: the repository root (the API depends on the local `ml` package).
#   docker build -f apps/api/Dockerfile .                                  # API (no torch)
#   docker build -f apps/api/Dockerfile --build-arg UV_EXTRAS="--extra inference" .  # worker
FROM python:3.12-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.14 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
ARG UV_EXTRAS=""
WORKDIR /app
COPY ml/pyproject.toml ml/README.md ./ml/
COPY ml/src ./ml/src
COPY apps/api/pyproject.toml apps/api/uv.lock apps/api/README.md ./apps/api/
WORKDIR /app/apps/api
RUN \
    uv sync --frozen --no-dev --no-install-project ${UV_EXTRAS}
COPY apps/api/src ./src
RUN \
    uv sync --frozen --no-dev --no-editable ${UV_EXTRAS}

FROM python:3.12-slim AS runtime
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PATH="/app/apps/api/.venv/bin:$PATH"
RUN groupadd --system --gid 10001 app && useradd --system --uid 10001 --gid app --no-create-home app
# Same path as in the builder: console-script shebangs point at this venv.
WORKDIR /app/apps/api
COPY --from=builder --chown=app:app /app/apps/api/.venv /app/apps/api/.venv
COPY --chown=app:app apps/api/alembic.ini ./
COPY --chown=app:app apps/api/migrations ./migrations
USER app
EXPOSE 8000
CMD ["uvicorn", "devasya_api.main:app", "--host", "0.0.0.0", "--port", "8000"]
