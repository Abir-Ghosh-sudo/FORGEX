"""Tests for persistent FORGEX configuration."""

from __future__ import annotations

import json

from forgex.config.manager import ConfigurationManager
from forgex.config.settings import ForgexSettings


def test_configuration_manager_has_default_path_and_path_alias() -> None:
    manager = ConfigurationManager()

    assert manager.config_path == manager.config_file
    assert manager.config_path.name == "config.json"


def test_configuration_update_persists_nested_model_settings(tmp_path) -> None:
    settings = ForgexSettings()
    manager = ConfigurationManager(tmp_path, settings=settings)

    updated = manager.update(
        {"model": {"provider": "ollama", "model_name": "persisted-model:latest"}}
    )

    saved = json.loads(manager.config_file.read_text(encoding="utf-8"))
    assert updated.model.model_name == "persisted-model:latest"
    assert saved["model"]["provider"] == "ollama"
    assert saved["model"]["model_name"] == "persisted-model:latest"


def test_custom_configuration_directory_loads_its_own_file(tmp_path) -> None:
    config = tmp_path / "config.json"
    config.write_text(
        json.dumps({"model": {"provider": "ollama", "model_name": "custom-model:latest"}}),
        encoding="utf-8",
    )
    manager = ConfigurationManager(tmp_path)

    loaded = manager.load()

    assert loaded.model.provider == "ollama"
    assert loaded.model.model_name == "custom-model:latest"
