import pytest

from findling import plugins
from findling.errors import ConfigError


@pytest.mark.parametrize(
    ("group", "names"),
    [
        ("findling.embedders", {"builtin", "ollama", "openai"}),
        ("findling.index", {"meilisearch"}),
        ("findling.extractors", {"text", "pdf", "docx", "tika"}),
    ],
)
def test_built_in_plugins_are_registered_as_entry_points(
    group: plugins.Group, names: set[str]
) -> None:
    assert names <= set(plugins.available(group))


def test_unknown_plugin_names_the_installed_ones() -> None:
    with pytest.raises(ConfigError, match=r"Unknown embedders plugin 'nope'\. Installed: builtin"):
        plugins.load("findling.embedders", "nope")


def test_plugin_options_are_validated_with_the_setting_path() -> None:
    cls = plugins.load("findling.index", "meilisearch")
    with pytest.raises(ConfigError, match=r"index\.timeout: Input should be a valid number"):
        plugins.instantiate(cls, {"timeout": "soon"}, section="index")
