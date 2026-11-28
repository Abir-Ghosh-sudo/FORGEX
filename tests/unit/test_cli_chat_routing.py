"""Tests for chat intent routing and ordinary conversational replies."""

from __future__ import annotations

import pytest

from forgex.cli.commands.chat import _answer_conversation, _is_coding_request


@pytest.mark.parametrize(
    "message",
    [
        "Hi FORGEX",
        "What is dependency injection?",
        "Explain how Python decorators work",
        "Why is my laptop slow?",
        "Tell me about REST APIs",
    ],
)
def test_general_questions_do_not_start_coding_workflow(message):
    assert _is_coding_request(message) is False


@pytest.mark.parametrize(
    "message",
    [
        "Fix the bug in auth.py",
        "Create a FastAPI project",
        "Refactor the database module",
        "Add feature for user login",
        "Run tests and fix failures",
    ],
)
def test_explicit_coding_requests_start_coding_workflow(message):
    assert _is_coding_request(message) is True


@pytest.mark.asyncio
async def test_conversation_uses_direct_model_and_keeps_history():
    class FakeModel:
        async def generate_async(self, messages, **kwargs):
            assert messages[-1] == {"role": "user", "content": "What is Python?"}
            assert kwargs["max_output_tokens"] == 700
            return "Python is a programming language."

    class FakeApplication:
        model_manager = FakeModel()

    history = []
    answer = await _answer_conversation(
        FakeApplication(), history, "What is Python?"
    )

    assert answer == "Python is a programming language."
    assert history == [
        {"role": "user", "content": "What is Python?"},
        {"role": "assistant", "content": "Python is a programming language."},
    ]
