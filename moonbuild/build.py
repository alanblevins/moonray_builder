from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .config import BuildConfig, get_cmake_env
from .runner import BuildError, parse_cmake_progress, run_checked
from . import ui


def clean_moonray(config: BuildConfig) -> None:
    # binaryDir is base/build (not a per-preset subdir)
    if config.build_dir.exists():
        ui.console.print(f"  Removing [cyan]{config.build_dir}[/cyan]...")
        shutil.rmtree(config.build_dir)


def configure_moonray(config: BuildConfig) -> None:
    """
    Run cmake configure directly — no --preset.

    CMake resolves symlinks when computing ${sourceDir}, so ${sourceParentDir}
    ends up pointing at source/ rather than the MoonRay root, making every
    preset-defined path wrong. Driving cmake directly lets our environment
    variables (set correctly in get_cmake_env) reach the build system
    without being overridden by preset expansion.
    """
    env = get_cmake_env(config)
    config.build_dir.mkdir(parents=True, exist_ok=True)

    deps_root = str(config.deps_install_dir)
    prefix_path = deps_root

    cmd = [
        "cmake",
        "-G", "Xcode",
        "-S", str(config.source_dir),
        "-B", str(config.build_dir),
        f"-DCMAKE_BUILD_TYPE={config.build_type}",
        f"-DCMAKE_INSTALL_PREFIX={config.install_prefix}",
        f"-DCMAKE_PREFIX_PATH={prefix_path}",
    ]

    # Point cmake at Xcode's Python 3.9 — MoonRay's Boost.Python was
    # built against it, and PyEval_CallMethod was removed in Python 3.13.
    xcode_python = (
        Path(config.xcode_path)
        / "Contents/Developer/Library/Frameworks"
        / "Python3.framework/Versions/3.9/bin/python3.9"
    )
    if xcode_python.exists():
        cmd.append(f"-DPython3_EXECUTABLE={xcode_python}")
    else:
        ui.show_warning(f"Xcode Python 3.9 not found at {xcode_python} — cmake may pick up the wrong Python")

    if config.with_houdini:
        cmd += ["-DMOONRAY_USE_HOUDINI=TRUE"]

    ui.show_phase("MoonRay — Configure")
    with ui.make_spinner() as progress:
        task = progress.add_task("cmake configure...", total=None)
        run_checked(cmd, env=env, cwd=config.source_dir, log_file=config.log_file)
        progress.update(task, description="cmake configure — done")

    ui.show_success("MoonRay configured.")


def build_moonray(config: BuildConfig) -> None:
    env = get_cmake_env(config)
    cpu_count = os.cpu_count() or 4

    # Xcode generator requires --config; pass -jobs via the -- separator
    cmd = [
        "cmake",
        "--build", str(config.build_dir),
        "--config", config.build_type,
        "--target", "install",
        "--", f"-jobs", str(cpu_count),
    ]

    ui.show_phase("MoonRay — Build")

    with ui.make_progress() as progress:
        task = progress.add_task("Building MoonRay...", total=100)

        def on_line(line: str) -> None:
            pct = parse_cmake_progress(line)
            if pct is not None:
                progress.update(task, completed=pct)
            if "Building CXX object" in line or "Linking CXX" in line:
                parts = line.rsplit("/", 1)
                short = parts[-1] if len(parts) > 1 else line
                progress.update(task, description=f"[dim]{short[:60]}[/dim]")

        run_checked(cmd, env=env, cwd=config.source_dir, on_line=on_line, log_file=config.log_file)
        progress.update(task, completed=100, description="MoonRay build — complete")

    ui.show_success("MoonRay built and installed.")


def run_post_build_setup(config: BuildConfig) -> None:
    """Generate shader JSON descriptions if not already present, and print env instructions."""
    install = Path(config.install_prefix)
    shader_json = install / "shader_json"
    rdl2_exporter = install / "bin" / "rdl2_json_exporter"

    if not shader_json.exists() and rdl2_exporter.exists():
        ui.show_phase("Post-Build Setup")
        ui.console.print("  Generating shader JSON descriptions...")
        env = get_cmake_env(config)
        env["RDL2_DSO_PATH"] = str(install / "rdl2dso")
        shader_json.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(
                [str(rdl2_exporter), "-o", str(shader_json)],
                env=env, cwd=str(install), check=True, timeout=120,
            )
            ui.show_success("Shader JSON generated.")
        except Exception as e:
            ui.show_warning(f"Shader JSON generation failed (non-fatal): {e}")

    install_script = install / "scripts" / "setup.sh"
    ui.console.print()
    ui.console.print("[bold]Environment setup:[/bold]")
    if install_script.exists():
        ui.console.print(f"  [dim]source {install_script}[/dim]")
    else:
        ui.console.print(f"  [dim]export PATH=\"{install}/bin:$PATH\"[/dim]")
        ui.console.print(f"  [dim]export RDL2_DSO_PATH=\"{install}/rdl2dso\"[/dim]")
        ui.console.print(f"  [dim]export PXR_PLUGINPATH_NAME=\"{install}/plugin/pxr\"[/dim]")
