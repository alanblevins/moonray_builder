from __future__ import annotations

from pathlib import Path
from typing import Optional

import questionary
from rich import box
from rich.columns import Columns
from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeElapsedColumn,
)
from rich.rule import Rule
from rich.table import Table
from rich.text import Text

from .config import BuildConfig, PRESET_HOUDINI, PRESET_STANDARD, VALID_BUILD_TYPES
from .system_check import SystemCheckResult, XcodeVersion
from . import __version__

console = Console()

MOONRAY_BLUE = "bright_blue"
MOONRAY_GOLD = "yellow"


def show_header() -> None:
    title = Text(justify="center")
    title.append("MoonRay Builder", style=f"bold {MOONRAY_BLUE}")
    title.append(f"  v{__version__}", style="dim")
    console.print(Panel(title, box=box.DOUBLE, border_style=MOONRAY_BLUE, padding=(0, 4)))
    console.print()


def show_system_check(result: SystemCheckResult) -> None:
    console.print(Rule("[bold]System Check[/bold]", style=MOONRAY_BLUE))
    table = Table(box=box.SIMPLE, show_header=False, padding=(0, 1))
    table.add_column("icon", width=2, no_wrap=True)
    table.add_column("item", style="bold", no_wrap=True)
    table.add_column("value")

    def _row(ok: bool | None, item: str, value: str) -> None:
        if ok is True:
            icon, style = "[green]✓[/green]", "green"
        elif ok is False:
            icon, style = "[red]✗[/red]", "red"
        else:
            icon, style = "[yellow]⚠[/yellow]", "yellow"
        table.add_row(icon, item, f"[{style}]{value}[/{style}]")

    # Platform
    _row(result.platform_ok, "Platform", result.platform_desc)

    # Xcode
    if result.xcode_versions:
        active = next((x for x in result.xcode_versions if x.is_active), result.xcode_versions[0])
        all_versions = ", ".join(x.version for x in result.xcode_versions)
        _row(True, "Xcode", f"v{active.version} ({len(result.xcode_versions)} found: {all_versions})")
    else:
        _row(False, "Xcode", "No Xcode installations found in /Applications")

    # CMake
    _row(result.cmake_ok, "CMake", result.cmake_version or "not found")

    # Git
    _row(result.git_ok, "Git", result.git_version or "not found")
    _row(result.git_lfs_ok if result.git_ok else False, "Git LFS", "installed" if result.git_lfs_ok else "not found")

    # Disk
    _row(result.disk_ok if result.disk_ok else None, "Disk space",
         f"{result.disk_free_gb:.1f} GB free" + ("" if result.disk_ok else " (60 GB recommended)"))

    # Directory structure
    if result.dirs_ok:
        _row(True, "Directories", "MoonRay directory structure present")
    else:
        missing_str = ", ".join(Path(d).name for d in result.missing_dirs)
        _row(None, "Directories", f"Missing: {missing_str} (will be created)")

    # Source + submodules
    if result.source_exists:
        _row(result.submodules_ok if result.submodules_ok else None, "Submodules", result.submodule_msg)
    else:
        _row(False, "Source", "openmoonray not found — clone it first")

    console.print(table)

    for fatal in result.fatal_issues:
        console.print(f"  [bold red]FATAL:[/bold red] {fatal}")

    console.print()


def prompt_xcode(versions: list[XcodeVersion]) -> str:
    choices = [
        questionary.Choice(title=str(v), value=str(v.path))
        for v in versions
    ]
    answer = questionary.select(
        "Select Xcode version to use:",
        choices=choices,
    ).ask()
    if answer is None:
        raise KeyboardInterrupt
    return answer


def prompt_build_mode() -> str:
    choices = [
        questionary.Choice("Full Build  — dependencies + MoonRay configure + build", value="full"),
        questionary.Choice("Quick Rebuild  — MoonRay build only (skip configure & deps)", value="quick"),
        questionary.Choice("MoonRay Only  — configure + build MoonRay, skip deps", value="moonray"),
        questionary.Choice("Dependencies Only  — build deps only", value="deps"),
        questionary.Choice("Clean Build  — remove existing build, then full build", value="clean"),
    ]
    answer = questionary.select("Select build mode:", choices=choices).ask()
    if answer is None:
        raise KeyboardInterrupt
    return answer


def prompt_build_type() -> str:
    choices = [questionary.Choice(t, value=t) for t in VALID_BUILD_TYPES]
    answer = questionary.select("Select build type:", choices=choices).ask()
    if answer is None:
        raise KeyboardInterrupt
    return answer


