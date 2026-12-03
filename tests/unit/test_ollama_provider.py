"""Regression tests for the Ollama HTTP and CLI integration."""

from __future__ import annotations

import json
from urllib.error import URLError

import pytest

from forgex.models.base import GenerationResult, ModelMessage
from forgex.models.errors import ModelInferenceError, ModelNotFoundError
from forgex.models.providers.ollama import OllamaProvider


class FakeResponse:
    status = 200

    def __init__(self, body: bytes) -> None:
        self.body = body

    def __enter__(self) -> FakeResponse:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def read(self) -> bytes:
        return self.body


def test_pull_model_uses_configured_http_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["payload"] = json.loads(req.data.decode("utf-8"))
        captured["timeout"] = timeout
        return FakeResponse(b'{"status":"success"}')

    monkeypatch.setattr("forgex.models.providers.ollama.request.urlopen", fake_urlopen)

    success, message = OllamaProvider.pull_model("qwen:latest", "http://remote:11434/")

    assert success is True
    assert message == "success"
    assert captured["url"] == "http://remote:11434/api/pull"
    assert captured["payload"] == {"name": "qwen:latest", "stream": False}
    assert captured["timeout"] == 3600


def test_pull_model_rejects_empty_name() -> None:
    assert OllamaProvider.pull_model("  ") == (False, "Model name cannot be empty.")


def test_pull_model_cli_fallback_uses_configured_host(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        "forgex.models.providers.ollama.request.urlopen",
        lambda *args, **kwargs: (_ for _ in ()).throw(URLError("offline")),
    )
    monkeypatch.setattr("forgex.models.providers.ollama.shutil.which", lambda _: "/bin/ollama")
    captured: dict[str, object] = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["env"] = kwargs["env"]
        return type("Proc", (), {"returncode": 0, "stdout": "success", "stderr": ""})()

    monkeypatch.setattr("forgex.models.providers.ollama.subprocess.run", fake_run)

    assert OllamaProvider.pull_model("coder:latest", "http://remote:11434") == (
        True,
        "success",
    )
    assert captured["env"]["OLLAMA_HOST"] == "http://remote:11434"


