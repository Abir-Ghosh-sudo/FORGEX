"""Environment and hardware diagnostics command for FORGEX."""

from __future__ import annotations

import shutil
import sys
from dataclasses import dataclass

import typer
from rich.console import Console
from rich.table import Table

from forgex.config import get_settings
from forgex.models.providers.ollama import OllamaProvider
from forgex.utils.system import get_hardware_info, get_system_info

console = Console()


@dataclass(frozen=True, slots=True)
class DiagnosticResult:
    name: str
    status: str
    details: str


def _check_python() -> DiagnosticResult:
    version = sys.version_info
    supported = version >= (3, 11)

    return DiagnosticResult(
        name="Python",
        status="PASS" if supported else "FAIL",
        details=f"{version.major}.{version.minor}.{version.micro}",
    )


def _check_ollama() -> DiagnosticResult:
    """Check the configured Ollama daemon and required model availability."""
    settings = get_settings().model
    configured_models = {
        str(name).strip()
        for name in (
            settings.model_name,
            settings.planner_model,
            settings.coder_model,
            settings.reviewer_model,
            settings.tester_model,
        )
        if name and str(name).strip()
    }
    ollama_is_expected = settings.provider == "ollama" or (
        settings.provider == "auto"
        and any(":" in model_name for model_name in configured_models)
    )

    provider = OllamaProvider(
        model_name=settings.model_name,
        base_url=settings.ollama_base_url,
    )
    if not provider.is_available():
        executable = shutil.which("ollama")
        details = (
            f"CLI found at {executable}, but daemon is unreachable at "
            f"{settings.ollama_base_url}. Start it with 'ollama serve'."
            if executable
            else f"Daemon is unreachable at {settings.ollama_base_url}."
        )
        return DiagnosticResult(
            name="Ollama",
            status="WARN" if ollama_is_expected else "INFO",
            details=details,
        )

    try:
        installed = set(OllamaProvider.list_local_models(settings.ollama_base_url))
    except Exception as exc:
        return DiagnosticResult(
            name="Ollama",
            status="WARN" if ollama_is_expected else "INFO",
            details=f"Daemon responds, but model inventory failed: {exc}",
        )

    missing = sorted(configured_models - installed)
    if missing:
        commands = " | ".join(f"forgex model pull {name}" for name in missing)
        return DiagnosticResult(
            name="Ollama",
            status="WARN" if ollama_is_expected else "INFO",
            details=f"Daemon reachable; missing configured models: {', '.join(missing)}. "
            f"Install with: {commands}",
        )

    return DiagnosticResult(
        name="Ollama",
        status="PASS",
        details=f"Daemon reachable; {len(configured_models)} configured model(s) installed.",
    )


def _check_native_engine() -> DiagnosticResult:
    try:
        from forgex.engine import is_native_available

        available = is_native_available()
    except Exception:
        available = False

    if available:
        return DiagnosticResult(
            name="Native Engine",
            status="PASS",
            details="C++ extension detected and operational",
        )

    return DiagnosticResult(
        name="Native Engine",
        status="INFO",
        details="C++ extension unavailable; Python fallback expected",
    )


def _check_git() -> DiagnosticResult:
    executable = shutil.which("git")

    if executable:
        return DiagnosticResult(
            name="Git",
            status="PASS",
            details=executable,
        )

    return DiagnosticResult(
        name="Git",
        status="WARN",
        details="Git executable not found in PATH",
    )


def collect_diagnostics() -> list[DiagnosticResult]:
    """Collect local environment diagnostics without modifying the system."""
    return [
        _check_python(),
        _check_ollama(),
        _check_native_engine(),
        _check_git(),
    ]


def doctor_command(
    verbose: bool = typer.Option(
        False,
        "--verbose",
        "-v",
        help="Show additional system and hardware information.",
    ),
) -> None:
    """Check whether the local environment is ready to run FORGEX."""
    try:
        system = get_system_info()
        hardware = get_hardware_info()
        results = collect_diagnostics()
    except Exception as exc:
        console.print(f"[red]Diagnostics failed:[/red] {exc}")
        raise typer.Exit(code=1) from exc

    console.print()
    console.print("[bold cyan]FORGEX System Diagnostics[/bold cyan]")
    console.print("[dim]Build Beyond Code.[/dim]")
    console.print()

    table = Table(title="Environment Checks", show_header=True)
    table.add_column("Component", style="cyan")
    table.add_column("Status")
    table.add_column("Details", overflow="fold")

    status_styles = {
        "PASS": "[green]PASS[/green]",
        "WARN": "[yellow]WARN[/yellow]",
        "FAIL": "[red]FAIL[/red]",
        "INFO": "[dim]INFO[/dim]",
    }

    for result in results:
        table.add_row(
            result.name,
            status_styles.get(result.status, result.status),
            result.details,
        )

    console.print(table)

    if verbose:
        console.print()
        console.print("[bold]System Information[/bold]")

        system_table = Table(show_header=False)
        system_table.add_column("Property", style="cyan")
        system_table.add_column("Value")

        system_table.add_row("Operating System", system.platform)
        system_table.add_row("Architecture", system.architecture)
        system_table.add_row("Processor", system.processor or "Unknown")
        system_table.add_row("CPU Cores", str(hardware.cpu_cores))
        system_table.add_row("Total RAM", f"{hardware.total_ram_gb:.2f} GB")
        system_table.add_row("Available RAM", f"{hardware.available_ram_gb:.2f} GB")
        system_table.add_row("GPU", hardware.gpu_name or "Not detected")

        console.print(system_table)

    failures = [item for item in results if item.status == "FAIL"]
    warnings = [item for item in results if item.status == "WARN"]

    console.print()

    if failures:
        console.print("[red]Some required checks failed.[/red]")
        raise typer.Exit(code=1)

    if warnings:
        console.print("[yellow]Diagnostics completed with warnings.[/yellow]")
    else:
        console.print("[green]Diagnostics completed.[/green]")
