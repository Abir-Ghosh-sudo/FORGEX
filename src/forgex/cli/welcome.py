"""Responsive FORGEX terminal welcome screen."""

from __future__ import annotations

from rich.align import Align
from rich.console import Console, Group
from rich.panel import Panel
from rich.prompt import Prompt
from rich.text import Text

from forgex.cli.ui.theme import CYAN, PURPLE, SILVER


def _build_wordmark(compact: bool = False) -> Text:
    """Build a terminal-safe wordmark that adapts to narrow windows."""
    wordmark = Text()
    if compact:
        wordmark.append("FORGE", style=f"bold {CYAN}")
        wordmark.append("X", style=f"bold {PURPLE}")
        return wordmark

    glyphs = {
        "F": ("█████", "██   ", "██   ", "████ ", "██   ", "██   ", "██   "),
        "O": (" ███ ", "██ ██", "██ ██", "██ ██", "██ ██", "██ ██", " ███ "),
        "R": ("████ ", "██ ██", "██ ██", "████ ", "███  ", "██ ██", "██ ██"),
        "G": (" ███ ", "██ ██", "██   ", "██ ██", "██ ██", "██ ██", " ███ "),
        "E": ("█████", "██   ", "██   ", "████ ", "██   ", "██   ", "█████"),
        "X": ("██ ██", "██ ██", " ██ █", "  █  ", " ██ █", "██ ██", "██ ██"),
    }
    for row in range(7):
        for index, letter in enumerate("FORGEX"):
            if index:
                wordmark.append("   ")
            color = CYAN if index % 2 == 0 else PURPLE
            wordmark.append(
                glyphs[letter][row].replace("█", "██"),
                style=f"bold {color}",
            )
        if row != 6:
            wordmark.append("\n")
    return wordmark


def show_welcome(console: Console | None = None, *, wait_for_enter: bool = True) -> None:
    """Render the branded welcome screen without overflowing small terminals."""
    target = console or Console()
    target.clear()

    compact = target.width < 92
    wordmark = Align.center(_build_wordmark(compact=compact))
    intro = Text("YOUR TERMINAL. YOUR CODEBASE. YOUR CONTROL.", style=f"bold {CYAN}")
    tagline = Text("Build Beyond Code.", style=f"bold {PURPLE}")
    workflow = Text("PLAN   •   CODE   •   TEST   •   IMPROVE", style=SILVER)
    mascot = Text(
        "   /\\_/\\\n  ( o.o )   FORGEX\n   > ^ <",
        style=f"bold {CYAN}",
    )
    content = Group(
        Align.center(intro),
        Text(""),
        Align.center(mascot),
        Text(""),
        wordmark,
        Text(""),
        Align.center(tagline),
        Align.center(workflow),
    )
    target.print(
        Panel(
            content,
            title="[bold white] F O R G E X [/]",
            subtitle=f"[{CYAN}]AI CODING AGENT[/{CYAN}]",
            border_style=PURPLE,
            padding=(1, 2),
            expand=False,
        )
    )
    target.print()
    target.print(
        Align.center(
            Text("Press Enter to open your workspace", style=f"bold {CYAN}")
        )
    )
    if wait_for_enter:
        Prompt.ask(
            f"[{CYAN}]Continue[/{CYAN}]",
            console=target,
            default="",
            show_default=False,
        )


__all__ = ["show_welcome"]
