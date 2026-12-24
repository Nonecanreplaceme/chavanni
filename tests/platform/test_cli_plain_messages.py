"""Issue #278: the command line says what happened when the database can't be used."""

from __future__ import annotations

import errno
import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest

from chavanni.cli import main as cli
from chavanni.cli.main import main as cli_main
from chavanni.core.config import Config
from chavanni.core.db import connect as connect_module
from chavanni.core.db.connect import EARLY_SCHEMA_VERSION, SCHEMA_VERSION, connect_rw
from chavanni.core.db.migrate import MIGRATIONS_DIR, inspect_database, migrate
from chavanni.core.ingest.parsers import interface

PAN = "ABCDE1234F"


@pytest.fixture
def cfg(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Config:
    monkeypatch.setenv("CHAVANNI_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("CHAVANNI_CONFIG_DIR", str(tmp_path / "cfg"))
    cfg = Config.load()
    cfg.ensure_dirs()
    return cfg


def _error(capsys: pytest.CaptureFixture[str], *args: str) -> str:
    with pytest.raises(SystemExit) as exc:
        cli_main(list(args))
    assert exc.value.code == 1
    lines = capsys.readouterr().err.strip().splitlines()
    assert len(lines) == 1, lines
    return lines[0]


@contextmanager
def _another_process_writing(cfg: Config, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    real = connect_module._configure_common

    def impatient(conn: sqlite3.Connection) -> None:
        real(conn)
        conn.execute("PRAGMA busy_timeout = 20")

    monkeypatch.setattr(connect_module, "_configure_common", impatient)
    writer = sqlite3.connect(cfg.db_path, isolation_level=None)
    writer.execute("BEGIN IMMEDIATE")
    try:
        yield
    finally:
        writer.execute("ROLLBACK")
        writer.close()


def _early_database(cfg: Config) -> None:
    """Data as 0.1.0 and 0.2.0 made it: the tables of 001_initial.sql, numbered 11."""
    conn = sqlite3.connect(cfg.db_path)
    conn.executescript((MIGRATIONS_DIR / "001_initial.sql").read_text(encoding="utf-8"))
    conn.execute(
        "INSERT INTO pans (pan, label, is_primary, created_at) VALUES (?, 'Test Person', 1, '2026-12-20')",
        (PAN,),
    )
    conn.execute(f"PRAGMA user_version = {EARLY_SCHEMA_VERSION}")
    conn.commit()
    conn.close()


def _labels(cfg: Config) -> list[str]:
    conn = connect_rw(cfg.db_path)
    try:
        return [row["label"] for row in conn.execute("SELECT label FROM pans")]
    finally:
        conn.close()


def test_data_from_the_first_versions_is_upgraded_and_its_backup_restores(
    cfg: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _early_database(cfg)
    assert "chavanni migrate" in _error(capsys, "secret", "list")

    cli_main(["migrate", "--yes"])
    assert inspect_database(cfg.db_path).version == SCHEMA_VERSION
    assert _labels(cfg) == ["Test Person"]

    (saved,) = (cfg.backups_dir / "pre-migration").glob("*.db")
    old_backup = tmp_path / "old.db"
    old_backup.write_bytes(saved.read_bytes())
    check = sqlite3.connect(old_backup)
    assert check.execute("PRAGMA user_version").fetchone()[0] == EARLY_SCHEMA_VERSION
    check.close()
    cli_main(["restore", str(old_backup), "--yes"])
    assert _labels(cfg) == ["Test Person"]


def test_the_number_of_the_first_versions_is_never_used_again() -> None:
    numbers = {int(path.name.split("_")[0]) for path in MIGRATIONS_DIR.glob("*.sql")}
    assert EARLY_SCHEMA_VERSION not in numbers
    assert SCHEMA_VERSION != EARLY_SCHEMA_VERSION


@pytest.mark.parametrize("command", ["revoke", "pause"])
def test_a_token_is_not_called_missing_when_the_database_is_busy(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], command: str
) -> None:
    migrate(cfg.db_path)
    cli_main(["mcp-token", "create"])
    capsys.readouterr()
    with _another_process_writing(cfg, monkeypatch):
        message = _error(capsys, "mcp-token", command, "1")
    assert "NOT" in message
    assert "busy" in message
    cli_main(["mcp-token", "list"])
    assert "[ACTIVE]" in capsys.readouterr().out


def test_a_busy_database_gives_one_line(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    migrate(cfg.db_path)
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": "made-up-secret")
    with _another_process_writing(cfg, monkeypatch):
        for command in (["mcp-token", "create"], ["secret", "set", "cas_password"]):
            assert "busy" in _error(capsys, *command)


def test_a_full_disk_gives_one_line_and_a_bug_keeps_its_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def fail(exc: Exception) -> None:
        def _main(_argv: list[str] | None) -> None:
            raise exc

        monkeypatch.setattr(cli, "_main", _main)

    fail(OSError(errno.ENOSPC, "No space left on device"))
    assert "disk is full" in _error(capsys, "migrate")
    # SQLite gives details in the higher bits of its error number.
    failed_write = sqlite3.OperationalError("disk I/O error")
    failed_write.sqlite_errorcode = sqlite3.SQLITE_IOERR_WRITE
    fail(failed_write)
    assert "disk" in _error(capsys, "migrate")

    fail(sqlite3.ProgrammingError("Incorrect number of bindings supplied"))
    with pytest.raises(sqlite3.ProgrammingError):
        cli_main(["migrate"])


def test_an_empty_secret_is_refused(
    cfg: Config, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    migrate(cfg.db_path)
    monkeypatch.setattr("getpass.getpass", lambda _prompt="": "")
    assert "empty" in _error(capsys, "secret", "set", "cas_password")
    cli_main(["secret", "list"])
    assert "cas_password" not in capsys.readouterr().out


def test_every_source_that_help_lists_is_accepted(
    cfg: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    for kind in interface.SOURCE_KINDS:
        assert interface.detect(b"x", "x.dat", kind)
    migrate(cfg.db_path)
    file = tmp_path / "file.csv"
    file.write_text("a,b\n1,2\n")
    assert "zerodha_tradebook" in _error(capsys, "import", str(file), "--source", "zerodha")


def test_importing_a_file_again_does_not_ask_for_a_pan(
    cfg: Config, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    migrate(cfg.db_path)
    file = tmp_path / "tradebook.csv"
    file.write_text(
        "symbol,isin,trade_date,exchange,segment,series,trade_type,auction,quantity,price,"
        "trade_id,order_id,order_execution_time\n"
        "RELIANCE,INE002A01018,2025-04-10,NSE,EQ,EQ,buy,false,1,100,1,1,2025-04-10T10:00:00\n"
    )
    cli_main(["import", str(file)])
    assert "Missing before commit" in capsys.readouterr().out
    cli_main(["import", str(file), "--commit", "--pan", PAN])
    capsys.readouterr()
    cli_main(["import", str(file), "--commit"])
    out = capsys.readouterr().out
    assert "Missing before commit" not in out
    assert "Nothing was added" in out


@pytest.mark.parametrize("seconds", ["0", "31", "nan"])
def test_plugin_timeout_outside_its_range_is_refused(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], seconds: str
) -> None:
    with pytest.raises(SystemExit):
        cli_main(["ext", "test", str(tmp_path), "--timeout", seconds])
    assert "at most 30" in capsys.readouterr().err


def test_a_missing_plugin_settings_file_is_named(capsys: pytest.CaptureFixture[str]) -> None:
    plugin = Path(__file__).resolve().parents[2] / "plugins" / "asset-drift"
    assert "no file nowhere.json" in _error(
        capsys, "ext", "test", str(plugin), "--settings", "nowhere.json"
    )


def test_help_hides_the_desktop_helper_and_version_is_shown(
    capsys: pytest.CaptureFixture[str],
) -> None:
    with pytest.raises(SystemExit):
        cli_main(["--help"])
    shown = capsys.readouterr().out
    assert "desktop-helper" not in shown
    assert "migrate" in shown
    with pytest.raises(SystemExit) as exc:
        cli_main(["--version"])
    assert exc.value.code == 0
    assert capsys.readouterr().out.startswith("chavanni ")
