"""Context window budgeting for local model prompts."""

from __future__ import annotations

import math
from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from forgex.models.base import ModelMessage


@dataclass(frozen=True, slots=True)
class ContextBudget:
    """Computed token budget for a request."""

    context_window: int
    reserved_output_tokens: int
    safety_margin_tokens: int
    prompt_budget_tokens: int
    estimated_prompt_tokens: int
    fits: bool
    truncated: bool
    message_count: int


class ContextBudgeter:
    """Estimates prompt size and trims messages to fit model context."""

    def __init__(
        self,
        *,
        context_window: int,
        reserved_output_tokens: int = 2048,
        safety_margin_tokens: int = 256,
        chars_per_token: float = 4.0,
    ) -> None:
        self.context_window = max(256, int(context_window))
        self.reserved_output_tokens = max(1, int(reserved_output_tokens))
        self.safety_margin_tokens = max(0, int(safety_margin_tokens))
        self.chars_per_token = max(1.5, float(chars_per_token))

    @property
    def prompt_budget_tokens(self) -> int:
        budget = self.context_window - self.reserved_output_tokens - self.safety_margin_tokens
        return max(128, budget)

    def estimate_tokens(self, text: str) -> int:
        if not text:
            return 0
        return max(1, int(math.ceil(len(text) / self.chars_per_token)))

    def estimate_messages(
        self,
        messages: Sequence[ModelMessage | Mapping[str, object]],
    ) -> int:
        total = 0
        for msg in messages:
            if isinstance(msg, ModelMessage):
                content = msg.content
                role = msg.role
            else:
                content = str(msg.get("content", ""))
                role = str(msg.get("role", ""))
            total += self.estimate_tokens(content) + self.estimate_tokens(role) + 4
        return total

    def fit_messages(
        self,
        messages: Sequence[ModelMessage | Mapping[str, object]],
    ) -> tuple[list[ModelMessage], ContextBudget]:
        """Fit messages while preserving system guidance and the newest request."""
        normalized: list[ModelMessage] = []
        for msg in messages:
            if isinstance(msg, ModelMessage):
                normalized.append(msg)
            else:
                normalized.append(ModelMessage.from_mapping(msg))  # type: ignore[arg-type]

        if not normalized:
            budget = ContextBudget(
                context_window=self.context_window,
                reserved_output_tokens=self.reserved_output_tokens,
                safety_margin_tokens=self.safety_margin_tokens,
                prompt_budget_tokens=self.prompt_budget_tokens,
                estimated_prompt_tokens=0,
                fits=True,
                truncated=False,
                message_count=0,
            )
            return [], budget

        limit = self.prompt_budget_tokens
        system = [msg for msg in normalized if msg.role.lower() == "system"]
        rest = [msg for msg in normalized if msg.role.lower() != "system"]
        truncated = False
        fitted_system: list[ModelMessage] = []
        used = 0

        # System/RAG context must not consume the entire prompt and evict the
        # user's actual task. Keep it within half the available input budget.
        system_limit = max(32, limit // 2)
        for msg in system:
            cost = self.estimate_messages([msg])
            remaining = system_limit - used
            if cost <= remaining:
                fitted_system.append(msg)
                used += cost
            elif remaining > 8:
                trimmed = self._trim_message(msg, remaining)
                fitted_system.append(trimmed)
                used += self.estimate_messages([trimmed])
                truncated = True
            else:
                truncated = True

        kept_reversed: list[ModelMessage] = []
        for msg in reversed(rest):
            cost = self.estimate_messages([msg])
            remaining = limit - used
            if cost <= remaining:
                kept_reversed.append(msg)
                used += cost
                continue

            # Preserve the latest user/assistant turn by trimming its content
            # to the remaining budget. Older messages are discarded first.
            if not kept_reversed and remaining > 8:
                role_cost = self.estimate_tokens(msg.role) + 4
                trimmed = self._trim_message(msg, max(0, remaining - role_cost))
                trimmed_cost = self.estimate_messages([trimmed])
                if trimmed_cost <= remaining:
                    kept_reversed.append(trimmed)
                    used += trimmed_cost
                else:
                    truncated = True
            truncated = True

        fitted = fitted_system + list(reversed(kept_reversed))
        estimated = self.estimate_messages(fitted)
        fits = estimated <= limit
        budget = ContextBudget(
            context_window=self.context_window,
            reserved_output_tokens=self.reserved_output_tokens,
            safety_margin_tokens=self.safety_margin_tokens,
            prompt_budget_tokens=limit,
            estimated_prompt_tokens=estimated,
            fits=fits,
            truncated=truncated,
            message_count=len(fitted),
        )
        return fitted, budget

    def _trim_message(self, message: ModelMessage, remaining_tokens: int) -> ModelMessage:
        content = message.content
        available_chars = max(0, int(max(0, remaining_tokens) * self.chars_per_token))
        if len(content) <= available_chars:
            return message
        suffix = "\\n...[truncated for context budget]..."
        max_content_chars = max(0, available_chars - len(suffix))
        trimmed = content[:max_content_chars] + suffix
        return ModelMessage(
            role=message.role,
            content=trimmed,
            name=message.name,
            metadata=dict(message.metadata),
        )


__all__ = ["ContextBudget", "ContextBudgeter"]
