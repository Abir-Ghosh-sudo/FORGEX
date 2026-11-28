"""Tests for the LangChain provider adapter."""

from __future__ import annotations

import pytest

from forgex.models.adapters.langchain import (
    LangChainChatAdapter,
    _as_text,
    _provider_messages,
    build_langchain_messages,
)
from forgex.models.base import GenerationResult, ModelMessage


def test_provider_messages_accept_plain_text():
    messages = _provider_messages("hello")
    assert messages == [ModelMessage(role="user", content="hello")]


def test_provider_messages_accept_mapping_sequence():
    messages = _provider_messages(
        [{"role": "system", "content": "rules"}, {"role": "user", "content": "hi"}]
    )
    assert messages[0]["role"] == "system"
    assert messages[1]["content"] == "hi"


def test_provider_messages_reject_unsupported_items():
    with pytest.raises(TypeError):
        _provider_messages([object()])


def test_build_langchain_messages_keeps_provider_mapping_without_langchain():
    converted = build_langchain_messages([ModelMessage(role="user", content="hello")])
    assert len(converted) == 1
    assert getattr(converted[0], "content", converted[0].get("content") if isinstance(converted[0], dict) else None) == "hello"


def test_adapter_result_text_is_normalized():
    result = GenerationResult(text="answer", model="test", provider="fake")
    assert _as_text(result) == "answer"
    assert _as_text({"content": "mapping answer"}) == "mapping answer"
    assert _as_text("plain answer") == "plain answer"


class FakeProvider:
    def generate(self, messages, **kwargs):
        return "sync answer"

    async def generate_async(self, messages, **kwargs):
        return GenerationResult(text="async answer", model="fake", provider="fake")


@pytest.mark.asyncio
async def test_adapter_supports_sync_and_async_plain_text_providers():
    adapter = LangChainChatAdapter(FakeProvider())
    sync_result = adapter.invoke("hello")
    async_result = await adapter.ainvoke("hello")

    assert getattr(sync_result, "content", sync_result) == "sync answer"
    assert getattr(async_result, "content", async_result) == "async answer"
