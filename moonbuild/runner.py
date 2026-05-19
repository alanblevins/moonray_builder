from __future__ import annotations

import re
import subprocess
import threading
from collections import deque
from pathlib import Path
from typing import Callable, Optional

# Matches cmake progress like "[  3%]" or "[ 47%]"
_PROGRESS_RE = re.compile(r"\[\s*(\d+)%\]")
# Matches ExternalProject step lines like "Performing build step for 'boost'"
_EXT_PROJECT_RE = re.compile(r"for '([^']+)'")
# Matches ExternalProject phase: build, configure, install, download
_EXT_PHASE_RE = re.compile(r"Performing (\w+ step) for '([^']+)'")


class BuildError(Exception):
    def __init__(self, cmd: list[str], exit_code: int, tail: list[str]):
        self.cmd = cmd
        self.exit_code = exit_code
        self.tail = tail
        super().__init__(f"Command failed with exit code {exit_code}: {' '.join(cmd)}")


def parse_cmake_progress(line: str) -> Optional[int]:
    m = _PROGRESS_RE.search(line)
    return int(m.group(1)) if m else None


def parse_external_project_step(line: str) -> Optional[tuple[str, str]]:
    """Returns (phase, dep_name) e.g. ('build step', 'boost'), or None."""
    m = _EXT_PHASE_RE.search(line)
    if m:
        return m.group(1), m.group(2)
    return None


def stream_command(
    cmd: list[str],
    env: dict[str, str],
    cwd: Path,
    on_line: Optional[Callable[[str], None]] = None,
    log_file: Optional[Path] = None,
) -> int:
    """
    Run cmd, streaming combined stdout+stderr line-by-line.
    Calls on_line(line) for each line (stripped).
    Optionally tees all output to log_file.
    Returns the process exit code.
    """
    log_fh = None
    if log_file:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        log_fh = log_file.open("a", encoding="utf-8", errors="replace")
        log_fh.write(f"\n{'='*60}\n$ {' '.join(cmd)}\n{'='*60}\n")

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            env=env,
            cwd=str(cwd),
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )

        for raw_line in proc.stdout:
            line = raw_line.rstrip()
            if log_fh:
                log_fh.write(raw_line)
            if on_line:
                on_line(line)

        proc.wait()
        return proc.returncode
    finally:
        if log_fh:
            log_fh.close()


def run_checked(
    cmd: list[str],
    env: dict[str, str],
    cwd: Path,
    on_line: Optional[Callable[[str], None]] = None,
    log_file: Optional[Path] = None,
) -> None:
    """Like stream_command but raises BuildError on non-zero exit."""
    tail: deque[str] = deque(maxlen=30)

    def _on_line(line: str) -> None:
        tail.append(line)
        if on_line:
            on_line(line)

    exit_code = stream_command(cmd, env, cwd, on_line=_on_line, log_file=log_file)
    if exit_code != 0:
        raise BuildError(cmd, exit_code, list(tail))
