# syntax=docker/dockerfile:1
# Findling: API, web app, connectors and the built-in embedder in one image.

# Base images pinned by digest; Dependabot proposes updates (.github/dependabot.yml).
FROM node:26-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY README.md LICENSE ./
COPY app ./app
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable --reinstall-package findling

FROM python:3.15-slim@sha256:08a4c22c92b79ec821a7ad49768480039ee5b7accac3955228e75366e30abc8e
# Set by the release workflow from pyproject.toml (docs/RELEASING.md); "dev" for local builds.
ARG VERSION=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="Findling" \
      org.opencontainers.image.description="Local search across your self-hosted services" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/aortmannm/findling" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"
RUN useradd --system --uid 10001 --home-dir /data findling \
    && mkdir -p /data /config /connectors && chown findling /data
COPY --from=build /app/.venv /app/.venv
COPY --from=web /web/build /app/web
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    HF_HUB_DISABLE_PROGRESS_BARS=1 \
    FINDLING_DATA_DIR=/data \
    FINDLING_WEB_DIR=/app/web \
    FINDLING_CONNECTORS_DIR=/connectors \
    FINDLING_HOST=0.0.0.0
# findling.toml is read from the working directory if it exists (mount ./config here).
WORKDIR /config
USER findling
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/v1/health', timeout=4)"]
ENTRYPOINT ["findling"]
CMD ["serve"]
