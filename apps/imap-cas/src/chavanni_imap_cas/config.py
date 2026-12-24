"""Configuration, secret loading, file permission checks, and log redaction."""

from __future__ import annotations

import logging
import os
import re
import stat
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

DEFAULT_ALLOWED_SENDERS: tuple[str, ...] = (
    "@camsonline.com",
    "@kfintech.com",
    "@mfcentral.com",
    "@nsdl.co.in",
    "@nsdl.com",
    "@cdslindia.com",
    "@cdslindia.co.in",
)
DEFAULT_ALLOWED_EXTENSIONS: tuple[str, ...] = (".pdf",)
DEFAULT_LOOKBACK_DAYS = 14
MAX_LOOKBACK_DAYS = 90
DEFAULT_POLL_SECONDS = 900
MAX_MESSAGE_BYTES = 25 * 1024 * 1024  # 25 MiB raw RFC822 message cap
MAX_ATTACHMENT_BYTES = 20 * 1024 * 1024  # 20 MiB decoded attachment cap
MAX_ATTACHMENTS_PER_MESSAGE = 10

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_PAN_RE = re.compile(r"\b[A-Z]{5}[0-9]{4}[A-Z]\b")
_TOKEN_RE = re.compile(r"chv_[A-Za-z0-9_-]{8,}")


class ConfigError(ValueError):
    """Raised when configuration or secret file permissions are invalid."""


@dataclass(frozen=True, slots=True)
class ImapCasConfig:
    chavanni_url: str
    chavanni_token: str
    imap_host: str
    imap_port: int
    imap_username: str
    imap_password: str
    imap_folder: str = "INBOX"
    lookback_days: int = DEFAULT_LOOKBACK_DAYS
    allowed_senders: tuple[str, ...] = DEFAULT_ALLOWED_SENDERS
    allowed_extensions: tuple[str, ...] = DEFAULT_ALLOWED_EXTENSIONS
    submit_on_dkim_failure: bool = False
    allow_insecure_http: bool = False
    max_message_bytes: int = MAX_MESSAGE_BYTES
    max_attachment_bytes: int = MAX_ATTACHMENT_BYTES
    max_attachments_per_message: int = MAX_ATTACHMENTS_PER_MESSAGE
    request_timeout_seconds: float = 30.0
    imap_timeout_seconds: float = 30.0


def check_private_file_permissions(path: Path, *, allow_group_read: bool = False) -> None:
    """Refuse world-readable (and by default group-readable) secret/config files on POSIX."""
    if os.name != "posix":
        return
    try:
        st = path.stat()
    except OSError as exc:
        # Not the path: a secret pasted into a `*_file` setting would be printed.
        raise ConfigError(f"Cannot open the file ({exc.strerror}).") from exc
    mode = stat.S_IMODE(st.st_mode)
    if mode & 0o007:
        raise ConfigError(
            f"Refusing to read {path}: permissions {oct(mode)} are world-accessible. Run `chmod 600 {path}`."
        )
    if not allow_group_read and (mode & 0o070):
        raise ConfigError(
            f"Refusing to read {path}: permissions {oct(mode)} are group-accessible. Run `chmod 600 {path}`."
        )


def validate_chavanni_url(url: str, *, allow_insecure_http: bool = False) -> str:
    """Validate Chavanni base URL: no credentials, no query string, HTTPS for non-loopback."""
    cleaned = (url or "").strip().rstrip("/")
    if not cleaned:
        raise ConfigError("chavanni_url is required.")
    try:
        parsed = urlparse(cleaned)
        _ = parsed.port  # refuses a port that isn't a number
    except ValueError as exc:
        raise ConfigError("chavanni_url has an invalid host or port.") from exc
    if parsed.scheme not in ("http", "https"):
        raise ConfigError("chavanni_url must use https:// (or http:// for localhost).")
    if not parsed.hostname:
        raise ConfigError("chavanni_url must include a hostname.")
    if parsed.username is not None or parsed.password is not None:
        raise ConfigError("chavanni_url must not contain embedded credentials.")
    if parsed.query or parsed.fragment:
        raise ConfigError("chavanni_url must not contain query parameters or fragments.")
    host = parsed.hostname.lower()
    if parsed.scheme == "http" and host not in _LOOPBACK_HOSTS and not allow_insecure_http:
        raise ConfigError(
            "Refusing plain http:// for non-loopback chavanni_url. Use https:// or set allow_insecure_http = true."
        )
    return cleaned


