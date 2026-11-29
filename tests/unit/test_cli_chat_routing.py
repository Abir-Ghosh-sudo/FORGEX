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
        "How do I fix a bug in Python?",
        "How can I update a package?",
        "Kivabe Python e function likhi?",
        "What does the fix command do?",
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
        "Can you build a website for me?",
        "Please update the README",
        "eta thik kore de",
        "ei file ta update kor",
        "amar jonno ekta app banao",
        "code ta likhe dao",
        "push kore de",
    ],
)
def test_explicit_coding_requests_start_coding_workflow(message):
    assert _is_coding_request(message) is True


@pytest.mark.parametrize("message", ["/help", "/clear", "/exit"])
def test_slash_commands_are_not_coding_tasks(message):
    assert _is_coding_request(message) is False


@pytest.mark.asyncio
async def test_conversation_uses_direct_model_and_keeps_history():
    class FakeModel:
        async def generate_async(self, messages, **kwargs):
            assert messages[-1] == {"role": "user", "content": "What is Python?"}
            assert kwargs["max_output_tokens"] == 768
            return "Python is a programming language."

    class FakeApplication:
        model_manager = FakeModel()

    history = []
    answer = await _answer_conversation(FakeApplication(), history, "What is Python?")

    assert answer == "Python is a programming language."
    assert history == [
        {"role": "user", "content": "What is Python?"},
        {"role": "assistant", "content": "Python is a programming language.",
        },
    ]


@pytest.mark.asyncio
async def test_conversation_respects_configured_output_budget_with_interactive_cap():
    class FakeModel:
        class Settings:
            max_output_tokens = 512

        settings = Settings()

        async def generate_async(self, messages, **kwargs):
            assert kwargs["max_output_tokens"] == 512
            return "A complete answer."

    class FakeApplication:
        model_manager = FakeModel()

    answer = await _answer_conversation(FakeApplication(), [], "Explain this carefully")
    assert answer == "A complete answer."


@pytest.mark.asyncio
async def test_conversation_history_is_bounded():
    class FakeModel:
        async def generate_async(self, messages, **kwargs):
            return "Reply"

    class FakeApplication:
        model_manager = FakeModel()

    history = [{"role": "user", "content": str(index)} for index in range(24)]
    await _answer_conversation(FakeApplication(), history, "next")
    assert len(history) == 20


@pytest.mark.asyncio
async def test_conversation_includes_relevant_repository_evidence(tmp_path):
    source = tmp_path / "auth.py"
    source.write_text(
        "def authenticate_user(token):\n    return verify_jwt(token)\n",
        encoding="utf-8",
    )

    class FakeModel:
        async def generate_async(self, messages, **kwargs):
            system = messages[0]["content"]
            assert "[Source: auth.py]" in system
            assert "verify_jwt" in system
            assert "Never invent facts" in system
            return "The authentication logic is in auth.py."

    class FakeApplication:
        model_manager = FakeModel()
        workspace = tmp_path

    answer = await _answer_conversation(FakeApplication(), [], "authenticate user verify jwt")
    assert answer == "The authentication logic is in auth.py."


@pytest.mark.asyncio
async def test_conversation_omits_unrelated_repository_evidence(tmp_path):
    (tmp_path / "auth.py").write_text(
        "def authenticate_user(token):\n    return verify_jwt(token)\n",
        encoding="utf-8",
    )

    class FakeModel:
        async def generate_async(self, messages, **kwargs):
            assert "Repository evidence" not in messages[0]["content"]
            return "Quantum mechanics studies matter and energy at small scales."

    class FakeApplication:
        model_manager = FakeModel()
        workspace = tmp_path

    answer = await _answer_conversation(FakeApplication(), [], "Explain quantum mechanics")
    assert answer.startswith("Quantum mechanics")
