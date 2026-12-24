"""Tests for config loading, 0600 permission checks, URL validation, and log redaction."""

from __future__ import annotations

import logging
import os
import re
import tomllib
from pathlib import Path

import pytest
from chavanni_imap_cas.cli import build_parser
from chavanni_imap_cas.config import (
    ConfigError,
    RedactingFilter,
    load_config,
    validate_chavanni_url,
)


def _write_cfg(tmp_path: Path, body: str, mode: int = 0o600) -> Path:
    p = tmp_path / "imap-cas.toml"
    p.write_text(body, encoding="utf-8")
    os.chmod(p, mode)
    return p


def test_refuses_world_and_group_readable_config(tmp_path: Path) -> None:
    cfg_path = _write_cfg(
        tmp_path,
        """
[chavanni]
url = "http://127.0.0.1:8787"
token = "chv_test_secret_123456"
[imap]
host = "imap.example.com"
username = "user@example.com"
password = "app-password"
""",
        mode=0o644,
    )
    with pytest.raises(ConfigError, match="world-accessible"):
        load_config(cfg_path)

    os.chmod(cfg_path, 0o640)
    with pytest.raises(ConfigError, match="group-accessible"):
        load_config(cfg_path)

    # With allow_group_read, 0640 is permitted (e.g. Docker secret mount), but 0644 is still refused.
    cfg = load_config(cfg_path, allow_group_read=True)
    assert cfg.imap_host == "imap.example.com"
    os.chmod(cfg_path, 0o644)
    with pytest.raises(ConfigError, match="world-accessible"):
        load_config(cfg_path, allow_group_read=True)


def test_url_validation_rejects_non_loopback_http_and_credentials() -> None:
    assert validate_chavanni_url("https://chavanni.example.com/") == "https://chavanni.example.com"
    assert validate_chavanni_url("http://127.0.0.1:8787") == "http://127.0.0.1:8787"
    assert validate_chavanni_url("http://localhost:8787") == "http://localhost:8787"

    with pytest.raises(ConfigError, match="plain http://"):
        validate_chavanni_url("http://chavanni.example.com")

    assert (
        validate_chavanni_url("http://chavanni.example.com", allow_insecure_http=True)
        == "http://chavanni.example.com"
    )

    with pytest.raises(ConfigError, match="embedded credentials"):
        validate_chavanni_url("https://user:pass@chavanni.example.com")

    with pytest.raises(ConfigError, match="query parameters"):
        validate_chavanni_url("https://chavanni.example.com?token=chv_abc")


def test_cli_exposes_no_secret_flags() -> None:
    parser = build_parser()
    option_strings = {opt for action in parser._actions for opt in action.option_strings}
    assert "--token" not in option_strings
    assert "--password" not in option_strings
    assert "--imap-password" not in option_strings


def test_log_redacting_filter_scrubs_tokens_pans_and_passwords() -> None:
    flt = RedactingFilter(secrets=("my-super-imap-pass",))
    rec = logging.LogRecord(
        name="test",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="Token chv_abcdef1234567890 PAN ABCDE1234F pw my-super-imap-pass",
        args=(),
        exc_info=None,
    )
    assert flt.filter(rec) is True
    assert "chv_abcdef1234567890" not in rec.msg
    assert "ABCDE1234F" not in rec.msg
    assert "my-super-imap-pass" not in rec.msg


_SECTIONS = {
    "chavanni": 'url = "http://127.0.0.1:8787"\ntoken = "chv_test_secret_123456"',
    "imap": 'host = "imap.example.com"\nusername = "user@example.com"\npassword = "app-password"',
    "filter": "",
}


def _config(tmp_path: Path, extra: dict[str, str]) -> Path:
    sections = {**_SECTIONS, **{k: "" for k in extra if k not in _SECTIONS}}
    return _write_cfg(
        tmp_path,
        "\n".join(f"[{name}]\n{body}\n{extra.get(name, '')}" for name, body in sections.items()),
    )


