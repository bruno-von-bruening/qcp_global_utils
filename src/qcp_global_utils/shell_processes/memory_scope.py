"""Run a command with an optional memory cap shared by its process tree."""

import re
import subprocess
from typing import Optional, Sequence, Union


def validate_memory_limit(value: Union[str, int]) -> str:
    """Normalize positive byte counts and systemd binary sizes such as '8g'."""
    limit = str(value)
    if re.fullmatch(r"[1-9][0-9]*[kKmMgGtT]?", limit) is None:
        raise ValueError("use a positive byte count or a size such as 8G")
    return limit.upper()


def run_in_memory_scope(
    argv: Sequence[str], memory_limit: Optional[Union[str, int]] = None
) -> subprocess.CompletedProcess:
    """Run argv with inherited cwd, environment and stdio, raising on failure.

    A limit requires a systemd user manager with the memory controller enabled.
    With no limit, the supplied command runs directly.
    """
    if isinstance(argv, (str, bytes)) or not argv:
        raise ValueError("supply a nonempty sequence of command arguments")
    if memory_limit is not None:
        limit = validate_memory_limit(memory_limit)
        argv = [
            "systemd-run", "--user", "--scope", "--expand-environment=no",
            f"--property=MemoryMax={limit}", "--", *argv,
        ]
    return subprocess.run(argv, check=True)
