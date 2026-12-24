"""Issue #321: the web app says that a newer version is out, and how to update this copy."""

from __future__ import annotations

import importlib.util
import os
import socket
import sys
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from chavanni import __version__
from chavanni.core import install_kind, updates
from chavanni.core.config import Config
from chavanni.core.data_mode import write_active_mode
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.web.app import create_app
from chavanni.web.auth import create_session, session_cookie_name
from chavanni.web.runtime_state import (
    RuntimeRecord,
    WebProcessLock,
    read_runtime_record,
    write_runtime_record,
)

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.delenv("CHAVANNI_NO_UPDATE_CHECK", raising=False)
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    return cfg


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """GitHub's latest release is 99.0.0. Returns the requests made to it."""
    calls: list[str] = []

    def get(url: str, **_kwargs: object) -> httpx.Response:
        calls.append(url)
        return httpx.Response(
            200, request=httpx.Request("GET", url), json={"tag_name": "v99.0.0"}
        )

    monkeypatch.setattr(updates.httpx, "get", get)
    return calls


def _finish(checker: updates.BackgroundUpdateCheck) -> None:
    assert checker._thread is not None
    checker._thread.join(5)


def test_the_page_never_waits_for_github(cfg: Config, github: list[str]) -> None:
    app = create_app(cfg)
    conn = connect_rw(cfg.db_path)
    session = create_session(conn, scope="full")
    conn.close()
    client = TestClient(app, base_url="https://localhost")
    assert client.get("/api/update").status_code == 401

    client.cookies.set(session_cookie_name(cfg), session.session_id)
    first = client.get("/api/update").json()
    assert first["update"] is None
    assert first["checking"] is True

    _finish(app.state.update_check)
    second = client.get("/api/update").json()
    assert second["checking"] is False
    assert second["update"]["version"] == "99.0.0"
    assert second["update"]["release_url"].endswith("/releases/tag/v99.0.0")
    assert len(github) == 1


