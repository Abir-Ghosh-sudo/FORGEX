"""Tests for final coding workflow completion gates."""

from __future__ import annotations

import pytest

from forgex.core.exceptions import ExecutionError
from forgex.core.orchestrator import WorkflowOrchestrator


def test_final_state_accepts_approved_and_verified_work():
    WorkflowOrchestrator._validate_final_state(
        {
            "review": {"approved": True},
            "implementation": {"blockers": []},
            "test_report": {"verified": True, "summary": "Tests passed."},
        }
    )


@pytest.mark.parametrize(
    "state, expected",
    [
        ({"review": {"approved": False}}, "Code review did not approve"),
        (
            {"implementation": {"blockers": ["File write denied"]}},
            "unresolved blockers",
        ),
        (
            {"test_report": {"verified": False, "summary": "No tests discovered."}},
            "remains unverified",
        ),
        (
            {"test_report": {"verified": None, "summary": "Test runner unavailable."}},
            "remains unverified",
        ),
    ],
)
def test_final_state_rejects_unverified_work(state, expected):
    with pytest.raises(ExecutionError, match=expected):
        WorkflowOrchestrator._validate_final_state(state)


def test_final_state_allows_custom_workflows_without_agent_reports():
    WorkflowOrchestrator._validate_final_state({"output": "custom result"})
