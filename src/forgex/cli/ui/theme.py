"""Shared visual theme for the FORGEX terminal interface."""

from __future__ import annotations

from rich.console import Console
from rich.theme import Theme

CYAN = "#20DDF5"
PURPLE = "#B13CFF"
SILVER = "#A7B0C0"
CHARCOAL = "#05070D"

FORGEX_THEME = Theme(
    {
        "forgex.brand": f"bold {CYAN}",
        "forgex.accent": f"bold {PURPLE}",
        "forgex.muted": SILVER,
        "forgex.success": "bold #54D68B",
        "forgex.warning": "bold #F6C85F",
        "forgex.error": "bold #FF6B7A",
        "forgex.prompt": f"bold {CYAN}",
    }
)


def create_console() -> Console:
    """Create a console using the shared FORGEX color palette."""
    return Console(theme=FORGEX_THEME, highlight=False)


__all__ = [
    "CYAN",
    "PURPLE",
    "SILVER",
    "CHARCOAL",
    "FORGEX_THEME",
    "create_console",
]
