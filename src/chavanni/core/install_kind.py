"""How this copy of Chavanni was installed, so the commands it shows are ones that work here."""

from __future__ import annotations

import os
import re
import shlex
import sys
from functools import cache
from pathlib import Path
from typing import Literal

from chavanni import __version__

InstallKind = Literal["docker", "source", "app"]
UpdateKind = Literal["docker", "source", "mac", "deb", "tar"]

GITHUB_URL = "https://github.com/shantanugoel/chavanni"
# desktop/linux/install.sh leaves this file beside the app; a .deb doesn't have it.
TAR_INSTALL_MARKER = ".chavanni-desktop-install"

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


def other_process_restore_error() -> str:
    """Why an in-app restore can't start, and the way past it for this kind of install."""
    kind = install_kind()
    if kind == "app":
        return (
            "Another program is using the database, most likely an AI app that runs Chavanni's MCP "
            "server on this computer. Close it, then restore again here."
        )
    if kind == "docker":
        return (
            "The scheduler container is using the database. In the folder that holds "
            "docker-compose.yml, run `docker compose stop scheduler`, restore again here, then run "
            "`docker compose start scheduler`. If that doesn't help, stop any `chavanni` command "
            "that is still running."
        )
    return (
        "Another Chavanni process, such as a separate scheduler or a `chavanni` command, is using "
        "the database. Stop it (the systemd scheduler with `systemctl --user stop "
        "chavanni-scheduler`), restore again here, then start it again."
    )


def restore_command(path: Path) -> str:
    quoted = shlex.quote(str(path))
    if install_kind() == "docker":
        return f"docker compose run --rm web chavanni restore {quoted}"
    return f"uv run chavanni restore {quoted}"


def update_kind() -> UpdateKind:
    """How this copy is updated: like install_kind, with the desktop packages told apart."""
    kind = install_kind()
    if kind != "app":
        return kind
    if sys.platform == "darwin":
        return "mac"
    return "tar" if (Path(sys.prefix).parent / TAR_INSTALL_MARKER).is_file() else "deb"


def update_download_url(version: str) -> str | None:
    """The file that updates this copy, or None where commands do it."""
    name = {
        "mac": f"Chavanni-{version}-macos-arm64.dmg",
        "deb": f"Chavanni-{version}-linux-x86_64.deb",
        "tar": f"Chavanni-{version}-linux-x86_64.tar.gz",
    }.get(update_kind())
    return f"{GITHUB_URL}/releases/download/v{version}/{name}" if name else None


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8").strip()
    except (OSError, ValueError):  # ValueError: not text, or a path that can't exist
        return ""


def _git_dir() -> Path:
    git = SOURCE_ROOT / ".git"
    # In a worktree, .git is a file that names the real folder.
    pointer = _read(git) if git.is_file() else ""
    return SOURCE_ROOT / pointer.removeprefix("gitdir:").strip() if pointer else git


def _source_commit() -> str | None:
    """The commit that a source install is on, read from its files so that git isn't needed."""
    git_dir = _git_dir()
    head = _read(git_dir / "HEAD")
    if head.startswith("ref:"):
        ref = head.removeprefix("ref:").strip()
        shared = git_dir / (_read(git_dir / "commondir") or ".")
        head = _read(shared / ref)
        if not head:
            packed = re.search(
                rf"^([0-9a-f]+) {re.escape(ref)}$", _read(shared / "packed-refs"), re.MULTILINE
            )
            head = packed.group(1) if packed else ""
    return head if re.fullmatch(r"[0-9a-f]{40,64}", head) else None


@cache
def build_version() -> str:
    """The version, with the commit for a source install: `0.5.0+1a2b3c4`.

    Kept from the first call, so a running server goes on naming the code that it started with.
    """
    commit = _source_commit() if install_kind() == "source" else None
    return f"{__version__}+{commit[:7]}" if commit else __version__


def _is_on_a_branch() -> bool:
    """Whether the source folder follows a branch, such as `main`, instead of a release."""
    head = _read(_git_dir() / "HEAD")
    return not head or head.startswith("ref:")


def update_commands(version: str) -> list[str]:
    """The commands that update this copy, or none where a download does it."""
    kind = update_kind()
    if kind == "docker":
        return ["docker compose pull", "docker compose up -d"]
    if kind == "source":
        get_code = ["git fetch", f"git checkout v{version}"]
        return [
            f"cd {shlex.quote(str(SOURCE_ROOT))}",
            *(["git pull --ff-only"] if _is_on_a_branch() else get_code),
            "uv sync --python 3.12",
            "pnpm --dir frontend install --frozen-lockfile && pnpm --dir frontend build",
        ]
    return []


def update_guide_url() -> str:
    section = {"docker": "update-docker", "source": "update-a-source-install"}.get(
        update_kind(), "update-the-mac-or-linux-app"
    )
    return f"{GITHUB_URL}/blob/main/docs/updating.md#{section}"
