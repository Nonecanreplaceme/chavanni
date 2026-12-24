"""Issue #277: what a Docker or separately scheduled install tells its owner."""

from __future__ import annotations

import logging
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.cli.main import main as cli_main
from chavanni.core import backup_folders
from chavanni.core.backup_folders import (
    SecondBackupError,
    configure_second_backup_folder,
    marker_problem,
)
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.core.diagnostics import build_diagnostics_text, scheduler_log_path
from chavanni.core.jobs import JOBS, JobAlreadyRunning, run_job
from chavanni.core.log_redaction import uvicorn_log_config
from chavanni.core.scheduler import run_scheduler_loop, start_startup_sync
from chavanni.web.app import create_app
from chavanni.web.auth import (
    SIGNIN_LINK_INSTANCE,
    create_session,
    issue_start_signin_code,
    session_cookie_name,
)
from chavanni.web.runtime_state import RuntimeRecord, write_runtime_record

BASE = "https://localhost"


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(tmp_path / "cfg"))
    cfg = Config.load()
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    return cfg


def _redeem(client: TestClient, code: str) -> int:
    return client.post(
        "/api/auth/sign-in-link", json={"code": code}, headers={"Origin": BASE}
    ).status_code


def test_second_folder_inside_the_container_is_refused(
    cfg: Config, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    folder = tmp_path / "second"
    folder.mkdir()
    devices = {Path("/"): 1, folder: 1, cfg.data_dir: 2}
    monkeypatch.setattr(backup_folders, "_device", lambda path: devices[path])

    # A folder saved by an older version, and one on the system disk of a normal computer.
    monkeypatch.setenv("CHAVANNI_IN_DOCKER", "0")
    configure_second_backup_folder(cfg, str(folder), confirm=True)
    assert marker_problem(folder, cfg) is None

    monkeypatch.setenv("CHAVANNI_IN_DOCKER", "1")
    problem = marker_problem(folder, cfg)
    assert problem is not None
    assert "docker-compose.override.yml" in problem
    with pytest.raises(SecondBackupError, match="only inside the container"):
        configure_second_backup_folder(cfg, str(folder), confirm=True)

    devices[folder] = 3  # a mounted drive
    assert marker_problem(folder, cfg) is None


@pytest.mark.skipif(os.geteuid() == 0, reason="root can write anywhere")
def test_unwritable_data_folder_in_docker_names_the_setting(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    data = tmp_path / "data"
    data.mkdir()
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(data))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(tmp_path / "cfg"))
    monkeypatch.setenv("CHAVANNI_IN_DOCKER", "1")
    data.chmod(0o500)
    try:
        with pytest.raises(SystemExit):
            cli_main(["scheduler"])
    finally:
        data.chmod(0o700)
    err = capsys.readouterr().err
    assert str(data) in err
    assert "CHAVANNI_UID" in err
    assert len(err.strip().splitlines()) == 1


@pytest.mark.parametrize(
    ("origin", "published", "expected"),
    [
        ("https://money.home.test", "", "https://money.home.test"),
        ("http://localhost:9000", "9000", "http://localhost:9000"),
        ("https://chavanni.home.example.com", "", "http://localhost:8765"),  # the placeholder
    ],
)
def test_sign_in_link_opens_the_app_once(
    cfg: Config,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    origin: str,
    published: str,
    expected: str,
) -> None:
    monkeypatch.setenv("CHAVANNI_ORIGIN", origin)
    monkeypatch.setenv("CHAVANNI_PUBLISHED_PORT", published)
    cli_main(["auth", "create-session"])
    link = capsys.readouterr().out.strip().splitlines()[-1]
    url, code = link.split("/#sign-in=")
    assert url == expected

    with TestClient(create_app(cfg), base_url=BASE) as client:
        assert _redeem(client, code) == 200
        assert client.get("/api/auth/status").json()["scope"] == "full"
        client.cookies.clear()
        assert _redeem(client, code) == 403
        assert client.get("/api/auth/status").json()["authenticated"] is False


def test_sign_in_link_expires_and_is_not_the_desktop_app_code(cfg: Config) -> None:
    conn = connect_rw(cfg.db_path)
    try:
        expired = issue_start_signin_code(
            conn, SIGNIN_LINK_INSTANCE, ttl=timedelta(seconds=-1)
        )
        other = issue_start_signin_code(conn, "a-running-desktop-app")
    finally:
        conn.close()
    with TestClient(create_app(cfg), base_url=BASE) as client:
        assert _redeem(client, expired) == 403
        assert _redeem(client, other) == 403


@pytest.mark.parametrize(
    ("mode", "host", "port", "seconds_ago", "expected"),
    [
        ("web", "100.64.0.7", 9000, 5, "http://100.64.0.7:9000"),
        ("start", "127.0.0.1", 8770, 5, "http://chavanni.localhost:8770"),
        ("start", "127.0.0.1", 1, 3600, "http://localhost:8765"),  # killed an hour ago
    ],
)
def test_sign_in_link_uses_the_running_server(
    cfg: Config,
    capsys: pytest.CaptureFixture[str],
    mode: str,
    host: str,
    port: int,
    seconds_ago: int,
    expected: str,
) -> None:
    seen = (datetime.now(UTC) - timedelta(seconds=seconds_ago)).isoformat()
    write_runtime_record(
        cfg,
        RuntimeRecord(
            mode=mode, status="ready", pid=1, host=host, port=port, hostname="made-up-host",
            started_at=seen, updated_at=seen, instance_id="made-up",
        ),
    )
    cli_main(["auth", "create-session"])
    out = capsys.readouterr()
    assert out.out.strip().splitlines()[-1].startswith(f"{expected}/#sign-in=")
    assert ("isn't running" in out.err) is (seconds_ago > 60)


