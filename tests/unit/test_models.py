"""Unit tests for FORGEX models layer."""

from __future__ import annotations

import pytest

from forgex.models.base import ModelMessage, GenerationResult, StreamChunk
from forgex.models.context_budget import ContextBudgeter
from forgex.models.errors import ModelConfigurationError, ModelNotFoundError
from forgex.models.hardware import detect_hardware
from forgex.models.router import ModelRoute, ModelRouter
from forgex.models.providers.openai_compatible import OpenAICompatibleProvider
from forgex.config.settings import ModelSettings


class TestModelMessage:
    def test_from_mapping(self):
        msg = ModelMessage.from_mapping({"role": "user", "content": "hello"})
        assert msg.role == "user"
        assert msg.content == "hello"

    def test_to_dict(self):
        msg = ModelMessage(role="system", content="sys")
        d = msg.to_dict()
        assert d == {"role": "system", "content": "sys"}


class TestGenerationResult:
    def test_to_dict(self):
        r = GenerationResult(text="hi", model="m", provider="p")
        d = r.to_dict()
        assert d["text"] == "hi"
        assert d["model"] == "m"
        assert d["provider"] == "p"


class TestContextBudgeter:
    def test_fit_messages_empty(self):
        b = ContextBudgeter(context_window=4096)
        msgs, budget = b.fit_messages([])
        assert msgs == []
        assert budget.fits is True

    def test_fit_messages_fits(self):
        b = ContextBudgeter(context_window=4096)
        msgs = [
            {"role": "system", "content": "You are a coder."},
            {"role": "user", "content": "Hello world"},
        ]
        fitted, budget = b.fit_messages(msgs)
        assert budget.fits is True
        assert len(fitted) == 2


class TestHardware:
    def test_detect_hardware(self):
        hw = detect_hardware()
        assert hw.system in {"Windows", "Linux", "Darwin"}
        assert hw.cpu_count >= 1
        assert hw.preferred_provider in {"ollama", "llama_cpp", "transformers"}


class TestModelRouter:
    def test_validate_provider(self):
        router = ModelRouter()
        with pytest.raises(Exception):
            router._validate_provider("invalid")

    def test_normalize_provider(self):
        assert ModelRouter._normalize_provider("llama.cpp") == "llama_cpp"
        assert ModelRouter._normalize_provider("hf") == "transformers"


class TestErrors:
    def test_model_configuration_error(self):
        with pytest.raises(ModelConfigurationError):
            raise ModelConfigurationError("bad config")

    def test_model_not_found(self):
        with pytest.raises(ModelNotFoundError) as exc:
            raise ModelNotFoundError("not found", model="x")
        assert exc.value.model == "x"