def test_a_failed_check_is_not_repeated_on_every_page(
    cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []

    def offline(url: str, **_kwargs: object) -> httpx.Response:
        calls.append(url)
        raise httpx.ConnectError("offline")

    monkeypatch.setattr(updates.httpx, "get", offline)
    checker = updates.BackgroundUpdateCheck()
    assert checker.latest_known(cfg) == (None, True)
    _finish(checker)
    assert checker.latest_known(cfg) == (None, False)
    assert len(calls) == 1


def test_no_request_when_turned_off_or_in_sample_mode(
    cfg: Config, github: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    checker = updates.BackgroundUpdateCheck()
    monkeypatch.setenv("CHAVANNI_NO_UPDATE_CHECK", "1")
    assert checker.latest_known(cfg) == (None, False)
    monkeypatch.delenv("CHAVANNI_NO_UPDATE_CHECK")
    write_active_mode(cfg, "sample")
    assert checker.latest_known(cfg) == (None, False)
    assert checker._thread is None
    assert github == []


def _as_app(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, platform: str) -> Path:
    prefix = tmp_path / "chavanni"
    (prefix / "python").mkdir(parents=True)
    monkeypatch.setattr(install_kind, "install_kind", lambda: "app")
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.setattr(sys, "prefix", str(prefix / "python"))
    return prefix


def test_each_desktop_package_gets_its_own_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    spec = importlib.util.spec_from_file_location(
        "release_notes", ROOT / "scripts" / "release_notes.py"
    )
    assert spec is not None and spec.loader is not None
    release_notes = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(release_notes)
    names = release_notes.asset_names("9.8.7")

    def check(kind: str) -> None:
        assert install_kind.update_kind() == kind
        url = install_kind.update_download_url("9.8.7")
        assert url == f"{install_kind.GITHUB_URL}/releases/download/v9.8.7/{names[kind]}"
        assert install_kind.update_commands("9.8.7") == []

    prefix = _as_app(monkeypatch, tmp_path, "darwin")
    check("mac")
    monkeypatch.setattr(sys, "platform", "linux")
    check("deb")
    (prefix / install_kind.TAR_INSTALL_MARKER).touch()
    check("tar")
    install_script = (ROOT / "desktop" / "linux" / "install.sh").read_text(encoding="utf-8")
    assert f'MARKER_FILE="{install_kind.TAR_INSTALL_MARKER}"' in install_script


@pytest.mark.parametrize(
    ("kind", "git_head", "expected", "not_expected"),
    [
        ("docker", None, "docker compose pull", "git"),
        ("source", "ref: refs/heads/main\n", "git pull --ff-only", "git checkout"),
        ("source", "0123456789abcdef0123456789abcdef01234567\n", "git checkout v9.8.7", "git pull"),
    ],
    ids=["docker", "main", "release"],
)
def test_docker_and_source_get_commands(
    kind: str,
    git_head: str | None,
    expected: str,
    not_expected: str,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(install_kind, "install_kind", lambda: kind)
    monkeypatch.setattr(install_kind, "SOURCE_ROOT", tmp_path)
    if git_head:
        (tmp_path / ".git").mkdir()
        (tmp_path / ".git" / "HEAD").write_text(git_head, encoding="utf-8")
    commands = install_kind.update_commands("9.8.7")
    assert expected in commands
    assert not any(command.startswith(not_expected) for command in commands)
    assert install_kind.update_download_url("9.8.7") is None
    guide = (ROOT / "docs" / "updating.md").read_text(encoding="utf-8")
    anchor = install_kind.update_guide_url().partition("#")[2]
    headings = [
        line[3:].lower().replace(" ", "-") for line in guide.splitlines() if line.startswith("## ")
    ]
    assert anchor in headings


@pytest.mark.parametrize("runtime_port", [9321, None], ids=["web", "start"])
def test_a_started_server_records_its_version(cfg: Config, runtime_port: int | None) -> None:
    lock = WebProcessLock.acquire(cfg)
    assert lock is not None
    now = datetime.now(UTC).isoformat()
    write_runtime_record(
        cfg,
        RuntimeRecord(
            mode="web",
            status="starting",
            pid=os.getpid(),
            host="localhost",
            port=9321,
            hostname=socket.gethostname(),
            started_at=now,
            updated_at=now,
            instance_id="this-one",
            version=install_kind.build_version(),
        ),
    )
    app = create_app(cfg, held_web_lock=lock, instance_id="this-one", runtime_port=runtime_port)
    try:
        with TestClient(app, base_url="https://localhost"):
            record = read_runtime_record(cfg)
    finally:
        lock.release()
    assert record is not None
    assert record.status == "ready"
    assert record.version == install_kind.build_version()


COMMIT = "1a2b3c4d5e6f70819283a4b5c6d7e8f901234567"


@pytest.mark.parametrize("layout", ["release", "branch", "packed", "worktree"])
def test_a_source_install_names_its_commit(
    layout: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    git = tmp_path / ".git"
    files = {
        "release": {git / "HEAD": COMMIT},
        "branch": {git / "HEAD": "ref: refs/heads/main", git / "refs/heads/main": COMMIT},
        "packed": {
            git / "HEAD": "ref: refs/heads/main",
            git / "packed-refs": f"# pack-refs with: peeled\n{COMMIT} refs/heads/main",
        },
        "worktree": {
            git: f"gitdir: {tmp_path / 'repo/worktrees/one'}",
            tmp_path / "repo/worktrees/one/HEAD": "ref: refs/heads/fix",
            tmp_path / "repo/worktrees/one/commondir": "../..",
            tmp_path / "repo/refs/heads/fix": COMMIT,
        },
    }[layout]
    for path, text in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text + "\n", encoding="utf-8")
    monkeypatch.setattr(install_kind, "SOURCE_ROOT", tmp_path)
    monkeypatch.setattr(install_kind, "install_kind", lambda: "source")
    version = install_kind.build_version.__wrapped__
    assert version() == f"{__version__}+1a2b3c4"
    monkeypatch.setattr(install_kind, "install_kind", lambda: "app")
    assert version() == __version__
