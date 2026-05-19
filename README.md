# moonbuild

An interactive command-line tool for building [OpenMoonRay](https://github.com/dreamworksanimation/openmoonray) on macOS Apple Silicon.

MoonRay's build process involves compiling ~25 C++ dependencies from source before building the renderer itself — a process that requires precise environment setup and can take over an hour on a clean machine. `moonbuild` walks you through it step by step, handles Xcode selection, tracks progress, and saves your settings between runs.

## Requirements

- Apple Silicon Mac (arm64)
- macOS 14 (Sonoma) or later
- Xcode 15.4 or later (installed to `/Applications/`)
- CMake 3.23.1 or later
- Git with Git LFS
- Python 3.9 or later
- ~60 GB of free disk space

The OpenMoonRay source must already be cloned with submodules at `/Applications/MoonRay/source/openmoonray`. See the [macOS build documentation](https://github.com/dreamworksanimation/openmoonray/blob/release/building/macOS/macOS_build.md) for the initial checkout steps.

## Installation

```bash
git clone <this repo>
cd moonray_builder
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

## Usage

```bash
moonbuild
```

On first run, the tool will:

1. Check your system (Xcode, CMake, Git LFS, disk space, directory structure)
2. Let you select an Xcode version if multiple are installed
3. Prompt for build mode, build type, CMake preset, and install prefix
4. Show a summary and ask for confirmation
5. Build dependencies, then configure and build MoonRay

Settings are saved to `~/.moonbuild.json` so subsequent runs can skip the configuration prompts.

### Build modes

| Mode | What it does |
|------|-------------|
| **Full Build** | Build deps (if needed) → configure → build MoonRay |
| **Quick Rebuild** | `cmake --build` only — fastest iteration for code changes |
| **MoonRay Only** | Configure + build MoonRay, skip deps |
| **Dependencies Only** | Build the C++ dependency chain only |
| **Clean Build** | Remove existing build, then run a full build |

### Non-interactive mode

For scripted or CI use, `moonbuild` can run without prompts using the saved config:

```bash
moonbuild --non-interactive --mode quick
moonbuild --non-interactive --mode full --build-type Debug
```

## After a successful build

Source the setup script to configure your environment:

```bash
source /Applications/MoonRay/installs/openmoonray/scripts/setup.sh
```

Then launch the renderer:

```bash
moonray_gui -exec_mode xpu -info -in <scene.rdla>
```

The full build log is written to `/Applications/MoonRay/build/moonbuild.log`.
