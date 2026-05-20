# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

The tool requires an interactive terminal — it will refuse to run if stdin is not a TTY. There are no tests.

## Running

```bash
moonbuild                                          # interactive
moonbuild --non-interactive --mode <mode>          # scripted, uses ~/.moonbuild.json
```

Modes: `full`, `quick`, `moonray`, `deps`, `clean`.

## Architecture

`main.py` orchestrates the interactive flow: system check → Xcode selection → build mode prompt → confirm → build. `BuildConfig` (a dataclass in `config.py`) is the single source of truth for all paths, persisted to `~/.moonbuild.json` between runs.

The build has two completely separate cmake phases:

**Deps phase** (`deps.py`): Runs `cmake -S openmoonray/building/macOS -B build-deps` then `cmake --build build-deps`. This compiles ~25 C++ libraries via `ExternalProject`. Completion is tracked by a marker file at `build-deps/.deps_complete`. On subsequent runs, this phase is skipped if the marker exists.

**MoonRay phase** (`build.py`): Runs cmake directly (not via `--preset`) because CMake resolves symlinks when computing `${sourceDir}`, which breaks all preset-defined paths. All dependency roots are set explicitly as environment variables via `get_cmake_env()` and as `-D` flags on the cmake command line.

## Non-obvious constraints

**Do not use `cmake --preset`** for the MoonRay configure/build. The openmoonray source lives at `base/source/openmoonray`; CMake resolves that real path so `${sourceParentDir}` becomes `base/source/` instead of `base/`, making every preset env var (DEPS_ROOT, Boost_ROOT, PXR_USD_LOCATION, etc.) expand to the wrong directory.

**Python must be locked to Xcode's Python 3.9.** MoonRay's Boost.Python and USD were built against it. `PyEval_CallMethod` was removed in Python 3.13, so compiling against Homebrew or venv Python (3.14) breaks the scene_rdl2 bindings. `configure_moonray()` pins all three cmake Python components (executable, include dir, library) with `:FILEPATH`/`:PATH` typed flags and sets `Python3_FIND_STRATEGY=LOCATION`. `get_cmake_env()` unsets `VIRTUAL_ENV` and `PYTHONHOME`. CMakeCache.txt is deleted before each configure to prevent stale cached Python paths from winning.

**The patch wrapper** (`deps._create_patch_wrapper`): ExternalProject re-runs its UPDATE step on every `cmake --build`, resetting the update stamp. If a dep's source is already patched from a prior build, `patch -N` exits 1 and halts the build. The fix is a `patch` wrapper script placed earlier in PATH that exits 0 when it detects "Ignoring previously applied". The wrapper hardcodes the real `/usr/bin/patch` path to prevent infinite recursion.

## Key files

| File | Responsibility |
|------|---------------|
| `config.py` | `BuildConfig` dataclass, all path derivations, `get_cmake_env()` |
| `build.py` | `configure_moonray`, `build_moonray`, Python 3.9 pinning logic |
| `deps.py` | Dep build, patch wrapper, `deps_are_built` marker check |
| `runner.py` | `stream_command`, `run_checked`, cmake progress line parsers |
| `ui.py` | All Rich/questionary output — nothing in other modules prints directly |
| `system_check.py` | Xcode discovery (reads `Info.plist`), cmake/git/disk/submodule checks |
