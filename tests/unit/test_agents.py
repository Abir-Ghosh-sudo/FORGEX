"""Unit tests for FORGEX agents."""

from __future__ import annotations

import pytest

from forgex.models.base import GenerationResult

from forgex.agents.roles.planner import PlannerRole
from forgex.agents.roles.coder import CoderRole
from forgex.agents.roles.reviewer import ReviewerRole
from forgex.agents.roles.tester import TesterRole
from forgex.core.exceptions import AgentError
from forgex.agents.roles.base import AgentRole


class TestAgentRoles:
    def test_planner_role(self):
        assert PlannerRole().name == "planner"

    def test_coder_role(self):
        assert CoderRole().name == "coder"

    def test_reviewer_role(self):
        assert ReviewerRole().name == "reviewer"

    def test_tester_role(self):
        assert TesterRole().name == "tester"


@pytest.mark.asyncio
async def test_agent_role_prefers_native_async_model_generation():
    class AsyncModel:
        def __init__(self):
            self.async_called = False
            self.sync_called = False

        async def generate_async(self, messages, **kwargs):
            self.async_called = True
            return GenerationResult(
                text='{"summary": "done", "steps": []}',
                model="test-model",
                provider="test",
            )

        def generate(self, messages, **kwargs):
            self.sync_called = True
            raise AssertionError("Synchronous generation should not be used.")

    model = AsyncModel()
    result = await PlannerRole(model=model).run(
        {"task": "test task", "workspace": ".", "context": "Unit-test context"}
    )
    assert result.data["summary"] == "done"
    assert model.async_called is True
    assert model.sync_called is False


def test_agent_json_parser_extracts_fenced_object_with_nested_braces():
    response = 'Here is the result:\n```json\n{"summary":"a } brace","steps":[{"id":"1"}]}\n```'
    parsed = AgentRole.parse_json(response)
    assert parsed["summary"] == "a } brace"
    assert parsed["steps"][0]["id"] == "1"


def test_agent_json_parser_rejects_non_object_json():
    with pytest.raises(AgentError):
        AgentRole.parse_json('["not", "an", "object"]')
