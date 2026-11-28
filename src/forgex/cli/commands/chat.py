"""Interactive terminal chat for FORGEX."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console
from rich.panel import Panel
from rich.prompt import Confirm, Prompt
from rich.status import Status

from forgex.cli.formatting import render_task_result
from forgex.cli.welcome import show_welcome
from forgex.core import ForgexApplication
from forgex.core.exceptions import ForgexError

console = Console()


def _approve_terminal_request(request, decision) -> bool:
    """Ask the operator before running a policy-flagged command."""
    command = " ".join(request.argv)
    console.print(
        Panel(
            f"[bold]{command}[/bold]\n\n[dim]{decision.reason}\nRisk: {decision.risk_level}[/dim]",
            title="Terminal approval required",
            border_style="yellow",
        )
    )
    return Confirm.ask("Allow this command for this run?", default=False)


def _approve_file_action(operation: str, target: str) -> bool:
    """Ask the operator before an agent changes a workspace file."""
    console.print(
        Panel(
            f"[bold]{operation.upper()}[/bold]  {target}",
            title="File change approval required",
            border_style="yellow",
        )
    )
    return Confirm.ask("Allow this file change for this run?", default=False)


EXIT_COMMANDS = {"/exit", "/quit", "/q"}
HELP_COMMANDS = {"/help", "/h"}
CLEAR_COMMANDS = {"/clear"}


def _show_welcome(workspace: Path) -> None:
    """Display the branded startup screen and workspace details."""
    show_welcome(console)
    console.print(
        Panel(
            f"[bold]Workspace:[/bold] {workspace}\n\n"
            "[green]/help[/green]  Show available commands\n"
            "[green]/clear[/green] Clear terminal screen\n"
            "[green]/exit[/green]  End the session",
            title="FORGEX Session",
            border_style="#20DDF5",
        )
    )


def _show_help() -> None:
    """Display interactive command help."""
    console.print(
        Panel(
            "[bold]Available commands[/bold]\n\n"
            "[cyan]/help[/cyan]   Show this help message\n"
            "[cyan]/clear[/cyan]  Clear the terminal\n"
            "[cyan]/exit[/cyan]   Exit the session\n\n"
            "[dim]Any other input is treated as a coding task.[/dim]",
            title="Help",
            border_style="#B13CFF",
        )
    )


async def _interactive_session(workspace: Path) -> None:
    """Run a persistent FORGEX application session."""
    application = ForgexApplication(
        workspace=workspace,
        approval_handler=_approve_terminal_request,
        file_approval_handler=_approve_file_action,
    )

    try:
        await application.start()
        _show_welcome(workspace)

        while True:
            try:
                instruction = Prompt.ask("\n[bold #20DDF5]forgex[/bold #20DDF5]").strip()

            except (EOFError, KeyboardInterrupt):
                console.print("\n[yellow]Ending session...[/yellow]")
                break

            if not instruction:
                continue

            command = instruction.lower()

            if command in EXIT_COMMANDS:
                console.print("[dim]Goodbye![/dim]")
                break

            if command in HELP_COMMANDS:
                _show_help()
                continue

            if command in CLEAR_COMMANDS:
                console.clear()
                continue

            console.print()

            try:
                with Status(
                    "[#20DDF5]FORGEX is working...[/#20DDF5]",
                    console=console,
                    spinner="dots",
                ):
                    task = await application.task_manager.create_task(instruction)
                    result = await application.execute_task(task)

                console.print(
                    Panel(
                        "[bold #20DDF5]Task execution finished.[/bold #20DDF5]",
                        title="[bold #B13CFF]FORGEX[/bold #B13CFF]",
                        border_style="#20DDF5",
                    )
                )

                render_task_result(console, result)

            except ForgexError as exc:
                console.print(f"[red]FORGEX error:[/red] {exc}")

            except Exception as exc:
                console.print(f"[red]Task failed:[/red] {type(exc).__name__}: {exc}")

    finally:
        await application.shutdown()


def chat_command(
    workspace: Path = typer.Option(
        Path.cwd(),
        "--workspace",
        "-w",
        help="Project directory for this session.",
        exists=True,
        file_okay=False,
        dir_okay=True,
        readable=True,
        resolve_path=True,
    ),
) -> None:
    """Start an interactive FORGEX coding session."""
    try:
        workspace = workspace.expanduser().resolve(strict=True)

        if not workspace.is_dir():
            raise typer.BadParameter("Workspace must be a directory.")

        asyncio.run(_interactive_session(workspace))

    except KeyboardInterrupt:
        console.print("\n[yellow]Session interrupted.[/yellow]")
        raise typer.Exit(code=130) from None

    except ForgexError as exc:
        console.print(f"[red]FORGEX initialization failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    except typer.BadParameter:
        raise

    except Exception as exc:
        console.print(f"[red]Unable to start chat:[/red] {type(exc).__name__}: {exc}")
        raise typer.Exit(code=1) from exc
