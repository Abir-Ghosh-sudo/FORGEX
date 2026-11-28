"""Reusable panels and message renderers for the FORGEX TUI."""

from __future__ import annotations

from pathlib import Path

from rich.console import Console
from rich.markdown import Markdown
from rich.panel import Panel
from rich.text import Text

from forgex.cli.ui.theme import CYAN, PURPLE, SILVER


def render_workspace(console: Console, workspace: Path) -> None:
    """Show the active workspace and the most useful session shortcuts."""
    details = Text()
    details.append("WORKSPACE  ", style=f"bold {SILVER}")
    details.append(str(workspace), style="bold white")
    details.append("\nSESSION    ", style=f"bold {SILVER}")
    details.append("Ready", style="bold #54D68B")
    details.append("\nSHORTCUTS  ", style=f"bold {SILVER}")
    details.append("/help", style=f"bold {CYAN}")
    details.append("  commands   ", style=SILVER)
    details.append("/clear", style=f"bold {CYAN}")
    details.append("  clear chat   ", style=SILVER)
    details.append("/exit", style=f"bold {CYAN}")
    details.append("  quit", style=SILVER)
    console.print(
        Panel(
            details,
            title=f"[bold {PURPLE}]WORKSPACE[/]",
            border_style=CYAN,
            padding=(0, 2),
        )
    )


def render_assistant(console: Console, answer: str) -> None:
    """Render a model response as readable Markdown."""
    console.print(
        Panel(
            Markdown(answer, code_theme="monokai"),
            title=f"[bold {PURPLE}]FORGEX[/]",
            border_style=CYAN,
            padding=(1, 2),
        )
    )


def render_error(console: Console, message: str, *, title: str = "FORGEX ERROR") -> None:
    """Render an error without dumping a traceback into the chat."""
    console.print(
        Panel(
            Text(message, style="white"),
            title=f"[bold #FF6B7A]{title}[/]",
            border_style="#FF6B7A",
            padding=(0, 2),
        )
    )


def render_help(console: Console) -> None:
    """Show concise command help and explain automatic intent routing."""
    body = (
        f"[bold {CYAN}]/help[/]   Show this help\n"
        f"[bold {CYAN}]/clear[/]  Clear the screen and chat history\n"
        f"[bold {CYAN}]/exit[/]   End the session\n\n"
        f"[bold {PURPLE}]Ask normally[/]: questions and conversation go to chat.\n"
        f"[bold {PURPLE}]Give a task[/]: explicit requests to build, fix, edit, or test "
        "code use the coding workflow."
    )
    console.print(
        Panel(body, title=f"[bold {PURPLE}]COMMANDS & USAGE[/]", border_style=PURPLE)
    )


__all__ = ["render_workspace", "render_assistant", "render_error", "render_help"]
