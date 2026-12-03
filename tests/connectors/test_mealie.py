"""Mealie connector: conformance plus recipe mapping."""

from findling.connectors.mealie import MealieConfig, MealieConnector
from findling.sdk import Checkpoint, Item
from findling.testing import ConnectorConformance
from tests.fakes.mealie import TOKEN, FakeMealie


def make(fake: FakeMealie) -> MealieConnector:
    config = MealieConfig.model_validate({"url": fake.base_url, "token": TOKEN})
    return MealieConnector(config, transport=fake.transport)


class TestMealieConformance(ConnectorConformance):
    def make_fake(self) -> FakeMealie:
        return FakeMealie()

    def make_connector(self, fake: FakeMealie) -> MealieConnector:
        return make(fake)

    def add_item(self, fake: FakeMealie) -> str:
        return str(fake.recipes[fake.add("Pfannkuchen", "Dünn.", ["3 Eier"], ["Braten"])]["id"])

    def change_item(self, fake: FakeMealie, item_id: str) -> None:
        slug = next(s for s, r in fake.recipes.items() if r["id"] == item_id)
        fake.edit(slug, "Mit Zimt und Zucker.")

    def delete_item(self, fake: FakeMealie, item_id: str) -> None:
        fake.remove(next(s for s, r in fake.recipes.items() if r["id"] == item_id))


def test_recipe_text_has_ingredients_and_steps() -> None:
    items = [e for e in make(FakeMealie()).full_sync() if isinstance(e, Item)]
    cake = next(i for i in items if i.title == "Apfelkuchen")
    assert "4 Äpfel" in cake.text
    assert "45 Minuten backen" in cake.text
    assert cake.tags == ["Backen"]
    assert cake.url == "http://mealie.example:9925/g/home/r/apfelkuchen"


def test_unchanged_recipes_are_not_fetched_again() -> None:
    fake = FakeMealie()
    connector = make(fake)
    *_, checkpoint = connector.full_sync()
    assert isinstance(checkpoint, Checkpoint)
    fake.detail_requests = 0
    fake.edit("linsensuppe", "Ohne Speck.")
    changes = [c for c in connector.changes(checkpoint.cursor) if not isinstance(c, Checkpoint)]
    assert [c.title for c in changes if isinstance(c, Item)] == ["Linsensuppe"]
    assert fake.detail_requests == 1
