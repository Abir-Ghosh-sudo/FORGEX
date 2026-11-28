"""LangChain Runnable integration for FORGEX model providers."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from forgex.models.base import BaseModelProvider, GenerationResult, ModelMessage

try:
    from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
    from langchain_core.prompt_values import ChatPromptValue, StringPromptValue
    from langchain_core.runnables import Runnable
except ImportError:  # pragma: no cover
    AIMessage = BaseMessage = HumanMessage = SystemMessage = None  # type: ignore[assignment,misc]
    ChatPromptValue = StringPromptValue = None  # type: ignore[assignment,misc]
    Runnable = object  # type: ignore[assignment,misc]


def _as_text(result: Any) -> str:
    if isinstance(result, GenerationResult):
        return result.text
    if isinstance(result, str):
        return result
    content = getattr(result, "content", None)
    if isinstance(content, str):
        return content
    text = getattr(result, "text", None)
    if isinstance(text, str):
        return text
    if isinstance(result, Mapping):
        for key in ("text", "content", "output"):
            value = result.get(key)
            if isinstance(value, str):
                return value
    return str(result)


def build_langchain_messages(
    messages: Sequence[ModelMessage | Mapping[str, Any] | Any],
) -> list[Any]:
    """Convert FORGEX messages to LangChain messages or provider mappings."""
    converted: list[Any] = []
    for item in messages:
        if isinstance(item, ModelMessage):
            message = item
        elif isinstance(item, Mapping):
            message = ModelMessage.from_mapping(item)
        elif BaseMessage is not None and isinstance(item, BaseMessage):
            role = getattr(item, "type", "user")
            role = {"human": "user", "ai": "assistant"}.get(role, role)
            content = item.content
            message = ModelMessage(
                role=str(role),
                content=content if isinstance(content, str) else str(content),
            )
        else:
            raise TypeError(f"Unsupported chat message type: {type(item).__name__}")

        if AIMessage is None:
            converted.append(message.to_dict())
            continue
        role = message.role.lower()
        message_type = (
            SystemMessage
            if role == "system"
            else AIMessage
            if role in {"assistant", "ai"}
            else HumanMessage
        )
        converted.append(message_type(content=message.content))
    return converted


def _provider_messages(value: Any) -> list[ModelMessage | Mapping[str, Any]]:
    if isinstance(value, str):
        return [ModelMessage(role="user", content=value)]
    if ChatPromptValue is not None and isinstance(value, ChatPromptValue):
        value = value.to_messages()
    elif StringPromptValue is not None and isinstance(value, StringPromptValue):
        value = value.text
    elif hasattr(value, "to_messages") and callable(value.to_messages):
        value = value.to_messages()
    elif hasattr(value, "to_string") and callable(value.to_string):
        value = value.to_string()

    if isinstance(value, str):
        return [ModelMessage(role="user", content=value)]
    if isinstance(value, Sequence) and not isinstance(value, (str, bytes)):
        if not value:
            raise ValueError("At least one message is required.")
        messages: list[ModelMessage | Mapping[str, Any]] = []
        for item in value:
            if isinstance(item, (ModelMessage, Mapping)):
                messages.append(item)
                continue
            if BaseMessage is not None and isinstance(item, BaseMessage):
                role = {"human": "user", "ai": "assistant"}.get(item.type, item.type)
                content = item.content
                messages.append(
                    {"role": role, "content": content if isinstance(content, str) else str(content)}
                )
                continue
            raise TypeError(f"Unsupported message in sequence: {type(item).__name__}")
        return messages
    raise TypeError("Runnable input must be text, a message sequence, or a prompt value.")


class LangChainChatAdapter(Runnable):
    """Expose any FORGEX model provider as a LangChain chat Runnable."""

    def __init__(self, provider: BaseModelProvider) -> None:
        self.provider = provider

    def invoke(
        self,
        input: Any,
        config: Any = None,
        *,
        stop: list[str] | None = None,
        **kwargs: Any,
    ) -> Any:
        del config
        if stop:
            kwargs["stop"] = stop
        result = self.provider.generate(_provider_messages(input), **kwargs)
        content = _as_text(result)
        if AIMessage is None:
            return content
        metadata = result.to_dict() if isinstance(result, GenerationResult) else {}
        return AIMessage(content=content, response_metadata=metadata)

    async def ainvoke(
        self,
        input: Any,
        config: Any = None,
        *,
        stop: list[str] | None = None,
        **kwargs: Any,
    ) -> Any:
        del config
        if stop:
            kwargs["stop"] = stop
        result = await self.provider.generate_async(_provider_messages(input), **kwargs)
        content = _as_text(result)
        if AIMessage is None:
            return content
        metadata = result.to_dict() if isinstance(result, GenerationResult) else {}
        return AIMessage(content=content, response_metadata=metadata)


__all__ = ["LangChainChatAdapter", "build_langchain_messages"]
