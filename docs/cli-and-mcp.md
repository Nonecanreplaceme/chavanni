# CLI & MCP

Run commands with `uv run chavanni ...` outside Docker, or `docker compose exec web chavanni ...` / `docker compose run --rm web chavanni ...` inside Docker.

Data commands default to real data and print `Data source: real data (...)`; pass `--sample` to use the disposable sample data set. Read-only `--sample pans`, `--sample secret list`, and `--sample mcp` do not create sample data — if none exists they print a message and create nothing. `auth` and `mcp-token` always belong to the real installation and refuse `--sample`. MCP prints its data source to stderr and includes it in the server description/HTTP header.

## CLI commands

| Command | Purpose |
| --- | --- |
| `chavanni migrate [--yes]` | Apply SQLite migrations and enable WAL mode. Existing older databases show versions and backup folder, and ask before upgrading; non-interactive runs need `--yes`. Empty data folders need no prompt. |
| `chavanni web [--host 127.0.0.1] [--port 8765] [--forwarded-allow-ips ...]` | Serve the SPA, `/api/*`, and Streamable HTTP `/mcp`; prints the local URL. Passkeys require `localhost` or a domain name. |
| `chavanni scheduler [--poll-seconds 20]` | Run the database-backed IST scheduler for sync and backup jobs. This is the only scheduler. |
| `chavanni mcp [--sample] [--http] [--host 127.0.0.1] [--port 8766]` | Run the read-only MCP server over stdio (default) or standalone Streamable HTTP (`--http`, plain HTTP, loopback by default). |
| `chavanni mcp-token create [--label ...] [--expires-in-days N \| --no-expiry] [--pan-id <id> ...]` | Create an MCP Bearer token. Default expiry 90 days (range 1–3650); repeat `--pan-id` to limit PANs. |
| `chavanni mcp-token list` | List tokens (read-only; creates or upgrades nothing). |
| `chavanni mcp-token revoke <token_id>` | Revoke a token. |
| `chavanni pans` | List each PAN's label, opaque `pan_id`, and masked PAN. Read-only. |
| `chavanni import <file> [--source ...] [--password ...] [--pan ...] [--include-conflicts] [--unmatched-depository add\|skip] [--force-reparse] [--commit]` | Preview (default) or commit a CAS PDF, Zerodha, CDSL Easi file, CSV, or Chavanni CSV. `--unmatched-depository` answers all depository questions; `--force-reparse` replaces already imported conflict rows; `--commit` prints the result and runs a foreground price refresh. |
| `chavanni run <job>` | Run one job: `sync-nav`, `sync-nps-nav`, `sync-bhavcopy`, `sync-historical-nav`, `sync-historical-equity`, `sync-equity-metadata`, `sync-mf-portfolios`, `sync-benchmark`, `sync-all`, or `backup`. |
| `chavanni secret set <name>` / `chavanni secret list` | Store a secret from an interactive prompt (AES-256-GCM encrypted) or list secret names. `list` is read-only. |
| `chavanni auth bootstrap` / `chavanni auth create-session` | Issue a 15-minute single-use passkey bootstrap token or create a local full session ID. |
| `chavanni export-openapi --output <path>` | Write the FastAPI OpenAPI JSON schema without opening the database. |
| `chavanni seed-demo` | Seed a made-up two-PAN family portfolio into the **real** ledger unless `--sample` is passed. |
| `chavanni restore <file> [--yes]` | Replace the database with a checked backup, or restore an encrypted full backup (prompting for passphrase). Current state is saved first. |
| `chavanni backup-encrypted <file> [--overwrite]` | Write a complete encrypted backup (database, master key, config, installation id, raw statements). Alias: `backup-full`. |

**Schema upgrades:** only `migrate` and long-running services (`web`, `scheduler`, `mcp`) upgrade the schema on start. Other commands refuse an out-of-date existing database, exit non-zero, and point to `chavanni migrate`. See [Getting Started](getting-started.md#upgrading).

`pans`, `secret list`, and `mcp-token list` read only an existing current-schema database and create nothing when missing or older. On a writable folder they may create SQLite `-shm`/`-wal` sidecars beside a current WAL database; on a read-only folder they use immutable reads only when no sidecars exist. `restore` is the explicit recovery path for older backups.

## MCP server

Chavanni exposes 13 read-only tools:

| Tool | Returns |
| --- | --- |
| `list_pans` | Labels, masked PANs, and opaque `pan_id`s visible to the token |
| `get_overview` | Net worth, invested, gains, TWR and XIRR; TWR covers history to `as_of` and reports `twr_period_start`, `twr_period_end`, `twr_period_note` |
| `get_data_health` | Feed and data quality issues |
| `get_holdings` | Current holdings with quality flags |
| `get_unmatched_sales` | Sales needing cost, date, price, or earlier purchase |
| `get_lots` | Open FIFO lots with cost and purchase-date quality |
| `list_events` | Ledger events in scope |
| `get_reconcile_status` | Statement reconciliation comparisons |
| `get_job_status` | Recent feed/job status (no PAN data; available to any valid token) |
| `get_realized_gains` | Realized gains for a PAN and financial year |
| `get_tax_harvesting` | Harvesting candidates and headroom |
| `get_look_through` | Look-through company exposure and coverage |
| `get_income_summary` | Dividends and interest for a PAN and financial year |

Tools that take a person accept a label, full or masked PAN, or the opaque `pan_id` from `chavanni pans`. An unknown person is an error naming only the people the token may see (label and masked PAN). Invalid financial years, dates, `instrument_id`s, and overlap percentages are also errors.

### stdio vs HTTP

- **stdio (`chavanni mcp`):** runs as your user and reads the database directly. It has no token or PAN restriction and can read every PAN. Anything that can launch it, such as your AI client, sees the whole household.
- **HTTP (`/mcp` on `chavanni web`, or `chavanni mcp --http`):** requires `Authorization: Bearer chv_...`. Tokens can expire and be limited to selected PANs; limited tokens cannot read or ask for other PANs, and results report scope `"Selected PANs"` instead of `"Family"`. Expired and revoked tokens return `401`.
- `chavanni mcp --http` binds `127.0.0.1` by default and speaks plain HTTP. Binding it elsewhere sends Bearer tokens and portfolio data unencrypted and prints a warning; put a TLS proxy in front or serve `/mcp` through `chavanni web` behind Caddy.

Token CRUD is in **Settings → MCP & AI Agents** or via `chavanni mcp-token`. Find `pan_id`s with `chavanni pans` or `list_pans`. Labels and names are length-limited and reject invisible/control characters. Tokens are masked to `chv_***` in logs, including in query strings or percent-encoded forms.
