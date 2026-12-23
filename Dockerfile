# syntax=docker/dockerfile:1
# Seekloft: API, web app, connectors and the built-in embedder in one image.

# Base images pinned by digest; Dependabot proposes updates (.github/dependabot.yml).
# The web build is static files, the same for every platform: build it natively
# (Node under QEMU arm64 emulation dies with SIGILL).
FROM --platform=$BUILDPLATFORM node:26-slim@sha256:d1bc497dd8ceb2b022365a924f667bca16d1cfe64079911ede70f426a8346818 AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7 AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.10@sha256:a3ea1357342c1a4bf9a0c53a3deb1b55379aefa037338d8113d5771efa01774f /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY README.md LICENSE ./
COPY app ./app
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-editable --reinstall-package seekloft

FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7
# Set by the release workflow from pyproject.toml (docs/RELEASING.md); "dev" for local builds.
ARG VERSION=dev
ARG REVISION=unknown
LABEL org.opencontainers.image.title="Seekloft" \
      org.opencontainers.image.description="Local search across your self-hosted services" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.source="https://github.com/aortmannm/seekloft" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}"
RUN useradd --system --uid 10001 --home-dir /data seekloft \
    && mkdir -p /data /config /connectors && chown seekloft /data
COPY --from=build /app/.venv /app/.venv
COPY --from=web /web/build /app/web
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    HF_HUB_DISABLE_PROGRESS_BARS=1 \
    SEEKLOFT_DATA_DIR=/data \
    SEEKLOFT_WEB_DIR=/app/web \
    SEEKLOFT_CONNECTORS_DIR=/connectors \
    SEEKLOFT_HOST=0.0.0.0
# seekloft.toml is read from the working directory if it exists (mount ./config here).
WORKDIR /config
USER seekloft
VOLUME /data
EXPOSE 8080
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8080/api/v1/health', timeout=4)"]
ENTRYPOINT ["seekloft"]
CMD ["serve"]
