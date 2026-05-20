from __future__ import annotations

import plistlib
import re
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from .config import BuildConfig, DEFAULT_BASE_PATH


@dataclass
class XcodeVersion:
    path: Path
    version: str
    is_active: bool = False

    def __str__(self) -> str:
        active = " (active)" if self.is_active else ""
        return f"Xcode {self.version}{active} — {self.path}"


@dataclass
class SystemCheckResult:
    xcode_versions: list[XcodeVersion] = field(default_factory=list)
    cmake_version: Optional[str] = None
    cmake_ok: bool = False
    git_version: Optional[str] = None
    git_ok: bool = False
    git_lfs_ok: bool = False
    platform_ok: bool = False
    platform_desc: str = ""
    disk_free_gb: float = 0.0
    disk_ok: bool = False
    dirs_ok: bool = False
    missing_dirs: list[str] = field(default_factory=list)
    submodules_ok: bool = False
    submodule_msg: str = ""
    source_exists: bool = False

    @property
    def fatal_issues(self) -> list[str]:
        issues = []
        if not self.xcode_versions:
            issues.append("No Xcode installations found")
        if not self.cmake_ok:
            issues.append(f"CMake >= 3.23.1 required (found: {self.cmake_version or 'none'})")
        if not self.git_ok:
            issues.append("Git not found")
        if not self.platform_ok:
            issues.append(self.platform_desc)
        return issues

    @property
    def warnings(self) -> list[str]:
        warns = []
        if not self.git_lfs_ok:
            warns.append("Git LFS not found — submodule large files may be missing")
        if not self.disk_ok:
            warns.append(f"Low disk space: {self.disk_free_gb:.1f} GB free (60 GB recommended)")
        return warns


def find_xcode_versions() -> list[XcodeVersion]:
    active_path = _get_active_xcode_path()
    versions = []

    for app in Path("/Applications").glob("Xcode*.app"):
        plist_path = app / "Contents" / "Info.plist"
        if not plist_path.exists():
            continue
        try:
            with plist_path.open("rb") as f:
                info = plistlib.load(f)
            version = info.get("CFBundleShortVersionString", "unknown")
            is_active = active_path is not None and app.resolve() == active_path.resolve()
            versions.append(XcodeVersion(path=app, version=version, is_active=is_active))
        except Exception:
            continue

    versions.sort(key=lambda x: x.version, reverse=True)
    return versions


def _get_active_xcode_path() -> Optional[Path]:
    try:
        result = subprocess.run(
            ["xcode-select", "-p"],
            capture_output=True, text=True, timeout=5
        )
        if result.returncode == 0:
            # xcode-select -p returns e.g. /Applications/Xcode.app/Contents/Developer
            dev_path = Path(result.stdout.strip())
            return dev_path.parent.parent  # strip /Contents/Developer
    except Exception:
        pass
    return None


def check_cmake_version() -> tuple[Optional[str], bool]:
    cmake = shutil.which("cmake")
    if not cmake:
        return None, False
    try:
        result = subprocess.run(
            ["cmake", "--version"], capture_output=True, text=True, timeout=5
        )
        match = re.search(r"cmake version (\d+\.\d+\.\d+)", result.stdout)
        if not match:
            return None, False
        version_str = match.group(1)
        parts = [int(x) for x in version_str.split(".")]
        required = [3, 23, 1]
        ok = parts >= required
        return version_str, ok
    except Exception:
        return None, False


def check_git() -> tuple[Optional[str], bool, bool]:
    git = shutil.which("git")
    if not git:
        return None, False, False
    try:
        result = subprocess.run(
            ["git", "--version"], capture_output=True, text=True, timeout=5
        )
        match = re.search(r"git version (\S+)", result.stdout)
        version = match.group(1) if match else "unknown"

        lfs_result = subprocess.run(
            ["git", "lfs", "version"], capture_output=True, text=True, timeout=5
        )
        lfs_ok = lfs_result.returncode == 0

        return version, True, lfs_ok
    except Exception:
        return None, False, False


def check_platform() -> tuple[str, bool]:
    import platform
    import struct
    system = platform.system()
    if system != "Darwin":
        return f"macOS required (found {system})", False
    machine = platform.machine()
    if machine != "arm64":
        return f"Apple Silicon (arm64) required (found {machine})", False
    mac_ver = platform.mac_ver()[0]
    return f"macOS {mac_ver} ({machine})", True


def check_disk_space(path: Path, min_gb: float = 60.0) -> tuple[float, bool]:
    try:
        stat = shutil.disk_usage(path if path.exists() else path.parent)
        free_gb = stat.free / (1024 ** 3)
        return free_gb, free_gb >= min_gb
    except Exception:
        return 0.0, False


def check_directory_structure(config: BuildConfig) -> tuple[bool, list[str]]:
    # build/ and the symlinks (openmoonray, building) are created automatically.
    # Only flag directories the user must create manually.
    required = [
        config.base / "installs",
        config.base / "build-deps",
        config.base / "source",
    ]
    missing = [str(d) for d in required if not d.exists()]
    return len(missing) == 0, missing


def check_submodules(source_dir: Path) -> tuple[bool, str]:
    if not source_dir.exists():
        return False, "Source directory not found"
    try:
        result = subprocess.run(
            ["git", "submodule", "status"],
            capture_output=True, text=True, timeout=10,
            cwd=str(source_dir)
        )
        if result.returncode != 0:
            return False, "git submodule status failed"
        uninitialized = [
            line for line in result.stdout.splitlines()
            if line.startswith("-")
        ]
        if uninitialized:
            count = len(uninitialized)
            return False, f"{count} uninitialized submodule(s) — run: git submodule update --init --recursive"
        return True, "All submodules initialized"
    except Exception as e:
        return False, str(e)


def run_system_check(config: BuildConfig) -> SystemCheckResult:
    result = SystemCheckResult()

    result.xcode_versions = find_xcode_versions()
    result.cmake_version, result.cmake_ok = check_cmake_version()
    result.git_version, result.git_ok, result.git_lfs_ok = check_git()
    result.platform_desc, result.platform_ok = check_platform()
    result.disk_free_gb, result.disk_ok = check_disk_space(config.base)
    result.dirs_ok, result.missing_dirs = check_directory_structure(config)
    result.source_exists = config.source_dir.exists()
    if result.source_exists:
        result.submodules_ok, result.submodule_msg = check_submodules(config.source_dir)
    else:
        result.submodule_msg = "Source directory not found"

    return result