_SETTINGS: dict[str, tuple[str, ...]] = {
    "chavanni": ("url", "token", "token_file", "allow_insecure_http"),
    "imap": ("host", "port", "username", "password", "password_file", "folder"),
    "filter": (
        "lookback_days",
        "allowed_senders",
        "allowed_extensions",
        "submit_on_dkim_failure",
    ),
}


def _read_private_text(path: Path, *, allow_group_read: bool) -> str:
    check_private_file_permissions(path, allow_group_read=allow_group_read)
    try:
        return path.read_text(encoding="utf-8")
    except PermissionError as exc:
        uid = f" (user ID {os.getuid()})" if hasattr(os, "getuid") else ""
        raise ConfigError(
            f"This file belongs to another user than the one running this program{uid}. "
            "In Docker, set `user:` to the owner of the file (see the README)."
        ) from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise ConfigError(f"Cannot read the file ({type(exc).__name__}).") from exc


class _Settings:
    """Reads typed settings. A mistake is an error that names the setting, never its value."""

    def __init__(self, data: dict[str, Any]) -> None:
        for section, values in data.items():
            if section not in _SETTINGS:
                raise ConfigError(
                    f"Unknown section or setting {section!r}. "
                    f"The sections are {', '.join(f'[{s}]' for s in _SETTINGS)}."
                )
            if not isinstance(values, dict):
                raise ConfigError(f"Write {section} as a section: [{section}].")
            for key in values:
                if key not in _SETTINGS[section]:
                    raise ConfigError(
                        f"Unknown setting {key!r} in [{section}]. "
                        f"It can have {', '.join(_SETTINGS[section])}."
                    )
        self._data = data

    def _get(self, section: str, key: str, env: str | None) -> tuple[Any, str]:
        """The value and the name it was set under. An empty environment variable is not set."""
        value = self._data.get(section, {}).get(key)
        if value is None and env and os.environ.get(env, "").strip():
            return os.environ[env].strip(), env
        return value, f"{section}.{key}"

    def text(self, section: str, key: str, env: str | None = None) -> str:
        value, name = self._get(section, key, env)
        if value == "" and env:  # an empty text is not set either
            value = os.environ.get(env)
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ConfigError(f"{name} must be text in quotation marks.")
        return value.strip()

    def number(self, section: str, key: str, env: str, default: int, low: int, high: int) -> int:
        value, name = self._get(section, key, env)
        if value is None:
            return default
        if isinstance(value, str) and value.strip().isdecimal():
            value = int(value)
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            raise ConfigError(f"{name} must be a whole number from {low} to {high}.")
        return value

    def flag(self, section: str, key: str, env: str | None = None) -> bool:
        value, name = self._get(section, key, env)
        if value is None:
            return False
        if env is not None and name == env:
            word = value.lower()
            if word in ("1", "true", "yes", "on"):
                return True
            if word in ("0", "false", "no", "off"):
                return False
        if not isinstance(value, bool):
            raise ConfigError(f"{name} must be true or false, without quotation marks.")
        return value

    def texts(self, section: str, key: str, default: tuple[str, ...], example: str) -> tuple[str, ...]:
        value, name = self._get(section, key, None)
        if value is None:
            return default
        if (
            not isinstance(value, list)
            or not value
            or not all(isinstance(v, str) and v.strip() for v in value)
        ):
            raise ConfigError(f'{name} must be a list with at least one text, such as ["{example}"].')
        return tuple(v.strip().lower() for v in value)

    def secret(
        self, section: str, key: str, env: str, *, allow_group_read: bool
    ) -> str:
        path = self.text(section, f"{key}_file", f"{env}_FILE")
        if path:
            file = Path(path).expanduser()
            try:
                value = _read_private_text(file, allow_group_read=allow_group_read).strip()
            except ConfigError as exc:
                raise ConfigError(f"{section}.{key}_file: {exc}") from exc
            if not value:
                raise ConfigError(f"{section}.{key}_file: the file is empty.")
            return value
        value = self.text(section, key, env)
        if not value:
            raise ConfigError(
                f"{section}.{key} is required. Set it or {section}.{key}_file in the private config "
                f"file, or {env} or {env}_FILE."
            )
        return value


