from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path

from .config import BuildConfig, DEFAULT_BASE_PATH, load_config, save_config
from .runner import BuildError
from . import ui
from .system_check import run_system_check


def _ensure_symlink(link: Path, target: Path) -> None:
    """Create link -> target if it doesn't already exist."""
    if link.exists() or link.is_symlink():
        return
    if not target.exists():
        return  # source not cloned yet — skip silently
    link.symlink_to(target)


def _make_default_config() -> BuildConfig:
    return BuildConfig()


def _interactive_configure(saved: BuildConfig | None, check_result) -> tuple[BuildConfig, str]:
    """
    Walk the user through configuration prompts.
    Returns (config, mode_string).
    """
    # Xcode selection
    if len(check_result.xcode_versions) > 1:
        xcode_path = ui.prompt_xcode(check_result.xcode_versions)
    elif check_result.xcode_versions:
        xcode_path = str(check_result.xcode_versions[0].path)
    else:
        ui.show_error("No Xcode found — cannot continue.")
        sys.exit(1)

    # Offer to reuse saved settings
    if saved is not None:
        if ui.prompt_use_saved(saved):
            mode = ui.prompt_build_mode()
            config = BuildConfig(
                xcode_path=xcode_path,
                build_type=saved.build_type,
                install_prefix=saved.install_prefix,
                preset_name=saved.preset_name,
                base_path=saved.base_path,
                with_houdini=saved.with_houdini,
            )
            return config, mode

    mode = ui.prompt_build_mode()
    build_type = ui.prompt_build_type()
    preset = ui.prompt_preset()
    with_houdini = preset.endswith("houdini")

    default_prefix = str(DEFAULT_BASE_PATH / "installs" / "openmoonray")
    install_prefix = ui.prompt_install_prefix(default_prefix)

    config = BuildConfig(
        xcode_path=xcode_path,
        build_type=build_type,
        install_prefix=install_prefix,
        preset_name=preset,
        with_houdini=with_houdini,
    )
    return config, mode


def _run_build(config: BuildConfig, mode: str, clean_dep_build: bool = False) -> None:
    from .deps import build_deps, clean_deps, deps_are_built
    from .build import build_moonray, clean_moonray, configure_moonray, run_post_build_setup

    start = time.monotonic()

    # Create directory structure if needed
    for d in [config.deps_build_dir, config.build_dir, config.deps_install_dir, config.source_dir.parent]:
        d.mkdir(parents=True, exist_ok=True)

    # Create symlinks expected by CMake presets:
    #   base/openmoonray  -> source/openmoonray   (so ${sourceParentDir} == base)
    #   base/building     -> source/openmoonray/building  (for deps cmake)
    _ensure_symlink(config.cmake_source_dir, config.source_dir)
    _ensure_symlink(config.base / "building", config.source_dir / "building")

    did_moonray_build = False

    try:
        if mode == "clean":
            ui.show_phase("Clean")
            clean_moonray(config)
            if clean_dep_build:
                clean_deps(config)

        if mode == "quick":
            # Just rebuild MoonRay, no configure
            build_moonray(config)
            did_moonray_build = True

        elif mode == "deps":
            build_deps(config)

        elif mode == "moonray":
            configure_moonray(config)
            build_moonray(config)
            did_moonray_build = True

        else:
            # full or clean (after cleaning)
            if not deps_are_built(config):
                build_deps(config)
            else:
                ui.show_phase("Dependencies")
                ui.show_success("Dependencies already built — skipping. (Use 'Clean Build' to rebuild them.)")
            configure_moonray(config)
            build_moonray(config)
            did_moonray_build = True

        if did_moonray_build:
            run_post_build_setup(config)

    except BuildError as err:
        ui.show_build_error(err)
        ui.console.print(f"\n  Full log: [cyan]{config.log_file}[/cyan]")
        sys.exit(1)
    except KeyboardInterrupt:
        ui.console.print("\n[yellow]Build interrupted.[/yellow]")
        sys.exit(130)

    elapsed = time.monotonic() - start
    ui.show_completion(elapsed, config.install_prefix)


def _non_interactive(args: argparse.Namespace) -> None:
    saved = load_config()
    if saved is None:
        ui.show_error("No saved config found. Run moonbuild interactively first.")
        sys.exit(1)

    config = saved
    if args.xcode:
        config.xcode_path = args.xcode
    if args.build_type:
        config.build_type = args.build_type
    if args.prefix:
        config.install_prefix = args.prefix

    mode = args.mode or "full"
    ui.show_header()
    ui.console.print(f"[dim]Non-interactive mode: {mode}[/dim]\n")
    _run_build(config, mode)


def main() -> None:
    parser = argparse.ArgumentParser(
        prog="moonbuild",
        description="Interactive build tool for OpenMoonRay on macOS",
    )
    parser.add_argument(
        "--non-interactive", action="store_true",
        help="Use saved config without prompts (for CI/scripted use)"
    )
    parser.add_argument(
        "--mode", choices=["full", "quick", "moonray", "deps", "clean"],
        help="Build mode (non-interactive only)"
    )
    parser.add_argument("--xcode", metavar="PATH", help="Path to Xcode.app")
    parser.add_argument("--build-type", choices=["Release", "Debug", "RelWithDebInfo"])
    parser.add_argument("--prefix", metavar="PATH", help="Install prefix")
    args = parser.parse_args()

    if args.non_interactive:
        _non_interactive(args)
        return

    # --- Interactive flow ---
    if not sys.stdin.isatty():
        print("moonbuild requires an interactive terminal. Run it directly in Terminal or iTerm2.")
        print("For scripted use, try: moonbuild --non-interactive --mode <mode>")
        sys.exit(1)

    ui.show_header()

    # System check
    config_for_check = load_config() or _make_default_config()
    check_result = run_system_check(config_for_check)
    ui.show_system_check(check_result)

    if check_result.fatal_issues:
        ui.show_error("Please resolve the issues above before building.")
        sys.exit(1)

    for warning in check_result.warnings:
        ui.show_warning(warning)

    # Configure
    saved = load_config()
    config, mode = _interactive_configure(saved, check_result)

    # For clean mode, ask about deps too
    clean_dep_build = False
    if mode == "clean":
        clean_dep_build = ui.prompt_clean_deps()

    # Confirm
    if not ui.confirm_summary(config, mode):
        ui.console.print("[dim]Cancelled.[/dim]")
        sys.exit(0)

    save_config(config)

    _run_build(config, mode, clean_dep_build)
