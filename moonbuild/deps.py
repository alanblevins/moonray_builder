from __future__ import annotations

import os
import shutil
from pathlib import Path

from .config import BuildConfig, get_cmake_env
from .runner import BuildError, parse_cmake_progress, parse_external_project_step, run_checked
from . import ui


def deps_are_built(config: BuildConfig) -> bool:
    return config.deps_marker.exists()


def clean_deps(config: BuildConfig) -> None:
    if config.deps_build_dir.exists():
        ui.console.print(f"  Removing [cyan]{config.deps_build_dir}[/cyan]...")
        shutil.rmtree(config.deps_build_dir)
    if config.deps_marker.exists():
        config.deps_marker.unlink()


def _create_patch_wrapper(build_dir: Path) -> Path:
    """
    Write a patch wrapper script that exits 0 when all hunks are already applied.

    ExternalProject always re-runs its UPDATE step on every cmake --build
    invocation, resetting the update stamp to "now". Any patch stamp we touch
    after a failure becomes stale again on the next attempt, causing an infinite
    retry loop. Shadowing the real patch binary via PATH is the only reliable
    fix that works across all six patched deps (Boost, OpenVDB, Log4CPlus,
    Embree, USD, Qt5) without modifying MoonRay source.

    The real patch path is resolved at wrapper-creation time and hardcoded into
    the script to avoid infinite recursion (our wrapper is also named 'patch').

    Returns the directory containing the wrapper (prepend to PATH).
    """
    real_patch = shutil.which("patch") or "/usr/bin/patch"

    wrapper_bin = build_dir / ".moonbuild-bin"
    wrapper_bin.mkdir(parents=True, exist_ok=True)
    wrapper = wrapper_bin / "patch"
    wrapper.write_text(f"""\
#!/bin/bash
# moonbuild patch wrapper — exits 0 when hunks are already applied.
# Calls the real patch binary directly to avoid infinite recursion.
output=$({real_patch} "$@" 2>&1)
exit_code=$?
printf '%s\\n' "$output"
if [ $exit_code -ne 0 ] && printf '%s\\n' "$output" | grep -q "Ignoring previously applied"; then
    exit 0
fi
exit $exit_code
""")
    wrapper.chmod(0o755)
    return wrapper_bin


def build_deps(config: BuildConfig) -> None:
    env = get_cmake_env(config)
    source = config.source_dir / "building" / "macOS"
    build_dir = config.deps_build_dir
    build_dir.mkdir(parents=True, exist_ok=True)
    config.build_dir.mkdir(parents=True, exist_ok=True)

    # Shadow the system patch binary so already-applied hunks don't abort the build
    wrapper_bin = _create_patch_wrapper(build_dir)
    env["PATH"] = f"{wrapper_bin}:{env.get('PATH', os.environ.get('PATH', ''))}"

    cpu_count = os.cpu_count() or 4

    # Phase 1: configure the deps project
    ui.show_phase("Dependencies — Configure")
    with ui.make_spinner() as progress:
        task = progress.add_task("cmake configure (deps)...", total=None)
        run_checked(
            ["cmake", "-S", str(source), "-B", str(build_dir)],
            env=env,
            cwd=build_dir,
            log_file=config.log_file,
        )
        progress.update(task, description="cmake configure (deps) — done")

    # Phase 2: build deps with live progress
    ui.show_phase("Dependencies — Build")
    ui.console.print(
        f"  Building ~25 dependencies with [cyan]-j{cpu_count}[/cyan]. "
        "This takes [bold]30–90 minutes[/bold] on first run.\n"
    )

    current_dep: list[str] = [""]

    with ui.make_progress() as progress:
        task = progress.add_task("Building deps...", total=100)

        def on_line(line: str) -> None:
            pct = parse_cmake_progress(line)
            if pct is not None:
                progress.update(task, completed=pct)

            step_info = parse_external_project_step(line)
            if step_info:
                phase, dep = step_info
                if dep != current_dep[0]:
                    current_dep[0] = dep
                    progress.update(task, description=f"[bold]{dep}[/bold] ({phase})")

        run_checked(
            ["cmake", "--build", str(build_dir), f"-j{cpu_count}"],
            env=env,
            cwd=build_dir,
            on_line=on_line,
            log_file=config.log_file,
        )
        progress.update(task, completed=100, description="Dependencies — complete")

    # Write success marker
    config.deps_marker.write_text("ok")
    ui.show_success("All dependencies built successfully.")