def load_config(
    config_path: Path | None = None,
    *,
    allow_group_read: bool = False,
) -> ImapCasConfig:
    """Load configuration from a private TOML file and/or environment variables."""
    data: dict[str, Any] = {}
    if config_path is not None:
        p = config_path.expanduser()
        try:
            raw = _read_private_text(p, allow_group_read=allow_group_read)
        except ConfigError as exc:
            raise ConfigError(f"{p}: {exc}") from exc
        try:
            data = tomllib.loads(raw)
        except tomllib.TOMLDecodeError as exc:
            raise ConfigError(f"Invalid TOML config file {p}: {exc}") from exc
    settings = _Settings(data)

    allow_insecure = settings.flag("chavanni", "allow_insecure_http", "CHAVANNI_ALLOW_INSECURE_HTTP")
    url = validate_chavanni_url(
        settings.text("chavanni", "url", "CHAVANNI_URL"), allow_insecure_http=allow_insecure
    )
    token = settings.secret(
        "chavanni", "token", "CHAVANNI_TOKEN", allow_group_read=allow_group_read
    )
    imap_host = settings.text("imap", "host", "IMAP_HOST")
    if not imap_host:
        raise ConfigError("imap.host (or IMAP_HOST) is required.")
    imap_user = settings.text("imap", "username", "IMAP_USERNAME")
    if not imap_user:
        raise ConfigError("imap.username (or IMAP_USERNAME) is required.")
    folder = settings.text("imap", "folder", "IMAP_FOLDER") or "INBOX"
    if re.search(r"[\x00-\x1f\x7f]", folder):
        raise ConfigError("imap.folder must be a name on one line.")

    return ImapCasConfig(
        chavanni_url=url,
        chavanni_token=token,
        imap_host=imap_host,
        imap_port=settings.number("imap", "port", "IMAP_PORT", 993, 1, 65535),
        imap_username=imap_user,
        imap_password=settings.secret(
            "imap", "password", "IMAP_PASSWORD", allow_group_read=allow_group_read
        ),
        imap_folder=folder,
        lookback_days=settings.number(
            "filter",
            "lookback_days",
            "IMAP_LOOKBACK_DAYS",
            DEFAULT_LOOKBACK_DAYS,
            1,
            MAX_LOOKBACK_DAYS,
        ),
        allowed_senders=settings.texts(
            "filter", "allowed_senders", DEFAULT_ALLOWED_SENDERS, "@camsonline.com"
        ),
        allowed_extensions=tuple(
            ext if ext.startswith(".") else f".{ext}"
            for ext in settings.texts(
                "filter", "allowed_extensions", DEFAULT_ALLOWED_EXTENSIONS, ".pdf"
            )
        ),
        submit_on_dkim_failure=settings.flag("filter", "submit_on_dkim_failure"),
        allow_insecure_http=allow_insecure,
    )


class RedactingFilter(logging.Filter):
    """Scrub Chavanni tokens, PAN shapes, and configured secrets from log messages."""

    def __init__(self, secrets: tuple[str, ...] = ()) -> None:
        super().__init__()
        self._secrets = tuple(s for s in secrets if s)

    def redact(self, text: str) -> str:
        out = _TOKEN_RE.sub("chv_[REDACTED]", text)
        out = _PAN_RE.sub("[PAN_REDACTED]", out)
        for sec in self._secrets:
            if sec in out:
                out = out.replace(sec, "[SECRET_REDACTED]")
        return out

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.redact(record.msg)
        if record.args:
            if isinstance(record.args, tuple):
                record.args = tuple(
                    self.redact(a) if isinstance(a, str) else a for a in record.args
                )
            elif isinstance(record.args, dict):
                record.args = {
                    k: (self.redact(v) if isinstance(v, str) else v)
                    for k, v in record.args.items()
                }
        return True
