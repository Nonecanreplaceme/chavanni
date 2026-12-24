"""The name of the page files, which tells an open tab that it is older than the server."""

from __future__ import annotations

from pathlib import Path

import pytest

from chavanni.web.routes import spa


def test_page_build_is_the_one_that_a_reload_would_get(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(spa, "STATIC_DIR", tmp_path)
    assert spa.page_build() is None  # not built, or being built
    index = tmp_path / "index.html"
    for build in ("0a1b2c3d", "ffff0000"):  # built again while the server runs
        index.write_text(f'<head><meta name="chavanni-build" content="{build}"></head>')
        assert spa.page_build() == build
    index.write_text("<head></head>")
    assert spa.page_build() is None
