"""The feed that offers a new version to the Mac app, and the settings that read it."""

from __future__ import annotations

import base64
import plistlib
import subprocess
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from chavanni.core import install_kind

ROOT = Path(__file__).resolve().parents[2]
SPARKLE = "{http://www.andymatuschak.org/xml-namespaces/sparkle}"


def _write_appcast(dmg: Path, signature: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "mac_appcast.py"), "v9.8.7", str(dmg)],
        input=signature,
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.fixture
def dmg(tmp_path: Path) -> Path:
    path = tmp_path / "update.dmg"
    path.write_bytes(b"x" * 1234)
    return path


def test_the_feed_offers_the_file_that_the_release_carries(
    dmg: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    signature = base64.b64encode(b"s" * 64).decode()
    result = _write_appcast(dmg, f"{signature}\n")
    assert result.returncode == 0, result.stderr

    item = ET.fromstring(result.stdout).find("channel/item")
    assert item is not None
    assert item.findtext(f"{SPARKLE}version") == "9.8.7"
    enclosure = item.find("enclosure")
    assert enclosure is not None
    monkeypatch.setattr(install_kind, "update_kind", lambda: "mac")
    assert enclosure.get("url") == install_kind.update_download_url("9.8.7")
    assert enclosure.get("length") == "1234"
    assert enclosure.get(f"{SPARKLE}edSignature") == signature

    plist = plistlib.loads((ROOT / "desktop/macos/Info.plist.template").read_bytes())
    assert item.findtext(f"{SPARKLE}minimumSystemVersion") == plist["LSMinimumSystemVersion"]


@pytest.mark.parametrize("signature", ["", "not base64", base64.b64encode(b"short").decode()])
def test_a_release_without_a_real_signature_stops(dmg: Path, signature: str) -> None:
    result = _write_appcast(dmg, signature)
    assert result.returncode != 0
    assert "signature" in result.stderr


def test_the_mac_app_checks_updates_with_a_real_key_and_only_when_asked() -> None:
    plist = plistlib.loads((ROOT / "desktop/macos/Info.plist.template").read_bytes())
    assert len(base64.b64decode(plist["SUPublicEDKey"], validate=True)) == 32
    assert plist["SUVerifyUpdateBeforeExtraction"] is True
    assert plist["SUEnableAutomaticChecks"] is False
    assert plist["SUFeedURL"] == f"{install_kind.GITHUB_URL}/releases/latest/download/appcast.xml"