def test_openai_compatible_provider_parses_complete_generation_result():
    provider = OpenAICompatibleProvider(model_name="test-model")
    result = provider._parse_response(
        {
            "choices": [
                {
                    "message": {"content": "hello"},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": 4,
                "completion_tokens": 2,
                "total_tokens": 6,
            },
        }
    )

    assert result.text == "hello"
    assert result.model == "test-model"
    assert result.provider == "openai_compatible"
    assert result.total_tokens == 6


def test_openai_compatible_provider_declares_valid_capabilities():
    provider = OpenAICompatibleProvider(model_name="test-model")
    capabilities = provider.capabilities

    assert capabilities.streaming is True
    assert capabilities.tool_calling is True
    assert capabilities.local_only is False


def test_cloud_model_provider_can_be_configured():
    settings = ModelSettings(
        provider="openai_compatible",
        model_name="test-model",
        openai_base_url="https://router.huggingface.co/v1",
        openai_api_key="test-token",
    )

    assert settings.provider == "openai_compatible"
    assert settings.openai_api_key == "test-token"


def test_low_resource_model_defaults_are_safe_for_laptops():
    settings = ModelSettings()

    assert settings.model_name == "qwen2.5-coder:1.5b"
    assert settings.context_window == 4096
    assert settings.max_output_tokens == 1024
    assert settings.ollama_num_threads == 4
    assert settings.ollama_num_batch == 64
    assert settings.ollama_keep_alive == "0"


def test_ollama_provider_applies_resource_limits(monkeypatch):
    from forgex.models.providers.ollama import OllamaProvider

    provider = OllamaProvider(
        model_name="test-model",
        num_threads=2,
        num_batch=32,
        keep_alive="1m",
    )
    captured = {}

    def fake_chat(payload):
        captured.update(payload)
        return {
            "model": "test-model",
            "message": {"content": "ok"},
            "eval_count": 1,
            "prompt_eval_count": 1,
        }

    monkeypatch.setattr(provider, "_chat_http", fake_chat)
    result = provider._generate_sync([ModelMessage(role="user", content="hi")])

    assert result.text == "ok"
    assert captured["keep_alive"] == "1m"
    assert captured["options"]["num_thread"] == 2
    assert captured["options"]["num_ctx"] == 8192
    assert captured["options"]["num_batch"] == 32


def test_hardware_module_probe_does_not_import_ml_runtime(monkeypatch):
    from forgex.models import hardware

    calls = []

    def fake_find_spec(name):
        calls.append(name)
        return None

    monkeypatch.setattr(hardware.importlib.util, "find_spec", fake_find_spec)

    assert hardware._module_available("transformers") is False
    assert calls == ["transformers"]


def test_model_router_checks_optional_packages_without_importing(monkeypatch):
    import importlib.util

    from forgex.models.router import ModelRouter

    checked = []

    def fake_find_spec(name):
        checked.append(name)
        return None

    monkeypatch.setattr(importlib.util, "find_spec", fake_find_spec)

    assert ModelRouter._module_available("transformers") is False
    assert checked == ["transformers"]



def test_ollama_missing_model_error_includes_recovery_steps(monkeypatch):
    import asyncio
    from urllib.error import HTTPError
    from io import BytesIO

    from forgex.models.providers.ollama import OllamaProvider

    provider = OllamaProvider(model_name="qwen2.5-coder:1.5b")
    body = BytesIO(b'{"error":"model not found"}')

    def missing_model(*args, **kwargs):
        raise HTTPError(
            url="http://127.0.0.1:11434/api/chat",
            code=404,
            msg="Not Found",
            hdrs=None,
            fp=body,
        )

    monkeypatch.setattr(
        "forgex.models.providers.ollama.request.urlopen",
        missing_model,
    )

    with pytest.raises(ModelNotFoundError) as exc:
        provider._chat_http({"model": provider.model_name})

    assert "forgex model pull qwen2.5-coder:1.5b" in str(exc.value)
    assert "forgex model list" in str(exc.value)


def test_async_provider_keeps_model_not_found_error(monkeypatch):
    import asyncio

    from forgex.models.providers.ollama import OllamaProvider

    provider = OllamaProvider(model_name="missing-model")

    def raise_missing_model(*args, **kwargs):
        raise ModelNotFoundError(
            "Model is not installed.",
            provider="ollama",
            model="missing-model",
        )

    monkeypatch.setattr(provider, "_generate_sync", raise_missing_model)

    with pytest.raises(ModelNotFoundError, match="not installed"):
        asyncio.run(
            provider.generate_async([{"role": "user", "content": "hello"}])
        )



def test_context_budget_preserves_latest_user_task_with_large_system_context():
    budgeter = ContextBudgeter(
        context_window=1024,
        reserved_output_tokens=128,
        safety_margin_tokens=64,
    )
    messages = [
        {"role": "system", "content": "repository context " * 5000},
        {"role": "user", "content": "old request " * 500},
        {"role": "user", "content": "LATEST TASK: fix Ollama routing " * 500},
    ]

    fitted, budget = budgeter.fit_messages(messages)

    assert fitted
    assert fitted[-1].role == "user"
    assert "LATEST TASK: fix Ollama routing" in fitted[-1].content
    assert budget.fits is True
    assert budget.truncated is True
    assert budget.estimated_prompt_tokens <= budget.prompt_budget_tokens


def test_context_budget_does_not_let_system_prompt_overrun_input_budget():
    budgeter = ContextBudgeter(
        context_window=512,
        reserved_output_tokens=128,
        safety_margin_tokens=64,
    )
    fitted, budget = budgeter.fit_messages(
        [
            {"role": "system", "content": "very long system " * 3000},
            {"role": "user", "content": "keep this task"},
        ]
    )

    assert fitted[-1].content == "keep this task"
    assert budget.fits is True



def test_auto_router_keeps_ollama_tag_on_ollama_provider(monkeypatch):
    settings = ModelSettings(provider="auto", model_name="qwen2.5-coder:1.5b")
    router = ModelRouter()
    monkeypatch.setattr("forgex.models.router.shutil.which", lambda _: None)
    monkeypatch.setattr(router, "_module_available", lambda _: True)

    assert router._select_provider(settings, model_path=None) == "ollama"



def test_auto_router_detects_ollama_role_model_override(monkeypatch):
    settings = ModelSettings(provider="auto", model_name="Qwen/Qwen2.5-Coder")
    router = ModelRouter()
    monkeypatch.setattr("forgex.models.router.shutil.which", lambda _: None)
    monkeypatch.setattr(router, "_module_available", lambda _: True)

    route = router.resolve(settings, model_override="qwen2.5:3b")

    assert route.provider == "ollama"
    assert route.model_name == "qwen2.5:3b"


@pytest.mark.asyncio
async def test_openai_compatible_aclose_releases_async_http_client():
    from forgex.models.providers.openai_compatible import OpenAICompatibleProvider

    provider = OpenAICompatibleProvider(model_name="test-model")

    class AsyncClient:
        closed = False

        async def aclose(self):
            self.closed = True

    client = AsyncClient()
    provider._async_client = client

    await provider.aclose()

    assert client.closed
    assert provider._async_client is None