@pytest.mark.parametrize(
    ("section", "line", "named"),
    [
        ("filter", 'allowed_senders = "someone@example.com"', "filter.allowed_senders"),
        ("filter", "allowed_senders = []", "filter.allowed_senders"),
        ("filter", 'allowed_senders = ["@example.com", 5]', "filter.allowed_senders"),
        ("filter", 'submit_on_dkim_failure = "false"', "filter.submit_on_dkim_failure"),
        ("filter", "lookback_days = 0", "filter.lookback_days"),
        ("filter", "lookback_day = 7", "lookback_day"),
        ("filters", "lookback_days = 7", "filters"),
        ("imap", 'port = "abc"', "imap.port"),
        ("imap", "port = true", "imap.port"),
        ("imap", "folder = 5", "imap.folder"),
        ("imap", 'folder = "INBOX\\r\\nLOGOUT"', "imap.folder"),
        ("chavanni", 'allow_insecure_http = "no"', "chavanni.allow_insecure_http"),
    ],
)
def test_a_config_mistake_is_named(tmp_path: Path, section: str, line: str, named: str) -> None:
    with pytest.raises(ConfigError, match=re.escape(named)):
        load_config(_config(tmp_path, {section: line}))


def test_environment_numbers_and_switches(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = _config(tmp_path, {})
    for name in ("IMAP_PORT", "IMAP_LOOKBACK_DAYS", "CHAVANNI_ALLOW_INSECURE_HTTP", "IMAP_FOLDER"):
        monkeypatch.setenv(name, "")  # Compose passes an unset variable as empty
    cfg = load_config(path)
    assert (cfg.imap_port, cfg.lookback_days, cfg.imap_folder) == (993, 14, "INBOX")
    assert cfg.allow_insecure_http is False

    monkeypatch.setenv("IMAP_PORT", "1993")
    monkeypatch.setenv("CHAVANNI_ALLOW_INSECURE_HTTP", "Yes")
    cfg = load_config(path)
    assert (cfg.imap_port, cfg.allow_insecure_http) == (1993, True)
    monkeypatch.setenv("IMAP_PORT", "abc")
    with pytest.raises(ConfigError, match="IMAP_PORT"):
        load_config(path)


@pytest.mark.skipif(not hasattr(os, "getuid") or os.getuid() == 0, reason="needs a normal user")
def test_a_file_of_another_user_says_what_to_do_in_docker(tmp_path: Path) -> None:
    path = _config(tmp_path, {})
    os.chmod(path, 0o200)  # not readable, as in a container that runs as another user
    with pytest.raises(ConfigError, match="`user:`"):
        load_config(path)


def test_secrets_file_wins_and_a_secret_in_its_place_is_not_printed(tmp_path: Path) -> None:
    secret = tmp_path / "token"
    secret.write_text("chv_from_the_file\n", encoding="utf-8")
    os.chmod(secret, 0o600)
    cfg = load_config(_config(tmp_path, {"chavanni": f'token_file = "{secret}"'}))
    assert cfg.chavanni_token == "chv_from_the_file"

    with pytest.raises(ConfigError, match="chavanni.token_file") as error:
        load_config(_config(tmp_path, {"chavanni": 'token_file = "chv_pasted_by_mistake"'}))
    assert "pasted_by_mistake" not in str(error.value)


def test_readme_example_config_loads(tmp_path: Path) -> None:
    readme = (Path(__file__).parents[1] / "README.md").read_text(encoding="utf-8")
    example = readme.split("```toml\n", 1)[1].split("```", 1)[0]
    for name in ("chavanni_submit_token", "imap_app_password"):
        secret = tmp_path / name
        secret.write_text("made-up-secret", encoding="utf-8")
        os.chmod(secret, 0o600)
    cfg = load_config(_write_cfg(tmp_path, example.replace("/run/secrets", str(tmp_path))))
    assert list(cfg.allowed_senders) == tomllib.loads(example)["filter"]["allowed_senders"]
