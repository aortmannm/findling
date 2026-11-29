# syntax=docker/dockerfile:1
# Recallo: API, web app, connectors and the built-in embedder in one image.

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

FROM python:3.12-slim AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY README.md LICENSE ./
COPY app ./app
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable --reinstall-package recallo

FROM python:3.12-slim
RUN useradd --system --uid 10001 --home-dir /data recallo \
    && mkdir -p /data /config /connectors && chown recallo /data
COPY --from=build /app/.venv /app/.venv
COPY --from=web /web/build /app/web
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    HF_HUB_DISABLE_PROGRESS_BARS=1 \
    RECALLO_DATA_DIR=/data \
    RECALLO_WEB_DIR=/app/web \
    RECALLO_CONNECTORS_DIR=/connectors \
    RECALLO_HOST=0.0.0.0
# recallo.toml is read from the working directory if it exists (mount ./config here).
WORKDIR /config
USER recallo
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/v1/health', timeout=4)"]
ENTRYPOINT ["recallo"]
CMD ["serve"]
