from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

from .config import BuildConfig, get_cmake_env
from .runner import BuildError, parse_cmake_progress, parse_external_project_step, run_checked
from . import ui

# Max retries for auto-fixing already-applied patches (one per patched dep:
# Boost, OpenVDB, Log4CPlus, Embree, USD, Qt5)
_MAX_PATCH_RETRIES = 6

# Matches the make error line that names the patch stamp file, e.g.:
#   make[2]: *** [Boost-prefix/src/Boost-stamp/Boost-patch] Error 1
_PATCH_STAMP_RE = re.compile(r"\[([^\]]+/[^\]]*-stamp/[^\]]*-patch)\]")


def deps_are_built(config: BuildConfig) -> bool:
    return config.deps_marker.exists()


def clean_deps(config: BuildConfig) -> None:
    if config.deps_build_dir.exists():
        ui.console.print(f"  Removing [cyan]{config.deps_build_dir}[/cyan]...")
        shutil.rmtree(config.deps_build_dir)
    if config.deps_marker.exists():
        config.deps_marker.unlink()


def _fix_already_applied_patch(tail: list[str], deps_build_dir: Path) -> bool:
    """
    If cmake failed because a patch was already applied to the source, touch
    the patch (and update) stamp files so cmake skips those steps on retry.
    Returns True if a fix was applied, False if this isn't an already-applied error.
    """
    full_output = "\n".join(tail)
    if "Ignoring previously applied" not in full_output:
        return False

    for line in tail:
        m = _PATCH_STAMP_RE.search(line)
        if m:
            stamp_rel = m.group(1)          # e.g. Boost-prefix/src/Boost-stamp/Boost-patch
            patch_stamp = deps_build_dir / stamp_rel
            patch_stamp.parent.mkdir(parents=True, exist_ok=True)
            patch_stamp.touch()

            # Also touch the update stamp; without it cmake re-triggers patch anyway
            update_stamp = patch_stamp.parent / patch_stamp.name.replace("-patch", "-update")
            if not update_stamp.exists():
                update_stamp.touch()

            dep_name = patch_stamp.stem.replace("-patch", "")
            ui.show_warning(
                f"{dep_name} source is already patched — stamping step as complete and retrying."
            )
            return True

    return False


def build_deps(config: BuildConfig) -> None:
    env = get_cmake_env(config)
    source = config.source_dir / "building" / "macOS"
    build_dir = config.deps_build_dir
    build_dir.mkdir(parents=True, exist_ok=True)
    config.build_dir.mkdir(parents=True, exist_ok=True)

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

    # Phase 2: build deps with progress parsing, auto-retrying on already-applied patches
    ui.show_phase("Dependencies — Build")
    ui.console.print(
        f"  Building ~25 dependencies with [cyan]-j{cpu_count}[/cyan]. "
        "This takes [bold]30–90 minutes[/bold] on first run.\n"
    )

    current_dep: list[str] = [""]
    build_cmd = ["cmake", "--build", str(build_dir), f"-j{cpu_count}"]

    for attempt in range(_MAX_PATCH_RETRIES + 1):
        try:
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

                run_checked(build_cmd, env=env, cwd=build_dir, on_line=on_line, log_file=config.log_file)
                progress.update(task, completed=100, description="Dependencies — complete")

            break  # success

        except BuildError as err:
            if attempt < _MAX_PATCH_RETRIES and _fix_already_applied_patch(err.tail, build_dir):
                continue  # retry with stamp fixed
            raise  # real failure or retries exhausted

    # Write success marker
    config.deps_marker.write_text("ok")
    ui.show_success("All dependencies built successfully.")
