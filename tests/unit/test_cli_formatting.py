"""Tests for concise CLI task-result formatting."""

from __future__ import annotations

from io import StringIO

from rich.console import Console

from forgex.cli.formatting import render_task_result


def test_task_result_hides_internal_agent_messages():
    output = StringIO()
    console = Console(file=output, force_terminal=False)
    render_task_result(
        console,
        {
            "plan": {"summary": "Add a small feature"},
            "implementation": {
                "summary": "Added the feature",
                "files_changed": ["src/example.py"],
                "execution_results": [
                    {
                        "type": "create",
                        "target": "src/example.py",
                        "success": True,
                        "output": "Wrote file",
                    }
                ],
            },
            "test_report": {"verified": True, "summary": "Tests passed"},
            "messages": [{"role": "system", "content": "INTERNAL PROMPT SECRET"}],
        },
    )
    rendered = output.getvalue()
    assert "Added the feature" in rendered
    assert "VERIFIED" in rendered
    assert "src/example.py" in rendered
    assert "INTERNAL PROMPT SECRET" not in rendered
    assert "messages" not in rendered


def test_task_result_handles_empty_state():
    output = StringIO()
    render_task_result(Console(file=output, force_terminal=False), {})
    assert "Task workflow finished" in output.getvalue()
