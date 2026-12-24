"""What the web app, connected apps and MCP say while something else writes to the database."""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import chavanni.core.db.connect as connect_module
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.core.settings import create_mcp_token, touch_mcp_token
from chavanni.web.app import create_app
from chavanni.web.auth import create_session, session_cookie_name

HOST = "https://localhost"
SETTING = {"preferences": {"mcp_http_enabled": "true"}}


@pytest.fixture
def cfg(tmp_path: Path) -> Config:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    return cfg


@contextmanager
def _another_program_writing(cfg: Config, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    real = connect_module._configure_common

    def impatient(conn: sqlite3.Connection) -> None:
        real(conn)
        conn.execute("PRAGMA busy_timeout = 20")

    writer = sqlite3.connect(cfg.db_path, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    try:
        with monkeypatch.context() as patch:
            patch.setattr(connect_module, "_configure_common", impatient)
            yield
    finally:
        writer.execute("ROLLBACK")
        writer.close()


def _signed_in(cfg: Config) -> TestClient:
    conn = connect_rw(cfg.db_path)
    session = create_session(conn, scope="full", device="pytest")
    conn.close()
    client = TestClient(
        create_app(cfg), base_url=HOST, headers={"Origin": HOST}, raise_server_exceptions=False
    )
    client.cookies.set(session_cookie_name(cfg), session.session_id)
    return client


def test_a_change_during_another_one_says_to_try_again(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    client = _signed_in(cfg)
    with _another_program_writing(cfg, monkeypatch), caplog.at_level(logging.WARNING):
        busy = client.patch("/api/settings/preferences", json=SETTING)
        assert client.get("/api/meta").status_code == 200
    assert busy.status_code == 503
    assert "Try again" in busy.json()["detail"]
    assert busy.headers["x-content-type-options"] == "nosniff"
    assert busy.headers["cache-control"] == "no-store"
    assert "PATCH /api/settings/preferences" in caplog.text
    assert client.patch("/api/settings/preferences", json=SETTING).status_code == 200


@pytest.mark.parametrize(
    ("code", "expected"),
    [
        (sqlite3.SQLITE_FULL, "disk is full"),
        (sqlite3.SQLITE_READONLY_DIRECTORY, "permissions"),
        (sqlite3.SQLITE_ERROR, "Internal Server Error"),
    ],
)
def test_other_database_errors_stay_a_500_with_their_traceback(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, code: int, expected: str
) -> None:
    error = sqlite3.OperationalError("no such table: made_up")
    error.sqlite_errorcode = code

    def fail(*_args: object, **_kwargs: object) -> None:
        raise error

    client = _signed_in(cfg)
    monkeypatch.setattr("chavanni.web.routes.settings.set_app_settings", fail)
    answer = client.patch("/api/settings/preferences", json=SETTING)
    assert answer.status_code == 500
    assert expected in answer.json()["detail"]
    assert "made_up" not in answer.text
    assert answer.headers["x-content-type-options"] == "nosniff"
    # The server logs what gets this far, with its traceback.
    with pytest.raises(sqlite3.OperationalError):
        TestClient(client.app, base_url=HOST, headers={"Origin": HOST}, cookies=client.cookies).patch(
            "/api/settings/preferences", json=SETTING
        )


@pytest.mark.parametrize("used_before", [False, True])
def test_connected_apps_can_read_and_are_told_to_try_a_change_again(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, used_before: bool
) -> None:
    conn = connect_rw(cfg.db_path)
    token_id, _, token = create_mcp_token(conn, "Test app", permissions=("read", "submit", "propose"))
    bearer = {"Authorization": f"Bearer {token}"}
    summary = {"app_name": "Test app", "stats": {"files": 1}}
    with TestClient(create_app(cfg), base_url=HOST, raise_server_exceptions=False) as client:
        statement = client.get("/api/ext/statement-schema", headers=bearer).json()["examples"][0]
        conn.execute("UPDATE mcp_tokens SET last_used_at = NULL WHERE id = ?", (token_id,))
        if used_before:
            touch_mcp_token(conn, token_id)
        conn.close()
        with _another_program_writing(cfg, monkeypatch):
            read = client.get("/api/ext/pans", headers=bearer)
            write = client.post("/api/ext/app-runs", headers=bearer, json=summary)
            tool = client.post(
                "/mcp/",
                headers={**bearer, "Accept": "application/json, text/event-stream"},
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "submit_statement", "arguments": {"statement": statement}},
                },
            )
        assert read.status_code == 200, read.text
        assert tool.status_code == 200, tool.text
        assert tool.json()["result"]["isError"] is True
        assert "Try again" in tool.json()["result"]["content"][0]["text"]
        assert write.status_code == 503, write.text
        assert "Try again" in write.json()["detail"]
        assert write.headers["x-chavanni-data-source"] == "real"
        assert client.post("/api/ext/app-runs", headers=bearer, json=summary).status_code < 300
