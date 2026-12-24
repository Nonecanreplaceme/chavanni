# Update or switch

**Your data is safe.** It's kept apart from the app, so updating, switching or removing Chavanni doesn't delete it. Chavanni also saves a backup before it changes your data for a new version.

- [Update the Mac or Linux app](#update-the-mac-or-linux-app)
- [Update Docker](#update-docker)
- [Update a source install](#update-a-source-install)
- [Switch to another way of installing](#switch-to-another-way-of-installing)

## Update the Mac or Linux app

1. **Quit Chavanni** from its icon in the menu bar (Mac) or system tray (Linux). Closing the browser tab isn't enough.
2. **Download the new version** from the [latest release](https://github.com/shantanugoel/chavanni/releases/latest).
3. **Install it over the old one:**
   - **Mac:** open the file, drag Chavanni to Applications and choose **Replace**.
   - **Ubuntu, Debian or Linux Mint:** double-click the `.deb` file.
   - **Other Linux:** extract the `.tar.gz` file and run `./install.sh`.
4. **Open Chavanni.**

## Update Docker

Open a terminal in the folder that has `docker-compose.yml`, then run:

```bash
docker compose pull
docker compose up -d
```

**First time only:** open the `.env` file in that folder and make sure it has this line, without a `#` in front:

```bash
CHAVANNI_IMAGE=ghcr.io/shantanugoel/chavanni:latest
```

If you build the image yourself, run `git pull --ff-only` and `docker compose up -d --build` instead.

## Update a source install

Stop Chavanni with Ctrl+C. Then, in the `chavanni` folder, run:

```bash
git fetch
git checkout "$(git describe --tags --abbrev=0 origin/main)"
uv sync --python 3.12
pnpm --dir frontend install --frozen-lockfile && pnpm --dir frontend build
uv run chavanni start
```

- **If you use systemd,** stop and start it with `systemctl --user stop chavanni-web chavanni-scheduler` and `systemctl --user start chavanni-web chavanni-scheduler`.
- **If you run the `main` branch,** replace the first two lines with `git checkout main && git pull --ff-only`. Don't move to a release until a newer one comes out: the current one may not open your data, even if it shows the same version number.

## Switch to another way of installing

For example, from Docker to the Mac app. You don't need to export anything: the new install finds your data by itself.

1. **Update the old install first.** An older Chavanni can't open data from a newer one.
2. **Stop and remove the old install.** Never run two at once.

   | You have | Do this |
   | --- | --- |
   | Mac app | Turn off **Start at login**, quit, then drag Chavanni to the Trash |
   | Linux `.deb` | Turn off **Start at login**, quit, then run `sudo apt remove chavanni` |
   | Linux `.tar.gz` | Quit, then run `~/.local/opt/chavanni/uninstall.sh` |
   | Docker | Run `docker compose down` |
   | Source | Press Ctrl+C |
   | Source with systemd | Run `systemctl --user disable --now chavanni-web chavanni-scheduler` |

3. **Install the new one** by following [Getting started](getting-started.md).

### After you switch

- **Signing in:** the app signs you in by itself. Docker asks for a one-time token: run `docker compose exec web chavanni auth bootstrap`, paste the token and create a passkey.
- **Start at login:** turn it on again in the new app.
- **AI apps and connected apps:** set them up again from **Settings → Connected apps & AI**.
- **Second backup folder:** Docker can't see it until you [add it to Docker](operations.md#second-backup-folder).
- **Docker on Linux:** if it can't write to your data folder, [set your user ID](getting-started.md#host-uidgid).

### If you chose your own data folders

The app looks for your data in two folders: `~/.local/share/chavanni` and `~/.config/chavanni`. If you told Docker or a source install to use others, stop Chavanni and move both folders there before you open the app. The second one holds the key to your saved passwords, so don't leave it behind.

If a folder with that name is already there, rename it first. Don't mix the two.

## Go back to an older version

An older version can't open your data after an update has changed it. [Restore the backup](operations.md#restoring-a-local-backup) that Chavanni made before the update.

## How database upgrades work

This part is for people who use the command line.

- **What upgrades the database:** `chavanni migrate` and the services that keep running (`start`, `web`, `scheduler`, `mcp`). Other commands refuse an out-of-date database and leave it as it is.
- **In scripts,** use `chavanni migrate --yes`. Without `--yes` it asks first.
- **Backups** go to `backups/pre-migration/` in the data folder. If only the app version changed, `chavanni start` and the apps save one in `backups/pre-upgrade/`.
- **If a step fails,** that step is undone and the message names the backup.
