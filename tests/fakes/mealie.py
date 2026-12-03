"""In-memory fake of the Mealie REST API (recipes). Invented data."""

from datetime import UTC, datetime, timedelta
from typing import Any

import httpx

from findling.testing import FakeService, route

TOKEN = "mealie-test-token"
T0 = datetime(2026, 1, 5, 9, 0, tzinfo=UTC)


class FakeMealie(FakeService):
    base_url = "http://mealie.example:9925"

    def __init__(self, per_page: int = 2) -> None:
        super().__init__()
        self.per_page = per_page
        self.clock = T0
        self.recipes: dict[str, dict[str, Any]] = {}
        self.detail_requests = 0
        self.add(
            "Apfelkuchen",
            "Saftiger Rührkuchen.",
            ["250 g Mehl", "4 Äpfel"],
            ["Teig rühren", "45 Minuten backen"],
        )
        self.add(
            "Sourdough bread",
            "Crusty loaf.",
            ["500 g flour", "350 g water"],
            ["Mix", "Bake at 250 °C"],
        )
        self.add("Linsensuppe", "Mit Speck.", ["300 g Linsen"], ["Eine Stunde köcheln"])

    def add(self, name: str, description: str, ingredients: list[str], steps: list[str]) -> str:
        slug = name.lower().replace(" ", "-")
        self.clock += timedelta(minutes=1)
        self.recipes[slug] = {
            "id": f"0000-{len(self.recipes) + 1:04d}",
            "slug": slug,
            "name": name,
            "description": description,
            "recipeIngredient": [{"note": "", "display": i} for i in ingredients],
            "recipeInstructions": [{"title": "", "text": s} for s in steps],
            "tags": [{"name": "Backen"}] if "back" in " ".join(steps).lower() else [],
            "recipeCategory": [{"name": "Hauptgericht"}],
            "updatedAt": self.clock.isoformat(),
        }
        return slug

    def edit(self, slug: str, description: str) -> None:
        self.clock += timedelta(minutes=1)
        self.recipes[slug] |= {"description": description, "updatedAt": self.clock.isoformat()}

    def remove(self, slug: str) -> None:
        del self.recipes[slug]

    def _authorized(self, request: httpx.Request) -> bool:
        return bool(request.headers.get("Authorization") == f"Bearer {TOKEN}")

    @route("GET", r"/api/users/self")
    def me(self, request: httpx.Request) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        return httpx.Response(200, json={"username": "findling", "groupSlug": "home"})

    @route("GET", r"/api/app/about")
    def about(self, request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"production": True, "version": "v3.0.0"})

    @route("GET", r"/api/recipes")
    def list_recipes(self, request: httpx.Request) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        page = int(request.url.params.get("page", "1"))
        size = int(request.url.params.get("perPage", str(self.per_page)))
        rows = list(self.recipes.values())
        chunk = rows[(page - 1) * size : page * size]
        summary_keys = ("id", "slug", "name", "description", "tags", "recipeCategory", "updatedAt")
        items = [{k: r[k] for k in summary_keys} for r in chunk]
        more = page * size < len(rows)
        return httpx.Response(
            200,
            json={
                "page": page,
                "per_page": size,
                "total": len(rows),
                "items": items,
                "next": f"/recipes?page={page + 1}&perPage={size}" if more else None,
            },
        )

    @route("GET", r"/api/recipes/(?P<slug>[\w-]+)")
    def get_recipe(self, request: httpx.Request, slug: str) -> httpx.Response:
        if not self._authorized(request):
            return httpx.Response(401)
        self.detail_requests += 1
        recipe = self.recipes.get(slug)
        return httpx.Response(200, json=recipe) if recipe else httpx.Response(404)

    @route("GET", r"/g/home/r/(?P<slug>[\w-]+)")
    def recipe_page(self, request: httpx.Request, slug: str) -> httpx.Response:
        return (
            httpx.Response(200, html="<div id=app></div>")
            if slug in self.recipes
            else httpx.Response(404)
        )
