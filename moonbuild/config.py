from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Optional

DEFAULT_BASE_PATH = Path("/Applications/MoonRay")
SOURCE_DIR = DEFAULT_BASE_PATH / "source" / "openmoonray"
CONFIG_FILE = Path.home() / ".moonbuild.json"

VALID_BUILD_TYPES = ["Release", "Debug", "RelWithDebInfo"]
PRESET_STANDARD = "macos-release"
PRESET_HOUDINI = "macos-houdini-release"


@dataclass
class BuildConfig:
    xcode_path: str = "/Applications/Xcode.app"
    build_type: str = "Release"
    install_prefix: str = str(DEFAULT_BASE_PATH / "installs" / "openmoonray")
    preset_name: str = PRESET_STANDARD
    base_path: str = str(DEFAULT_BASE_PATH)
    with_houdini: bool = False

    @property
    def base(self) -> Path:
        return Path(self.base_path)

    @property
    def deps_build_dir(self) -> Path:
        return self.base / "build-deps"

    @property
    def deps_install_dir(self) -> Path:
        return self.base / "installs"

    @property
    def build_dir(self) -> Path:
        return self.base / "build"

    @property
    def source_dir(self) -> Path:
        """Real checkout location — used for source existence checks."""
        return self.base / "source" / "openmoonray"

    @property
    def cmake_source_dir(self) -> Path:
        """Symlink location used as cwd when running cmake presets.
        CMake resolves ${sourceParentDir} from this path, so it must be
        the symlink at base/openmoonray (not the real source/openmoonray path),
        so that ${sourceParentDir} == base (i.e. /Applications/MoonRay)."""
        return self.base / "openmoonray"

    @property
    def deps_marker(self) -> Path:
        return self.deps_build_dir / ".deps_complete"

    @property
    def log_file(self) -> Path:
        return self.build_dir / "moonbuild.log"


def save_config(config: BuildConfig) -> None:
    data = asdict(config)
    CONFIG_FILE.write_text(json.dumps(data, indent=2))


def load_config() -> Optional[BuildConfig]:
    if not CONFIG_FILE.exists():
        return None
    try:
        data = json.loads(CONFIG_FILE.read_text())
        return BuildConfig(**{k: v for k, v in data.items() if k in BuildConfig.__dataclass_fields__})
    except Exception:
        return None


def get_cmake_env(config: BuildConfig) -> dict[str, str]:
    env = os.environ.copy()
    deps_root = str(config.deps_install_dir)
    build_dir = str(config.build_dir)

    env["DEVELOPER_DIR"] = config.xcode_path
    env["DEPS_ROOT"] = deps_root
    env["BUILD_DIR"] = build_dir

    # Match variable names expected by CMakeMacOSPresets.json
    env["Boost_ROOT"] = deps_root
    env["Log4cplus_ROOT"] = deps_root
    env["LUA_DIR"] = deps_root
    env["OpenVDB_ROOT"] = deps_root
    env["Random123_ROOT"] = deps_root
    env["ZLIB_ROOT"] = deps_root
    env["PXR_USD_LOCATION"] = deps_root

    # ISPC binary path
    ispc_bin = Path(deps_root) / "bin" / "ispc"
    if ispc_bin.exists():
        env["ISPC"] = str(ispc_bin)

    # Suppress Homebrew interference (as done in OMR_Platform.cmake)
    env["CMAKE_IGNORE_PATH"] = "/opt/homebrew"

    return env
