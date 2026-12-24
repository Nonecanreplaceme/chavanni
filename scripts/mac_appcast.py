"""Write appcast.xml, which tells the Mac app where a new version is and how to check it.

Usage: sign_update -p Chavanni-0.5.0-macos-arm64.dmg | python3 scripts/mac_appcast.py 0.5.0 DMG
"""

from __future__ import annotations

import base64
import binascii
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

from release_notes import REPO, asset_names

SPARKLE = "http://www.andymatuschak.org/xml-namespaces/sparkle"
MIN_MACOS = "13.0"


def appcast(version: str, dmg_size: int, signature: str) -> str:
    try:
        is_signature = len(base64.b64decode(signature, validate=True)) == 64
    except binascii.Error:
        is_signature = False
    if not is_signature:
        raise SystemExit("The signature is not an Ed25519 signature in base64.")

    ET.register_namespace("sparkle", SPARKLE)
    release = f"https://github.com/{REPO}/releases"
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "Chavanni"
    item = ET.SubElement(channel, "item")
    ET.SubElement(item, "title").text = f"Chavanni {version}"
    ET.SubElement(item, "link").text = f"{release}/tag/v{version}"
    ET.SubElement(item, f"{{{SPARKLE}}}version").text = version
    ET.SubElement(item, f"{{{SPARKLE}}}shortVersionString").text = version
    ET.SubElement(item, f"{{{SPARKLE}}}minimumSystemVersion").text = MIN_MACOS
    ET.SubElement(
        item,
        "enclosure",
        {
            "url": f"{release}/download/v{version}/{asset_names(version)['mac']}",
            "length": str(dmg_size),
            "type": "application/octet-stream",
            f"{{{SPARKLE}}}edSignature": signature,
        },
    )
    ET.indent(rss)
    return f'<?xml version="1.0" encoding="utf-8"?>\n{ET.tostring(rss, encoding="unicode")}\n'


def main() -> None:
    if len(sys.argv) != 3:
        raise SystemExit(__doc__)
    size = Path(sys.argv[2]).stat().st_size
    sys.stdout.write(appcast(sys.argv[1].removeprefix("v"), size, sys.stdin.read().strip()))


if __name__ == "__main__":
    main()
