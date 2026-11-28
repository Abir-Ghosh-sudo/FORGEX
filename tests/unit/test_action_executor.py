"""Tests for safe agent action execution."""

from __future__ import annotations

import pytest

from forgex.agents.execution.action_executor import ActionExecutor
from forgex.tools.terminal.models import TerminalExecutionStatus


@pytest.mark.asyncio
async def test_inspect_reads_workspace_file(tmp_path):
    (tmp_path / "sample.py").write_text("print('hello')\n", encoding="utf-8")
    result = await ActionExecutor().execute_action(
        tmp_path, {"type": "inspect", "target": "sample.py"}
    )
    assert result.success is True
    assert "print('hello')" in result.output


@pytest.mark.asyncio
async def test_inspect_rejects_workspace_escape(tmp_path):
    outside = tmp_path.parent / "outside-forgex.txt"
    outside.write_text("secret", encoding="utf-8")
    try:
        result = await ActionExecutor().execute_action(
            tmp_path, {"type": "inspect", "target": "../outside-forgex.txt"}
        )
        assert result.success is False
        assert "escapes workspace" in (result.error or "")
    finally:
        outside.unlink(missing_ok=True)


@pytest.mark.asyncio
async def test_test_action_uses_supervised_command_executor(tmp_path):
    class FakeResult:
        status = TerminalExecutionStatus.SUCCESS
        stdout = "2 passed"
        stderr = ""
        error = None
        exit_code = 0
        truncated = False

    class FakeTerminal:
        async def execute(self, request):
            assert request.argv == ("python", "-m", "pytest")
            return FakeResult()

    result = await ActionExecutor(terminal_executor=FakeTerminal()).execute_action(
        tmp_path, {"type": "test", "command": "python -m pytest"}
    )
    assert result.success is True
    assert result.output == "2 passed"


@pytest.mark.asyncio
async def test_write_action_requires_complete_content(tmp_path):
    async def approve(_operation, _target):
        return True

    result = await ActionExecutor(file_approval_handler=approve).execute_action(
        tmp_path, {"type": "create", "target": "new.py"}
    )
    assert result.success is False
    assert "content field" in (result.error or "")
    assert not (tmp_path / "new.py").exists()