def prompt_preset() -> str:
    choices = [
        questionary.Choice("Standard  — standalone MoonRay build", value=PRESET_STANDARD),
        questionary.Choice("Houdini  — MoonRay with Houdini integration", value=PRESET_HOUDINI),
    ]
    answer = questionary.select("Select CMake preset:", choices=choices).ask()
    if answer is None:
        raise KeyboardInterrupt
    return answer


def prompt_install_prefix(default: str) -> str:
    answer = questionary.text(
        "Install prefix:",
        default=default,
    ).ask()
    if answer is None:
        raise KeyboardInterrupt
    return answer.strip()


def prompt_use_saved(config: BuildConfig) -> bool:
    summary = (
        f"Xcode {Path(config.xcode_path).name}  |  "
        f"{config.preset_name}  |  "
        f"{config.build_type}  |  "
        f"{config.install_prefix}"
    )
    answer = questionary.confirm(
        f"Reuse saved settings? ({summary})",
        default=True,
    ).ask()
    if answer is None:
        raise KeyboardInterrupt
    return answer


def prompt_clean_deps() -> bool:
    answer = questionary.confirm(
        "Also clean dependency build (takes much longer to rebuild)?",
        default=False,
    ).ask()
    if answer is None:
        raise KeyboardInterrupt
    return answer


def confirm_summary(config: BuildConfig, mode: str) -> bool:
    console.print()
    console.print(Rule("[bold]Build Summary[/bold]", style=MOONRAY_BLUE))
    table = Table(box=box.SIMPLE, show_header=False, padding=(0, 2))
    table.add_column("key", style="bold dim", no_wrap=True)
    table.add_column("value", style="cyan")

    table.add_row("Mode", mode)
    table.add_row("Preset", config.preset_name)
    table.add_row("Build type", config.build_type)
    table.add_row("Xcode", f"{config.xcode_path}")
    table.add_row("Install prefix", config.install_prefix)
    table.add_row("Deps build dir", str(config.deps_build_dir))
    table.add_row("MoonRay build dir", str(config.build_dir))
    table.add_row("Log file", str(config.log_file))
    console.print(table)
    console.print()

    answer = questionary.confirm("Proceed with build?", default=True).ask()
    if answer is None:
        raise KeyboardInterrupt
    return answer


def show_phase(name: str) -> None:
    console.print()
    console.print(Rule(f"[bold {MOONRAY_GOLD}]{name}[/bold {MOONRAY_GOLD}]", style=MOONRAY_GOLD))


def show_success(message: str) -> None:
    console.print(f"\n[bold green]✓[/bold green] {message}")


def show_warning(message: str) -> None:
    console.print(f"[bold yellow]⚠[/bold yellow]  {message}")


def show_error(message: str) -> None:
    console.print(f"[bold red]✗[/bold red]  {message}")


def show_build_error(err: "BuildError") -> None:  # noqa: F821 — forward ref string
    from .runner import BuildError
    console.print()
    lines = "\n".join(err.tail[-20:]) if err.tail else "(no output)"
    console.print(Panel(
        f"[dim]$ {' '.join(err.cmd)}[/dim]\n\n{lines}",
        title=f"[bold red]Build Failed (exit {err.exit_code})[/bold red]",
        border_style="red",
        padding=(1, 2),
    ))


def make_progress() -> Progress:
    return Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(bar_width=40),
        TaskProgressColumn(),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    )


def make_spinner() -> Progress:
    return Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        TimeElapsedColumn(),
        console=console,
        transient=False,
    )


def show_completion(elapsed_seconds: float, install_prefix: str) -> None:
    minutes, seconds = divmod(int(elapsed_seconds), 60)
    hours, minutes = divmod(minutes, 60)
    if hours:
        time_str = f"{hours}h {minutes}m {seconds}s"
    else:
        time_str = f"{minutes}m {seconds}s"

    content = (
        f"[bold green]Build complete[/bold green] in [cyan]{time_str}[/cyan]\n\n"
        f"Install prefix: [cyan]{install_prefix}[/cyan]\n\n"
        f"To set up your environment, run:\n"
        f"  [dim]source {install_prefix}/scripts/setup.sh[/dim]\n\n"
        f"To launch the GUI renderer:\n"
        f"  [dim]moonray_gui -exec_mode xpu -info -in <scene.rdla>[/dim]"
    )
    console.print()
    console.print(Panel(content, border_style="green", padding=(1, 2)))
