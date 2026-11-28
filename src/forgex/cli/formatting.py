"""Concise, user-facing rendering for completed FORGEX tasks."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.text import Text


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _short(value: Any, limit: int = 600) -> str:
    text = str(value or "").strip()
    if len(text) > limit:
        return text[: limit - 3].rstrip() + "..."
    return text


def render_task_result(console: Console, result: Any) -> None:
    """Render a compact task summary instead of dumping internal graph state."""
    state = _as_mapping(result)
    plan = _as_mapping(state.get("plan"))
    implementation = _as_mapping(state.get("implementation"))
    review = _as_mapping(state.get("review"))
    tests = _as_mapping(state.get("test_report"))
    summary = (
        implementation.get("summary")
        or plan.get("summary")
        or tests.get("summary")
        or "Task workflow finished."
    )
    verified = tests.get("verified")
    if verified is True:
        status, border = "VERIFIED", "green"
    elif verified is False:
        status, border = "NOT VERIFIED", "yellow"
    else:
        status, border = "COMPLETED — verification unavailable", "cyan"

    console.print(
        Panel(Text(_short(summary, 1200)), title=f"FORGEX · {status}", border_style=border)
    )
    files = implementation.get("files_changed") or []
    if files:
        console.print(Text("Files changed", style="bold"))
        for path in files[:30]:
            console.print(Text(f"  • {path}"))
        if len(files) > 30:
            console.print(Text(f"  ... and {len(files) - 30} more"))

    execution_results = implementation.get("execution_results") or []
    visible_results = [item for item in execution_results if isinstance(item, Mapping)]
    if visible_results:
        console.print(Text("Actions", style="bold"))
        for item in visible_results[:20]:
            label = "OK" if item.get("success") else "BLOCKED/FAILED"
            target = _short(item.get("target"), 160)
            detail = item.get("error") or item.get("output") or ""
            line = f"  [{label}] {item.get('type', 'action')}: {target}"
            if detail:
                line += f" — {_short(detail, 300)}"
            console.print(Text(line))
        if len(visible_results) > 20:
            console.print(Text(f"  ... and {len(visible_results) - 20} more"))

    findings = review.get("findings") or []
    if findings:
        console.print(Text("Review findings", style="bold"))
        for finding in findings[:10]:
            if isinstance(finding, Mapping):
                severity = str(finding.get("severity", "info")).upper()
                console.print(Text(f"  [{severity}] {_short(finding.get('issue'), 300)}"))
        if len(findings) > 10:
            console.print(Text(f"  ... and {len(findings) - 10} more"))

    failures = tests.get("failures") or []
    blockers = implementation.get("blockers") or []
    for heading, entries in (("Test failures", failures), ("Blockers", blockers)):
        if entries:
            console.print(Text(heading, style="bold red"))
            for entry in entries[:10]:
                console.print(Text(f"  • {_short(entry, 500)}"))

    if not files and not execution_results and not failures and not blockers:
        output = state.get("output")
        if isinstance(output, str) and output.strip():
            console.print(Text(_short(output, 1200)))


__all__ = ["render_task_result"]
