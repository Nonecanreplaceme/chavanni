"""Write the GitHub release notes for a version: downloads first, then its CHANGELOG.md section.

Usage: python3 scripts/release_notes.py 0.5.0
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

REPO = "shantanugoel/chavanni"
ROOT = Path(__file__).resolve().parents[1]
DOCS = f"https://github.com/{REPO}/blob/main/docs"


def changelog_section(version: str, changelog: str) -> str:
    match = re.search(
        rf"^## \[?{re.escape(version)}\]?(?:\s+-\s+\d{{4}}-\d{{2}}-\d{{2}})?\s*$"
        r"(?P<section>.*?)(?=^## |\Z)",
        changelog,
        flags=re.MULTILINE | re.DOTALL,
    )
    if match is None:
        raise SystemExit(f"CHANGELOG.md has no section for {version}.")
    section = match.group("section").strip()
    if not re.search(r"^[-*] ", section, flags=re.MULTILINE):
        raise SystemExit(f"CHANGELOG.md section for {version} has no bulleted highlights.")
    return section


def asset_names(version: str) -> dict[str, str]:
    """The desktop files that a release carries, named as the desktop build scripts name them."""
    return {
        "mac": f"Chavanni-{version}-macos-arm64.dmg",
        "deb": f"Chavanni-{version}-linux-x86_64.deb",
        "tar": f"Chavanni-{version}-linux-x86_64.tar.gz",
    }


def release_notes(version: str, changelog: str) -> str:
    section = changelog_section(version, changelog)
    link = {
        kind: f"[{name}](https://github.com/{REPO}/releases/download/v{version}/{name})"
        for kind, name in asset_names(version).items()
    }
    return f"""## Download

| Your computer | Get this |
| --- | --- |
| Mac with an Apple chip (M1 or newer), macOS 13 or newer | {link["mac"]}<br>Open it and drag Chavanni to Applications. |
| Ubuntu 22.04 or newer, Debian or Linux Mint, with an Intel or AMD processor | {link["deb"]}<br>Double-click it to install. |
| Other Linux, with an Intel or AMD processor | {link["tar"]}<br>Extract it and run `./install.sh`. |
| Docker | `ghcr.io/{REPO}:{version}`<br>[Set it up with Docker Compose]({DOCS}/getting-started.md#docker-compose). |

**Updating the app?** Your data stays. On a Mac, click the menu bar icon and choose **Check for updates…**. On Linux, or on a Mac with 0.5.0 or older, quit Chavanni from its icon, install the new version over the old one, then open it.

**Updating Docker or a source install, or switching between them?** See [Update or switch]({DOCS}/updating.md).

## What's new

{section}
"""


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    sys.stdout.write(release_notes(sys.argv[1].removeprefix("v"), changelog))


if __name__ == "__main__":
    main()
