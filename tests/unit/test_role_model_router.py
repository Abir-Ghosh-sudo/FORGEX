"""Tests for role-based multi-model dispatch."""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from forgex.models.errors import ModelNotFoundError
from forgex.models.role_router import RoleModelRouter


class FakeManager:
    def __init__(self):
        self.settings = SimpleNamespace(
            model_name="default-coder",
            planner_model="planner-specialist",
            coder_model=None,
            reviewer_model="reviewer-specialist",
            tester_model="tester-specialist",
        )
        self.calls = []

    async def generate_async(self, messages, **kwargs):
        self.calls.append(kwargs["model"])
        return kwargs["model"]

    def generate(self, messages, **kwargs):
        self.calls.append(kwargs["model"])
        return kwargs["model"]


def test_role_router_selects_distinct_specialist_models():
    manager = FakeManager()
    router = RoleModelRouter(manager)

    assert router.model_for("planner") == "planner-specialist"
    assert router.model_for("coder") == "default-coder"
    assert router.model_for("reviewer") == "reviewer-specialist"
    assert router.model_for("tester") == "tester-specialist"
    assert router.model_for("unknown") == "default-coder"


@pytest.mark.asyncio
async def test_role_router_dispatches_async_generation_by_agent():
    manager = FakeManager()
    router = RoleModelRouter(manager)

    result = await router.generate_async(
        [{"role": "user", "content": "plan this"}],
        agent="planner",
    )

    assert result == "planner-specialist"
    assert manager.calls == ["planner-specialist"]


def test_role_router_dispatches_sync_generation_by_agent():
    manager = FakeManager()
    router = RoleModelRouter(manager)

    result = router.generate(
        [{"role": "user", "content": "review this"}],
        agent="reviewer",
    )

    assert result == "reviewer-specialist"
    assert manager.calls == ["reviewer-specialist"]


@pytest.mark.asyncio
async def test_role_router_falls_back_when_specialist_model_is_missing():
    manager = FakeManager()

    async def missing_then_default(messages, **kwargs):
        manager.calls.append(kwargs["model"])
        if kwargs["model"] == "planner-specialist":
            raise ModelNotFoundError("missing model", model=kwargs["model"])
        return kwargs["model"]

    manager.generate_async = missing_then_default
    router = RoleModelRouter(manager)

    result = await router.generate_async(
        [{"role": "user", "content": "plan this"}],
        agent="planner",
    )

    assert result == "default-coder"
    assert manager.calls == ["planner-specialist", "default-coder"]