def test_generation_falls_back_to_cli_only_when_daemon_is_unreachable(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = OllamaProvider(model_name="coder:latest")
    expected = GenerationResult(text="fallback", model="coder:latest", provider="ollama")
    monkeypatch.setattr(
        provider,
        "_chat_http",
        lambda _: (_ for _ in ()).throw(
            ModelInferenceError("Cannot reach Ollama at localhost", provider="ollama")
        ),
    )
    monkeypatch.setattr(provider, "_chat_cli", lambda *args, **kwargs: expected)

    result = provider._generate_sync([ModelMessage(role="user", content="hi")])

    assert result is expected


def test_missing_model_does_not_trigger_cli_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = OllamaProvider(model_name="missing:latest")
    called = False

    def missing(_):
        raise ModelNotFoundError("model missing", provider="ollama", model="missing:latest")

    def cli(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("CLI fallback should not run")

    monkeypatch.setattr(provider, "_chat_http", missing)
    monkeypatch.setattr(provider, "_chat_cli", cli)

    with pytest.raises(ModelNotFoundError):
        provider._generate_sync([ModelMessage(role="user", content="hi")])

    assert called is False



def test_list_models_returns_empty_api_result_without_cli(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "forgex.models.providers.ollama.request.urlopen",
        lambda *args, **kwargs: FakeResponse(b'{"models":[]}'),
    )
    monkeypatch.setattr("forgex.models.providers.ollama.shutil.which", lambda _: None)

    assert OllamaProvider.list_local_models("http://remote:11434") == []



def test_cli_generation_uses_stdin_for_large_prompts(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = OllamaProvider(model_name="coder:latest")
    monkeypatch.setattr("forgex.models.providers.ollama.shutil.which", lambda _: "ollama")
    captured: dict[str, object] = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["input"] = kwargs["input"]
        captured["host"] = kwargs["env"]["OLLAMA_HOST"]
        return type("Proc", (), {"returncode": 0, "stdout": "answer", "stderr": ""})()

    monkeypatch.setattr("forgex.models.providers.ollama.subprocess.run", fake_run)
    result = provider._chat_cli([ModelMessage(role="user", content="x" * 50000)])

    assert captured["command"] == ["ollama", "run", "coder:latest"]
    assert len(captured["input"]) > 50000
    assert captured["host"] == provider.base_url
    assert result.text == "answer"



def test_invalid_http_json_does_not_trigger_cli_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = OllamaProvider(model_name="coder:latest")
    monkeypatch.setattr(
        "forgex.models.providers.ollama.request.urlopen",
        lambda *args, **kwargs: FakeResponse(b"not-json"),
    )
    called = False

    def cli(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("Malformed HTTP response must not be retried")

    monkeypatch.setattr(provider, "_chat_cli", cli)
    with pytest.raises(ModelInferenceError, match="Invalid Ollama HTTP response"):
        provider._generate_sync([ModelMessage(role="user", content="hello")])
    assert called is False


def test_is_available_checks_daemon_api_not_cli_presence(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = OllamaProvider(base_url="http://ollama.example:11434")
    captured = {}

    def fake_urlopen(req, timeout):
        captured["url"] = req.full_url
        captured["timeout"] = timeout
        return FakeResponse(b'{"version":"0.5.0"}')

    monkeypatch.setattr("forgex.models.providers.ollama.request.urlopen", fake_urlopen)
    assert provider.is_available() is True
    assert captured == {"url": "http://ollama.example:11434/api/version", "timeout": 3}


def test_is_available_is_false_when_daemon_is_down_even_if_cli_exists(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = OllamaProvider()
    monkeypatch.setattr(
        "forgex.models.providers.ollama.request.urlopen",
        lambda *args, **kwargs: (_ for _ in ()).throw(URLError("connection refused")),
    )
    monkeypatch.setattr("forgex.models.providers.ollama.shutil.which", lambda _: "/usr/bin/ollama")
    assert provider.is_available() is False


def test_is_available_treats_http_error_as_reachable_daemon(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from urllib.error import HTTPError

    provider = OllamaProvider()
    monkeypatch.setattr(
        "forgex.models.providers.ollama.request.urlopen",
        lambda *args, **kwargs: (_ for _ in ()).throw(
            HTTPError("http://localhost:11434/api/version", 404, "not found", {}, None)
        ),
    )
    assert provider.is_available() is True



def test_http_response_must_be_json_object(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = OllamaProvider(model_name="coder:latest")
    monkeypatch.setattr(
        "forgex.models.providers.ollama.request.urlopen",
        lambda *args, **kwargs: FakeResponse(b'["unexpected"]'),
    )
    with pytest.raises(ModelInferenceError, match="expected a JSON object"):
        provider._chat_http({"model": "coder:latest"})


def test_cli_generation_rejects_empty_response(monkeypatch: pytest.MonkeyPatch) -> None:
    provider = OllamaProvider(model_name="coder:latest")
    monkeypatch.setattr(
        "forgex.models.providers.ollama.shutil.which", lambda _: "ollama"
    )
    monkeypatch.setattr(
        "forgex.models.providers.ollama.subprocess.run",
        lambda *args, **kwargs: type(
            "Proc", (), {"returncode": 0, "stdout": "  ", "stderr": ""}
        )(),
    )
    with pytest.raises(ModelInferenceError, match="empty assistant response"):
        provider._chat_cli([ModelMessage(role="user", content="hello")])



def test_ollama_timeout_does_not_repeat_generation_through_cli(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = OllamaProvider(model_name="coder:latest")
    monkeypatch.setattr(
        "forgex.models.providers.ollama.request.urlopen",
        lambda *args, **kwargs: (_ for _ in ()).throw(URLError(TimeoutError("timed out"))),
    )
    called = False

    def cli(*args, **kwargs):
        nonlocal called
        called = True
        raise AssertionError("A timed-out generation must not be retried")

    monkeypatch.setattr(provider, "_chat_cli", cli)
    with pytest.raises(ModelInferenceError, match="request timed out"):
        provider._generate_sync([ModelMessage(role="user", content="hello")])
    assert called is False

def test_generation_payload_keeps_model_warm_and_respects_runtime_options(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider = OllamaProvider(
        model_name="coder:latest",
        keep_alive="5m",
        context_window=4096,
        max_output_tokens=768,
    )
    captured: dict[str, object] = {}

    def fake_chat(payload):
        captured.update(payload)
        return {"message": {"content": "ok"}, "model": "coder:latest"}

    monkeypatch.setattr(provider, "_chat_http", fake_chat)
    result = provider._generate_sync(
        [ModelMessage(role="user", content="hello")],
        max_output_tokens=256,
        context_window=2048,
        temperature=0.1,
    )

    assert result.text == "ok"
    assert captured["keep_alive"] == "5m"
    assert captured["options"]["num_predict"] == 256
    assert captured["options"]["num_ctx"] == 2048
    assert captured["options"]["temperature"] == 0.1
