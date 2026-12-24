# `chavanni-imap-cas` — Standalone IMAP CAS Statement Fetcher

A small, read-only companion app that checks a configured IMAP folder for CAS statement emails (CAMS, KFintech, MFCentral, NSDL, CDSL), cryptographically verifies DKIM signatures, and submits PDF attachments to your Chavanni server via `POST /api/ext/submit/file`.

## Security & Trust Model

- **Read-only IMAP**: Connects strictly via `IMAP4_SSL` with TLS certificate verification, opens the folder read-only (`EXAMINE`), checks `RFC822.SIZE` before downloading bodies, and uses `BODY.PEEK[]`. It never marks emails as read (`\Seen`), moves, or deletes mail.
- **Submit-only token**: Give this app a Chavanni token with **only `submit`** permission. It cannot read your portfolio or holdings.
- **DKIM trust boundary**: `chavanni-imap-cas` verifies each email's raw RFC 5322 bytes with `dkimpy` (requiring a single `From:` mailbox, `From` + MIME headers in `h=`, rejecting partial-body `l=` signatures, and checking exact/aligned allow-list rules). Chavanni trusts the app's reported DKIM result for `channel="email"` while enforcing all other 5 auto-apply invariants server-side (core CAS PDF parser, password-protected PDF unlocked by a saved Chavanni secret, known accounts with zero conflicts/duplicates/blocking warnings, PANs in token scope, and active unpaused token with `auto_apply_cas` enabled).
- **Manual review for unsigned MIME headers**: If an aligned signature verifies the sender and full body but omits `Content-Type` or `MIME-Version`, the fetcher can submit PDFs to Inbox with `email_dkim_passed=false`. These submissions require manual approval. The fetcher uses the actual DKIM signature and DNS key for this decision. If DNS fails for a signature that does cover those headers, the message is left for the next scan instead (unless `submit_on_dkim_failure` is on). Messages with duplicate `Content-Type` or `MIME-Version` headers, or with bare carriage returns in the headers, are always rejected.
- **Idempotent**: Every attachment uses a deterministic `retry_key = imap-cas:sha256:<sha256>`, so repeated scans never create duplicates or reverse an owner's Undo decision.
- **No CLI secrets**: Pass credentials only via a `chmod 600` config file or `*_FILE` secret mount — never on command-line arguments.

## Configuration (`imap-cas.toml`, `chmod 600`)

```toml
[chavanni]
url = "https://chavanni.example.com"
token_file = "/run/secrets/chavanni_submit_token"

[imap]
host = "imap.gmail.com"
port = 993
username = "you@example.com"
password_file = "/run/secrets/imap_app_password"
folder = "INBOX"

[filter]
lookback_days = 14
allowed_senders = [
    "@camsonline.com",
    "@kfintech.com",
    "@mfcentral.com",
    "@nsdl.co.in",
    "@nsdl.com",
    "@cdslindia.com",
    "@cdslindia.co.in",
]
submit_on_dkim_failure = false
```

- `folder` is the name your mail server uses, such as `"[Gmail]/All Mail"`. Spaces and other alphabets are fine.
- `allowed_senders` takes a domain (`"@camsonline.com"`), a domain with its subdomains (`"@*.camsonline.com"`) or one address.
- A misspelt setting or a wrong kind of value stops the app with a message that names it. Settings you leave out use the values above.

## Running

### Cron (single scan)

```cron
15 8 * * * /usr/local/bin/chavanni-imap-cas --config /etc/chavanni/imap-cas.toml --once
```

### Docker Compose

```yaml
services:
  chavanni-imap-cas:
    build: ./apps/imap-cas
    restart: unless-stopped
    # The user that owns the three files below. Rootless Docker or Podman: "0:0".
    user: "${CHAVANNI_UID:-1000}:${CHAVANNI_GID:-1000}"
    volumes:
      - ./imap-cas.toml:/run/secrets/imap-cas.toml:ro
      - ./chavanni_token:/run/secrets/chavanni_submit_token:ro
      - ./imap_app_password:/run/secrets/imap_app_password:ro
    command: ["--config", "/run/secrets/imap-cas.toml", "--watch", "--poll-seconds", "900"]
```

- **"Cannot read … belongs to another user":** the files are `chmod 600`, so the container must run as their owner. If `id -u` isn't 1000, put `CHAVANNI_UID` and `CHAVANNI_GID` in `.env` as for [Chavanni itself](../../docs/getting-started.md#host-uidgid), or write the numbers in `user:`.
- **Chavanni in the same Compose file:** if you add this service to Chavanni's own `docker-compose.yml`, it can use `url = "http://web:8765"`. Also set `allow_insecure_http = true` under `[chavanni]`, because plain HTTP is refused for any other host than localhost. Mails and the token then stay on Docker's internal network.
- `docker compose logs chavanni-imap-cas` shows one line for each check, with its errors. A failed check is tried again at the next one.

### systemd Timer

```ini
# /etc/systemd/system/chavanni-imap-cas.service
[Unit]
Description=Chavanni IMAP CAS fetcher
After=network-online.target

[Service]
Type=oneshot
ExecStart=/usr/local/bin/chavanni-imap-cas --config /etc/chavanni/imap-cas.toml --once
```

```ini
# /etc/systemd/system/chavanni-imap-cas.timer
[Unit]
Description=Run Chavanni IMAP CAS fetcher every 6 hours

[Timer]
OnCalendar=*-*-* 00/6:15:00
Persistent=true

[Install]
WantedBy=timers.target
```
