"""Mealie: recipes with their ingredients, steps, tags and categories.

Mealie's recipe list carries an update timestamp, so each sync reads the list
and fetches only recipes that changed since this process last saw them. Use an
API token of a dedicated user (Mealie → Profile → API Tokens).
"""

from collections.abc import Iterator
from datetime import UTC, datetime
from functools import cached_property
from typing import Any

import httpx
from pydantic import Field

from findling.health import Health
from findling.sdk import HttpClient, HttpConnectorConfig, Item, SnapshotConnector


class MealieConfig(HttpConnectorConfig):
    group_slug: str | None = Field(
        None, description="Group in recipe links (/g/<group>/r/<recipe>); default: the user's."
    )


class MealieConnector(SnapshotConnector[MealieConfig]):
    name = "mealie"
    Config = MealieConfig
    default_ports = (9925, 9000)

    @classmethod
    def detect(cls, http: HttpClient) -> bool:
        about = http.get_json("/api/app/about")
        return isinstance(about, dict) and "version" in about and "production" in about

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self._details: dict[str, tuple[str, dict[str, Any]]] = {}  # slug -> (updated, recipe)

    def snapshot(self) -> Iterator[Item]:
        for summary in self._summaries():
            slug, updated = summary["slug"], _updated(summary)
            cached = self._details.get(slug)
            if cached is None or cached[0] != updated:
                cached = (updated, self.http.get_json(f"/api/recipes/{slug}"))
                self._details[slug] = cached
            yield self._item(cached[1], updated)

    def health(self) -> Health:
        try:
            self.http.get_json("/api/users/self")
        except httpx.HTTPStatusError as exc:
            return Health.failing(f"Mealie answered {exc.response.status_code}; check the token.")
        except httpx.HTTPError as exc:
            return Health.failing(f"Mealie at {self.config.url} is not reachable: {exc}")
        return Health.healthy()

    @cached_property
    def _group(self) -> str:
        if self.config.group_slug:
            return self.config.group_slug
        return str(self.http.get_json("/api/users/self").get("groupSlug") or "home")

    def _summaries(self) -> Iterator[dict[str, Any]]:
        page = 1
        while True:
            body = self.http.get_json("/api/recipes", params={"page": page, "perPage": 100})
            yield from body["items"]
            if not body.get("next"):
                return
            page += 1

    def _item(self, recipe: dict[str, Any], updated: str) -> Item:
        ingredients = [
            i.get("display") or i.get("note") or i.get("originalText") or ""
            for i in recipe.get("recipeIngredient") or []
        ]
        steps = [s.get("text") or "" for s in recipe.get("recipeInstructions") or []]
        notes = [
            f"{n.get('title', '')} {n.get('text', '')}".strip() for n in recipe.get("notes") or []
        ]
        text = "\n\n".join(
            part
            for part in (
                recipe.get("description") or "",
                "\n".join(filter(None, ingredients)),
                "\n".join(filter(None, steps)),
                "\n".join(filter(None, notes)),
            )
            if part
        )
        return Item(
            id=str(recipe["id"]),
            kind="recipe",
            title=recipe.get("name") or recipe["slug"],
            text=text,
            url=f"{self.config.url}/g/{self._group}/r/{recipe['slug']}",
            updated=datetime.fromisoformat(updated).astimezone(UTC) if updated else _EPOCH,
            tags=[t["name"] for t in recipe.get("tags") or []],
            extra={"category": ", ".join(c["name"] for c in recipe.get("recipeCategory") or [])},
        )


_EPOCH = datetime(1970, 1, 1, tzinfo=UTC)


def _updated(summary: dict[str, Any]) -> str:
    value = summary.get("updatedAt") or summary.get("updateAt") or summary.get("dateUpdated")
    return str(value or "")
