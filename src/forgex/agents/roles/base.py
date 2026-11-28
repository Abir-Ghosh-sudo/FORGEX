"""Base role abstractions for FORGEX agents."""

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

from forgex.agents.prompts.base import PromptTemplate, render_prompt_messages
from forgex.core.exceptions import AgentError

logger = logging.getLogger(__name__)


@runtime_checkable
class AgentModelProtocol(Protocol):
    def generate(self, messages: list[dict[str, str]], **kwargs: Any) -> Any: ...


@dataclass(slots=True)
class AgentRoleResult:
    agent: str
    content: str
    data: dict[str, Any] = field(default_factory=dict)
    messages: list[dict[str, str]] = field(default_factory=list)
    raw: Any = None

    def to_state_update(self) -> dict[str, Any]:
        return {
            "current_agent": self.agent,
            "output": self.data or self.content,
            "messages": self.messages,
        }


class AgentRole:
    """Base class for prompt-driven FORGEX agent roles."""

    name: str = "agent"
    template: PromptTemplate

    def __init__(self, model: AgentModelProtocol | None = None) -> None:
        self.model = model

    def build_messages(self, variables: Mapping[str, Any]) -> list[dict[str, str]]:
        return render_prompt_messages(self.template, variables)

    async def run(self, variables: Mapping[str, Any]) -> AgentRoleResult:
        messages = self.build_messages(variables)
        if self.model is None:
            raise AgentError(
                f"Agent '{self.name}' requires a configured model.",
                details={"agent": self.name},
            )
        try:
            async_generate = getattr(self.model, "generate_async", None)
            if callable(async_generate):
                response = await async_generate(messages, agent=self.name)
            elif hasattr(self.model, "agenerate") and callable(self.model.agenerate):
                response = await self.model.agenerate(messages, agent=self.name)
            else:
                generate_fn = self.model.generate
                if inspect.iscoroutinefunction(generate_fn):
                    response = await generate_fn(messages, agent=self.name)
                else:
                    response = await asyncio.to_thread(
                        generate_fn, messages, agent=self.name
                    )
            if inspect.isawaitable(response):
                response = await response
        except Exception as exc:
            raise AgentError(
                f"Agent '{self.name}' failed during model generation: {exc}",
                details={"agent": self.name},
            ) from exc

        content = self._extract_content(response)
        data = self.parse_json(content)
        self.validate(data)
        trace = [*messages, {"role": "assistant", "content": content}]
        return AgentRoleResult(
            agent=self.name,
            content=content,
            data=data,
            messages=trace,
            raw=response,
        )

    def validate(self, data: dict[str, Any]) -> None:
        if not isinstance(data, dict):
            raise AgentError(
                f"Agent '{self.name}' must return a JSON object.",
                details={"agent": self.name},
            )

    @staticmethod
    def _json_object_candidates(text: str) -> list[str]:
        candidates: list[str] = []
        fenced = re.search(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.I)
        if fenced:
            candidates.append(fenced.group(1).strip())

        start = -1
        depth = 0
        in_string = False
        escaped = False
        for index, char in enumerate(text):
            if start < 0:
                if char == "{":
                    start = index
                    depth = 1
                continue
            if in_string:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == '"':
                    in_string = False
                continue
            if char == '"':
                in_string = True
            elif char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    candidates.append(text[start : index + 1])
                    start = -1
        return candidates

    @staticmethod
    def parse_json(content: str) -> dict[str, Any]:
        text = (content or "").strip()
        if not text:
            raise AgentError("Agent returned empty content.")
        candidates = [text, *AgentRole._json_object_candidates(text)]
        last_error: Exception | None = None
        for candidate in candidates:
            try:
                parsed = json.loads(candidate)
                if isinstance(parsed, dict):
                    return parsed
            except (json.JSONDecodeError, TypeError) as exc:
                last_error = exc
        raise AgentError(
            "Agent response is not valid JSON. The model must return one JSON object.",
            details={"error": str(last_error) if last_error else "not an object"},
        )

    @staticmethod
    def _extract_content(response: Any) -> str:
        if response is None:
            return ""
        if isinstance(response, str):
            return response.strip()
        if isinstance(response, Mapping):
            for key in ("content", "text", "output"):
                value = response.get(key)
                if isinstance(value, str):
                    return value.strip()
            message = response.get("message")
            if isinstance(message, Mapping):
                content = message.get("content")
                if isinstance(content, str):
                    return content.strip()
            choices = response.get("choices")
            if isinstance(choices, list) and choices:
                first = choices[0]
                if isinstance(first, Mapping):
                    message = first.get("message")
                    if isinstance(message, Mapping) and isinstance(message.get("content"), str):
                        return str(message["content"]).strip()
                    value = first.get("text") or first.get("content")
                    if isinstance(value, str):
                        return value.strip()
            return json.dumps(response, ensure_ascii=False, default=str)
        content = getattr(response, "content", None)
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            blocks = [
                str(block.get("text", ""))
                for block in content
                if isinstance(block, Mapping) and block.get("type") == "text"
            ]
            if blocks:
                return "\n".join(blocks).strip()
        text = getattr(response, "text", None)
        if isinstance(text, str):
            return text.strip()
        return str(response).strip()


__all__ = ["AgentModelProtocol", "AgentRole", "AgentRoleResult"]
