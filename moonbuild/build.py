from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

from .config import BuildConfig, get_cmake_env
from .runner import BuildError, parse_cmake_progress, run_checked
from . import ui


def clean_moonray(config: BuildConfig) -> None:
    # CMake presets put their build trees inside the build_dir
    preset_build = config.build_dir / config.preset_name
    if preset_build.exists():
        ui.console.print(f"  Removing [cyan]{preset_build}[/cyan]...")
        shutil.rmtree(preset_build)
    else:
        # Fallback: remove the whole build dir if preset subdir not found
        if config.build_dir.exists():
            ui.console.print(f"  Removing [cyan]{config.build_dir}[/cyan]...")
            shutil.rmtree(config.build_dir)


def configure_moonray(config: BuildConfig) -> None:
    env = get_cmake_env(config)
    config.build_dir.mkdir(parents=True, exist_ok=True)

    ui.show_phase("MoonRay — Configure")
    with ui.make_spinner() as progress:
        task = progress.add_task(
            f"cmake --preset [bold]{config.preset_name}[/bold]...", total=None
        )
        run_checked(
            ["cmake", "--preset", config.preset_name],
            env=env,
            cwd=config.source_dir,
            log_file=config.log_file,
        )
        progress.update(task, description="cmake configure — done")

    ui.show_success("MoonRay configured.")


def build_moonray(config: BuildConfig) -> None:
    env = get_cmake_env(config)
    cpu_count = os.cpu_count() or 4

    ui.show_phase("MoonRay — Build")

    with ui.make_progress() as progress:
        task = progress.add_task("Building MoonRay...", total=100)

        def on_line(line: str) -> None:
            pct = parse_cmake_progress(line)
            if pct is not None:
                progress.update(task, completed=pct)
            # Surface target names for context
            if "Building CXX object" in line or "Linking CXX" in line:
                # Extract short filename from long path
                parts = line.rsplit("/", 1)
                short = parts[-1] if len(parts) > 1 else line
                progress.update(task, description=f"[dim]{short[:60]}[/dim]")

        run_checked(
            ["cmake", "--build", "--preset", config.preset_name, "--target", "install"],
            env=env,
            cwd=config.source_dir,
            on_line=on_line,
            log_file=config.log_file,
        )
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
        rdl2_dso = install / "rdl2dso"
        env["RDL2_DSO_PATH"] = str(rdl2_dso)
        shader_json.mkdir(parents=True, exist_ok=True)
        try:
            subprocess.run(
                [str(rdl2_exporter), "-o", str(shader_json)],
                env=env,
                cwd=str(install),
                check=True,
                timeout=120,
            )
            ui.show_success("Shader JSON generated.")
        except Exception as e:
            ui.show_warning(f"Shader JSON generation failed (non-fatal): {e}")

    # Print environment setup instructions
    setup_script = install / "scripts" / "setup.sh"
    ui.console.print()
    ui.console.print("[bold]Environment setup:[/bold]")
    if setup_script.exists():
        ui.console.print(f"  [dim]source {setup_script}[/dim]")
    else:
        ui.console.print(f"  [dim]export PATH=\"{install}/bin:$PATH\"[/dim]")
        ui.console.print(f"  [dim]export RDL2_DSO_PATH=\"{install}/rdl2dso\"[/dim]")
        ui.console.print(f"  [dim]export PXR_PLUGINPATH_NAME=\"{install}/plugin/pxr\"[/dim]")
