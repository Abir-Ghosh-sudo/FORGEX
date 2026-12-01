"""Role-aware model routing with safe fallback to the default model."""

from __future__ import annotations

import logging
from typing import Any

from forgex.models.errors import ModelNotFoundError
from forgex.models.manager import ModelManager

logger = logging.getLogger(__name__)


class RoleModelRouter:
    """Dispatch agent requests to configured specialist models."""

    _ROLE_SETTINGS = {
        "planner": "planner_model",
        "coder": "coder_model",
        "reviewer": "reviewer_model",
        "tester": "tester_model",
    }

    def __init__(self, manager: ModelManager) -> None:
        self.manager = manager

    def model_for(self, agent: str | None) -> str:
        setting_name = self._ROLE_SETTINGS.get(str(agent or "").lower())
        configured = getattr(self.manager.settings, setting_name, None) if setting_name else None
        return str(configured or self.manager.settings.model_name)

    def generate(self, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        agent = kwargs.pop("agent", None)
        selected = self.model_for(agent)
        try:
            return self.manager.generate(messages, model=selected, **kwargs)
        except ModelNotFoundError:
            fallback = self.manager.settings.model_name
            if selected == fallback:
                raise
            logger.warning(
                "Specialist model '%s' for %s is unavailable; falling back to '%s'.",
                selected,
                agent,
                fallback,
            )
            return self.manager.generate(messages, model=fallback, **kwargs)

    async def generate_async(self, messages: list[dict[str, Any]], **kwargs: Any) -> Any:
        agent = kwargs.pop("agent", None)
        selected = self.model_for(agent)
        try:
            return await self.manager.generate_async(messages, model=selected, **kwargs)
        except ModelNotFoundError:
            fallback = self.manager.settings.model_name
            if selected == fallback:
                raise
            logger.warning(
                "Specialist model '%s' for %s is unavailable; falling back to '%s'.",
                selected,
                agent,
                fallback,
            )
            return await self.manager.generate_async(messages, model=fallback, **kwargs)


__all__ = ["RoleModelRouter"]
