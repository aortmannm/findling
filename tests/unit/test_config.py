from pathlib import Path

import pytest

from findling.config import load_settings
from findling.errors import ConfigError
from findling.runtime import build_runtime


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "findling.toml"
    monkeypatch.setenv("FINDLING_CONFIG", str(path))
    for name in ("FINDLING_PORT", "FINDLING_INDEX__URL", "NOTES_TOKEN"):
        monkeypatch.delenv(name, raising=False)
    return path


def test_defaults_without_a_file(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("FINDLING_CONFIG", raising=False)
    settings = load_settings()
    assert settings.index.backend == "meilisearch"
    assert settings.embedder.backend == "builtin"
    assert settings.connectors == {}


def test_file_values_and_plugin_options(config_file: Path) -> None:
    config_file.write_text(
        'port = 9000\n[index]\nurl = "http://192.0.2.5:7700"\n'
        '[connectors.notes]\nurl = "http://192.0.2.6"\n'
    )
    settings = load_settings()
    assert settings.port == 9000
    assert settings.index.options == {"url": "http://192.0.2.5:7700"}
    assert settings.connectors["notes"].options == {"url": "http://192.0.2.6"}


def test_environment_overrides_the_file(config_file: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    config_file.write_text('port = 9000\n[index]\nurl = "http://192.0.2.5:7700"\n')
    monkeypatch.setenv("FINDLING_PORT", "9100")
    monkeypatch.setenv("FINDLING_INDEX__URL", "http://192.0.2.9:7700")
    settings = load_settings()
    assert settings.port == 9100
    assert settings.index.options["url"] == "http://192.0.2.9:7700"


def test_secrets_can_come_from_the_environment(
    config_file: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    config_file.write_text('[connectors.notes]\ntoken = "${NOTES_TOKEN}"\n')
    monkeypatch.setenv("NOTES_TOKEN", "s3cret")
    assert load_settings().connectors["notes"].options["token"] == "s3cret"


def test_a_missing_variable_is_named(config_file: Path) -> None:
    config_file.write_text('[connectors.notes]\ntoken = "${NOTES_TOKEN}"\n')
    with pytest.raises(ConfigError, match="NOTES_TOKEN is not set"):
        load_settings()


def test_unknown_top_level_key_is_rejected(config_file: Path) -> None:
    config_file.write_text("prot = 9000\n")
    with pytest.raises(ConfigError, match="prot"):
        load_settings()


def test_missing_config_file_named_by_env(config_file: Path) -> None:
    with pytest.raises(ConfigError, match="does not exist"):
        load_settings()


def test_invalid_toml(config_file: Path) -> None:
    config_file.write_text("port = \n")
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_settings()


def test_plugin_options_are_checked_at_start(config_file: Path, tmp_path: Path) -> None:
    config_file.write_text(f'data_dir = "{tmp_path}"\n[index]\nurll = "http://192.0.2.5"\n')
    with pytest.raises(ConfigError, match=r"index\.urll"):
        build_runtime(load_settings())


def test_a_source_with_an_unknown_type_is_reported_not_fatal(
    config_file: Path, tmp_path: Path
) -> None:
    config_file.write_text(
        f'data_dir = "{tmp_path}"\n[connectors.nope]\nurl = "http://x.example"\n'
    )
    runtime = build_runtime(load_settings())
    try:
        assert "Unknown connector type 'nope'" in runtime.source_errors["nope"]
        assert "nope" not in runtime.connectors
    finally:
        runtime.close()
