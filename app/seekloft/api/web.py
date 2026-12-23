"""Serves the built web app: long caching for hashed build output, gzip for text.

Files under ``/_app/immutable/`` carry a content hash in their name, so browsers may
keep them for a year without asking again. Everything else (pages, the service
worker, the manifest, icons) is revalidated on every load, so an update shows at once.
"""

from pathlib import Path

from starlette.middleware.gzip import GZipMiddleware
from starlette.responses import Response
from starlette.staticfiles import StaticFiles
from starlette.types import ASGIApp, Scope

IMMUTABLE = "public, max-age=31536000, immutable"
REVALIDATE = "no-cache"


class _WebFiles(StaticFiles):
    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        if response.status_code in (200, 304):
            immutable = path.replace("\\", "/").startswith("_app/immutable/")
            response.headers["Cache-Control"] = IMMUTABLE if immutable else REVALIDATE
        return response


def web_files(directory: Path) -> ASGIApp:
    """The web app as an ASGI app, to mount at ``/``. Holds no private data, so
    compressing it is safe (unlike API answers that echo input next to secrets)."""
    return GZipMiddleware(_WebFiles(directory=directory, html=True), minimum_size=1024)
