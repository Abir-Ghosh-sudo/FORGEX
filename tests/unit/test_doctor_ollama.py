"""Tests for actionable Ollama readiness diagnostics."""

from __future__ import annotations

from types import SimpleNamespace

from forgex.cli.commands import doctor


def _settings(provider: str = "auto") -> SimpleNamespace:
    return SimpleNamespace(
        model=SimpleNamespace(
            provider=provider,
            model_name="coder:1b",
            ollama_base_url="http://localhost:11434",
            planner_model="planner:2b",
            coder_model=None,
            reviewer_model="reviewer:3b",
            tester_model="tester:1b",
        )
    )


def test_doctor_does_not_mark_installed_cli_as_running_daemon(monkeypatch) -> None:
    monkeypatch.setattr(doctor, "get_settings", lambda: _settings())
    monkeypatch.setattr(doctor.shutil, "which", lambda _: "/usr/bin/ollama")
    monkeypatch.setattr(doctor.OllamaProvider, "is_available", lambda self: False)

    result = doctor._check_ollama()

    assert result.status == "WARN"
    assert "daemon is unreachable" in result.details.lower()
    assert "ollama serve" in result.details


def test_doctor_reports_missing_specialist_models_with_pull_commands(monkeypatch) -> None:
    monkeypatch.setattr(doctor, "get_settings", lambda: _settings())
    monkeypatch.setattr(doctor.OllamaProvider, "is_available", lambda self: True)
    monkeypatch.setattr(
        doctor.OllamaProvider,
        "list_local_models",
        lambda url: ["coder:1b"],
    )

    result = doctor._check_ollama()

    assert result.status == "WARN"
    assert "planner:2b" in result.details
    assert "forgex model pull reviewer:3b" in result.details


def test_doctor_marks_configured_ollama_models_ready(monkeypatch) -> None:
    monkeypatch.setattr(doctor, "get_settings", lambda: _settings())
    monkeypatch.setattr(doctor.OllamaProvider, "is_available", lambda self: True)
    monkeypatch.setattr(
        doctor.OllamaProvider,
        "list_local_models",
        lambda url: ["coder:1b", "planner:2b", "reviewer:3b", "tester:1b"],
    )

    result = doctor._check_ollama()

    assert result.status == "PASS"
    assert "Daemon reachable" in result.details