def test_wrong_codes_and_other_sites_do_not_stop_the_owner(cfg: Config) -> None:
    conn = connect_rw(cfg.db_path)
    try:
        code = issue_start_signin_code(conn, SIGNIN_LINK_INSTANCE)
    finally:
        conn.close()
    with TestClient(create_app(cfg), base_url=BASE) as client:
        assert {_redeem(client, f"chvs_guess{n}") for n in range(8)} == {403, 429}
        other_site = client.post(
            "/api/auth/sign-in-link", json={"code": code}, headers={"Origin": "https://evil.test"}
        )
        assert other_site.status_code == 403
        assert _redeem(client, code) == 200


def test_create_session_id_still_works_for_scripts(
    cfg: Config, capsys: pytest.CaptureFixture[str]
) -> None:
    cli_main(["auth", "create-session", "--id"])
    session_id = capsys.readouterr().out.strip().splitlines()[-1]
    with TestClient(create_app(cfg), base_url=BASE) as client:
        client.cookies.set(session_cookie_name(cfg), session_id)
        assert client.get("/api/auth/status").json()["scope"] == "full"


@pytest.mark.parametrize("bound", ["0.0.0.0", "::"])
def test_startup_line_shows_the_address_to_open(bound: str) -> None:
    config = uvicorn_log_config(startup_url="https://money.home.test")["filters"]
    spec = config["chavanni_localhost_startup"]
    from chavanni.core.log_redaction import _LocalhostStartupFilter

    shape = "%s://[%s]:%d" if ":" in bound else "%s://%s:%d"
    record = logging.LogRecord(
        "uvicorn.error", logging.INFO, "", 0, f"Uvicorn running on {shape} (Press CTRL+C to quit)",
        ("http", bound, 8765), None,
    )
    _LocalhostStartupFilter(host=spec["host"], url=spec["url"]).filter(record)
    assert record.getMessage() == "Uvicorn running on https://money.home.test (Press CTRL+C to quit)"


def test_startup_sync_only_logs(cfg: Config, capsys: pytest.CaptureFixture[str]) -> None:
    start_startup_sync(cfg, runner=lambda _cfg, _job: None, spawn=lambda _name, fn: fn())
    assert "[scheduler]" not in capsys.readouterr().out


def test_a_job_that_waits_for_another_process_is_not_a_failed_run(
    cfg: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    def busy(_conn: object, _cfg: Config) -> dict[str, object]:
        raise JobAlreadyRunning("Job 'sync-corporate-actions' is already running.")

    monkeypatch.setitem(JOBS, "propose-corporate-actions", busy)
    with pytest.raises(JobAlreadyRunning):
        run_job(cfg, "propose-corporate-actions")
    conn = connect_rw(cfg.db_path)
    try:
        assert conn.execute("SELECT COUNT(*) FROM job_runs").fetchone()[0] == 0
    finally:
        conn.close()


def test_diagnostics_show_a_separate_scheduler(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def one_line(config: Config, **kwargs: object) -> None:
        import threading

        stop = threading.Event()
        stop.set()
        run_scheduler_loop(config, stop_event=stop, poll_seconds=float(str(kwargs["poll_seconds"])))
        logging.getLogger("chavanni.feeds").warning("Statement of ABCDE1234F could not be read")

    monkeypatch.setattr("chavanni.cli.main.run_scheduler_loop", one_line)
    saved = {
        name: (list(logging.getLogger(name).handlers), logging.getLogger(name).propagate)
        for name in ("", "uvicorn", "uvicorn.error", "uvicorn.access", "chavanni.scheduler")
    }
    try:
        cli_main(["scheduler"])
    finally:
        for name, (handlers, propagate) in saved.items():
            logging.getLogger(name).handlers[:] = handlers
            logging.getLogger(name).propagate = propagate

    streams = capsys.readouterr()
    assert (streams.out + streams.err).count("[scheduler] started") == 1
    assert scheduler_log_path(cfg).stat().st_mode & 0o777 == 0o600

    text = build_diagnostics_text(cfg, launch_mode="web", data_mode="real")
    logs = text.split("=== Recent Scheduler Logs")[1]
    assert "[scheduler] started" in logs
    assert "could not be read" in logs
    assert "ABCDE1234F" not in text

    conn = connect_rw(cfg.db_path)
    try:
        session = create_session(conn).session_id
    finally:
        conn.close()
    with TestClient(create_app(cfg), base_url=BASE) as client:
        client.cookies.set(session_cookie_name(cfg), session)
        shown = client.get("/api/settings/diagnostics").json()["scheduler_lines"]
    assert any("[scheduler] started" in line for line in shown)
    # The desktop app runs the scheduler itself.
    assert "Scheduler Logs" not in build_diagnostics_text(cfg, launch_mode="start", data_mode="real")
