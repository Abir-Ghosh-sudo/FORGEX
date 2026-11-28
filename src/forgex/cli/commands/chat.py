"""Interactive terminal chat for FORGEX."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import typer
from rich.console import Console
from rich.markdown import Markdown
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

_CODING_INTENT = re.compile(
    r"\b("
    r"build|create|implement|write code|code|fix|debug|refactor|"
    r"edit|modify|change|update|add feature|remove|delete|"
    r"install|configure|run tests|test suite|optimi[sz]e|"
    r"generate file|make a (?:website|app|api|project|script)"
    r")\b",
    re.IGNORECASE,
)


def _is_coding_request(message: str) -> bool:
    """Separate coding tasks from ordinary questions and conversation."""
    text = message.strip()
    if not text:
        return False
    if text.startswith(("/", "?", "what ", "why ", "how ", "when ", "where ")):
        return bool(_CODING_INTENT.search(text))
    return bool(_CODING_INTENT.search(text))


def _response_text(response) -> str:
    """Extract plain assistant text from supported model response types."""
    if isinstance(response, str):
        return response.strip()
    text_value = getattr(response, "text", None)
    if isinstance(text_value, str):
        return text_value.strip()
    content = getattr(response, "content", None)
    if isinstance(content, str):
        return content.strip()
    if isinstance(response, dict):
        for key in ("text", "content", "output"):
            value = response.get(key)
            if isinstance(value, str):
                return value.strip()
    return str(response).strip()


async def _answer_conversation(application, history, message: str) -> str:
    """Answer a non-coding chat turn without invoking the coding-agent graph."""
    model = application.model_manager
    if model is None:
        raise RuntimeError("No model is configured. Run 'forgex model status' to check setup.")
    messages = [
        {
            "role": "system",
            "content": (
                "You are FORGEX, a helpful AI assistant. Answer the user's latest "
                "message directly and naturally. Match the user's language. "
                "Do not invent actions, files, commands, test results, or repository "
                "changes. If the user asks for an explanation, explain it; do not "
                "start a coding workflow unless they clearly request code changes. "
                "Be concise, accurate, and say when you are uncertain."
            ),
        },
        *history[-10:],
        {"role": "user", "content": message},
    ]
    generate = getattr(model, "generate_async", None)
    if callable(generate):
        response = await generate(messages, temperature=0.3, max_output_tokens=700)
    else:
        response = await asyncio.to_thread(
            model.generate, messages, temperature=0.3, max_output_tokens=700
        )
    answer = _response_text(response)
    if not answer:
        raise RuntimeError("The model returned an empty response.")
    history.extend(
        [
            {"role": "user", "content": message},
            {"role": "assistant", "content": answer},
        ]
    )
    return answer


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
        conversation_history = []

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
                if not _is_coding_request(instruction):
                    with Status(
                        "[#20DDF5]FORGEX is thinking...[/#20DDF5]",
                        console=console,
                        spinner="dots",
                    ):
                        answer = await _answer_conversation(
                            application, conversation_history, instruction
                        )
                    console.print(
                        Panel(
                            Markdown(answer),
                            title="[bold #B13CFF]FORGEX[/bold #B13CFF]",
                            border_style="#20DDF5",
                        )
                    )
                    continue

                with Status(
                    "[#20DDF5]FORGEX is working on your code...[/#20DDF5]",
                    console=console,
                    spinner="dots",
                ):
                    task = await application.task_manager.create_task(instruction)
                    result = await application.execute_task(task)

                render_task_result(console, result)

            except ForgexError as exc:
                console.print(f"[red]FORGEX error:[/red] {exc}")

            except Exception as exc:
                console.print(f"[red]FORGEX error:[/red] {type(exc).__name__}: {exc}")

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
