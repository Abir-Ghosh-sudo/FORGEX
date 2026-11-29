"""Interactive terminal chat for FORGEX."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path

import typer
from rich.prompt import Confirm, Prompt
from rich.status import Status

from forgex.cli.formatting import render_task_result
from forgex.cli.ui.panels import (
    render_assistant,
    render_error,
    render_help,
    render_workspace,
)
from forgex.cli.ui.theme import CYAN, create_console
from forgex.cli.welcome import show_welcome
from forgex.context.rag import WorkspaceRAG
from forgex.core import ForgexApplication
from forgex.core.exceptions import ForgexError

console = create_console()


def _approve_terminal_request(request, decision) -> bool:
    """Ask the operator before running a policy-flagged command."""
    from rich.panel import Panel

    command = " ".join(request.argv)
    console.print(
        Panel(
            f"[bold]{command}[/bold]\n\n[dim]{decision.reason}\nRisk: {decision.risk_level}[/dim]",
            title="Terminal approval required",
            border_style="yellow",
        )
    )
    return Confirm.ask("Allow this command for this run?", default=False, console=console)


def _approve_file_action(operation: str, target: str) -> bool:
    """Ask the operator before an agent changes a workspace file."""
    from rich.panel import Panel

    console.print(
        Panel(
            f"[bold]{operation.upper()}[/bold]  {target}",
            title="File change approval required",
            border_style="yellow",
        )
    )
    return Confirm.ask("Allow this file change for this run?", default=False, console=console)


EXIT_COMMANDS = {"/exit", "/quit", "/q"}
HELP_COMMANDS = {"/help", "/h", "/?"}
CLEAR_COMMANDS = {"/clear", "/cls"}

# Positive action phrases, rather than broad keywords such as "code" or "fix".
# This keeps explanatory questions (for example, "How do I fix this?") in chat.
_CODING_ACTION = re.compile(
    r"(?:"
    r"^(?:please\s+)?(?:build|create|implement|write|fix|debug|refactor|edit|modify|"
    r"change|update|add|remove|delete|install|configure|optimi[sz]e|test|run)\b|"
    r"\b(?:can you|could you|please|i want you to|i need you to)\s+"
    r"(?:build|create|implement|write|fix|debug|refactor|edit|modify|change|update|"
    r"add|remove|delete|install|configure|optimi[sz]e|test|run)\b|"
    r"\b(?:make|generate)\s+(?:me\s+)?(?:a\s+)?(?:website|web app|app|api|project|"
    r"script|file|component|feature)\b|"
    r"\b(?:run tests|run the test suite|test this project)\b|"
    r"\b(?:thik kor|thik kore de|thik kore dao|fix kore de|fix kore dao|"
    r"banai de|baniye de|banao|toiri kor|likhe de|likhe dao|update kor|"
    r"add kor|remove kor|delete kor|debug kor|refactor kor|push kor|push kore de)\b"
    r")",
    re.IGNORECASE,
)
_EXPLANATORY_QUESTION = re.compile(
    r"^(?:how\b|what\b|why\b|when\b|where\b|who\b|which\b|explain\b|"
    r"describe\b|tell me\b|ki\b|kivabe\b|keno\b|kokhon\b|"
    r"how do i\b|how can i\b|what is\b|what are\b|why does\b|"
    r"why is\b|i want to know\b)",
    re.IGNORECASE,
)


def _is_coding_request(message: str) -> bool:
    """Route explicit implementation commands to the coding workflow."""
    text = message.strip()
    if not text or text.startswith("/"):
        return False
    if _EXPLANATORY_QUESTION.search(text):
        return False
    return bool(_CODING_ACTION.search(text))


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
    """Answer a non-coding chat turn with optional workspace-grounded context."""
    model = application.model_manager
    if model is None:
        raise RuntimeError("No model is configured. Run 'forgex model status' to check setup.")

    repository_context = ""
    workspace = getattr(application, "workspace", None)
    if workspace is not None:
        try:
            rag = getattr(application, "_workspace_rag", None)
            if rag is None:
                rag = WorkspaceRAG(workspace)
                application._workspace_rag = rag
            chunks = [
                chunk
                for chunk in rag.retrieve(message, top_k=4)
                if chunk.score is not None and chunk.score >= 0.12
            ]
            if chunks:
                repository_context = (
                    "\n\nRepository evidence (partial retrieval; "
                    "do not assume this represents the whole project):\n"
                    + "\n\n".join(f"[Source: {chunk.source}]\n{chunk.text}" for chunk in chunks)
                )
        except Exception:
            # General conversation must remain available if repository retrieval fails.
            repository_context = ""

    system_prompt = (
        "You are FORGEX, a reliable AI assistant and coding companion. "
        "Answer the latest user message directly, accurately, and naturally. "
        "Match the user's language, including Bengali or Banglish. "
        "Use clear steps and concrete examples when helpful. "
        "Never invent facts, APIs, file contents, command results, or completed actions. "
        "When repository evidence is supplied, use it for project-specific claims and "
        "mention source paths when useful; do not treat partial retrieval as a full audit. "
        "If evidence is insufficient, state what is unknown and ask one focused question. "
        "For general knowledge, distinguish established facts from assumptions. "
        "Do not claim to run commands, tests, or modify files unless tools did so. "
        "Avoid generic filler and answer the exact question."
    )
    if repository_context:
        system_prompt += repository_context

    messages = [
        {"role": "system", "content": system_prompt},
        *history[-10:],
        {"role": "user", "content": message},
    ]
    # Small local models are slow at long generations, but a 400-token hard
    # limit truncates useful explanations and code-oriented answers. Respect
    # the user's configured budget while keeping interactive chat bounded.
    model_settings = getattr(model, "settings", None)
    configured_output_tokens = getattr(model_settings, "max_output_tokens", 768)
    try:
        output_tokens = min(768, max(256, int(configured_output_tokens)))
    except (TypeError, ValueError):
        output_tokens = 768

    generate = getattr(model, "generate_async", None)
    generation_options = {"temperature": 0.2, "max_output_tokens": output_tokens}
    if callable(generate):
        response = await generate(messages, **generation_options)
    else:
        response = await asyncio.to_thread(model.generate, messages, **generation_options)
    answer = _response_text(response)
    if not answer:
        raise RuntimeError("The model returned an empty response.")
    history.extend(
        [
            {"role": "user", "content": message},
            {"role": "assistant", "content": answer},
        ]
    )
    del history[:-20]
    return answer


def _show_welcome(workspace: Path) -> None:
    """Display the branded startup screen and workspace details."""
    show_welcome(console)
    render_workspace(console, workspace)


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
        conversation_history: list[dict[str, str]] = []

        while True:
            try:
                instruction = Prompt.ask(
                    f"\n[{CYAN}]❯ forgex[/{CYAN}]",
                    console=console,
                ).strip()
            except (EOFError, KeyboardInterrupt):
                console.print("\n[dim]Session interrupted. Goodbye.[/dim]")
                break

            if not instruction:
                continue

            command = instruction.lower().strip()
            if command in EXIT_COMMANDS:
                console.print("[dim]Goodbye. Keep building.[/dim]")
                break
            if command in HELP_COMMANDS:
                render_help(console)
                continue
            if command in CLEAR_COMMANDS:
                conversation_history.clear()
                console.clear()
                console.print("[dim]Conversation history cleared.[/dim]")
                continue

            try:
                if not _is_coding_request(instruction):
                    with Status(
                        f"[{CYAN}]Thinking...[/{CYAN}]",
                        console=console,
                        spinner="dots",
                    ):
                        answer = await _answer_conversation(
                            application, conversation_history, instruction
                        )
                    render_assistant(console, answer)
                    continue

                with Status(
                    f"[{CYAN}]Planning and working...[/{CYAN}]",
                    console=console,
                    spinner="dots",
                ):
                    task = await application.task_manager.create_task(instruction)
                    result = await application.execute_task(task)
                cached_rag = getattr(application, "_workspace_rag", None)
                if cached_rag is not None:
                    cached_rag.refresh()
                render_task_result(console, result)

            except ForgexError as exc:
                render_error(console, str(exc), title="FORGEX")
            except Exception as exc:
                render_error(
                    console,
                    f"{type(exc).__name__}: {exc}",
                    title="UNEXPECTED ERROR",
                )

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
        render_error(console, str(exc), title="INITIALIZATION FAILED")
        raise typer.Exit(code=1) from exc
    except typer.BadParameter:
        raise
    except Exception as exc:
        render_error(
            console,
            f"{type(exc).__name__}: {exc}",
            title="UNABLE TO START",
        )
        raise typer.Exit(code=1) from exc
