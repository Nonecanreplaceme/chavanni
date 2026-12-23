"""How this copy of Chavanni was installed, so the commands it shows are ones that work here."""

from __future__ import annotations

import os
import shlex
import sys
from pathlib import Path
from typing import Literal

InstallKind = Literal["docker", "source", "app"]

SOURCE_ROOT = Path(__file__).resolve().parents[3]


def is_in_docker() -> bool:
    if os.environ.get("CHAVANNI_IN_DOCKER", "").strip().lower() in ("1", "true", "yes"):
        return True
    try:
        return Path("/.dockerenv").exists()
    except OSError:
        return False


def install_kind() -> InstallKind:
    """"app" is the Mac or Linux app, which has no `chavanni` command."""
    if is_in_docker():
        return "docker"
    return "source" if (SOURCE_ROOT / "pyproject.toml").is_file() else "app"


def stdio_mcp_argv() -> list[str]:
    """The command a local AI client runs to start Chavanni's MCP server."""
    kind = install_kind()
    if kind == "docker":
        # A container can't know which host folder holds its docker-compose.yml.
        folder = "/path/to/chavanni"
        compose = ["docker", "compose", "--project-directory", folder]
        return [*compose, "exec", "-T", "web", "chavanni", "mcp"]
    if kind == "source":
        return ["uv", "run", "--directory", str(SOURCE_ROOT), "chavanni", "mcp"]
    return [sys.executable, "-I", "-B", "-m", "chavanni", "mcp"]


def restore_command(path: Path) -> str:
    quoted = shlex.quote(str(path))
    if install_kind() == "docker":
        return f"docker compose run --rm web chavanni restore {quoted}"
    return f"uv run chavanni restore {quoted}"
