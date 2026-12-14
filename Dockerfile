FROM python:3.11-slim AS builder
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /usr/local/bin/uv
WORKDIR /app
ENV UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
COPY pyproject.toml uv.lock ./
RUN uv sync --locked --no-dev --no-install-project

FROM python:3.11-slim
RUN useradd --system --uid 10001 agent-user
WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=builder /app/.venv /app/.venv
COPY src ./src
COPY tests ./tests
COPY pyproject.toml ./
USER agent-user
EXPOSE 8000
CMD ["sh","-c","exec uvicorn src.main:app --host 0.0.0.0 --port ${PORT:-8000}"]
