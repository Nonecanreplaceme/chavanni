"""Ways out of an import that went wrong: retry, read again, know what an undo loses. Made-up data."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal
from pathlib import Path

from chavanni.core.ingest.pipeline import commit_import, preview_import
from chavanni.core.ledger.mutations import edit_event
from tests.ingest.test_import_guidance import (
    INFY,
    ORIGIN,
    PAN,
    REL,
    client_for,
    setup,
    units,
    zerodha,
)

ONE_BUY = zerodha(("RELIANCE", REL, "2026-04-10", "buy", "10", "1600.00", "A1"))
OTHER_BUY = zerodha(("INFY", INFY, "2026-04-12", "buy", "5", "1800.00", "B1"))


def _import(conn, cfg, raw: bytes, name: str):
    prev = preview_import(conn, raw, name)
    return commit_import(
        conn, cfg, prev, raw, pan_confirmations={u.account_key: PAN for u in prev.unconfirmed_accounts}
    )


def _commit_body(client, raw: bytes) -> dict:
    prev = client.post(
        "/api/imports/preview", files={"file": ("a.csv", raw, "text/csv")}, headers=ORIGIN
    )
    assert prev.status_code == 200, prev.text
    return {
        "preview_token": prev.json()["preview_token"],
        "pan_confirmations": {u["account_key"]: PAN for u in prev.json()["unconfirmed_accounts"]},
    }


def test_a_commit_sent_again_after_a_lost_answer_gets_the_same_answer(tmp_path: Path) -> None:
    cfg, conn = setup(tmp_path)
    with client_for(cfg, conn) as client:
        body = _commit_body(client, ONE_BUY)

        def send(payload):
            return client.post("/api/imports/commit", json=payload, headers=ORIGIN)

        with ThreadPoolExecutor(2) as pool:
            first, second = pool.map(send, [body, body])
        assert first.status_code == second.status_code == 200, (first.text, second.text)
        assert first.json() == second.json()
        assert first.json()["inserted_events"] == 1

        # Other answers can't change what was already added, so the reply must not claim they did.
        changed = send({**body, "include_conflicts": True}).json()
        assert changed["already_imported"] is True and changed["inserted_events"] == 0
        assert changed["import_file_id"] == first.json()["import_file_id"]
        assert units(conn) == Decimal("10")
        assert conn.execute("SELECT count(*) FROM import_files").fetchone()[0] == 1

        # Once the import is undone, "1 row added" is no longer true.
        import_id = first.json()["import_file_id"]
        undone = client.post(f"/api/imports/{import_id}/reverse", headers=ORIGIN)
        assert undone.status_code == 200, undone.text
        late = send(body)
        assert late.status_code == 400 and late.json()["detail"]["code"] == "preview_outdated"
    conn.close()


def test_an_expired_preview_is_told_apart_so_the_app_can_read_the_file_again(tmp_path: Path) -> None:
    cfg, conn = setup(tmp_path)
    with client_for(cfg, conn) as client:
        gone = client.post(
            "/api/imports/commit", json={"preview_token": "gone"}, headers=ORIGIN
        )
        assert gone.status_code == 400
        assert gone.json()["detail"]["code"] == "preview_outdated"
    conn.close()


def test_reread_works_with_the_file_itself_when_no_copy_was_saved(tmp_path: Path) -> None:
    cfg, conn = setup(tmp_path)
    res = _import(conn, cfg, ONE_BUY, "a.csv")
    (cfg.imports_dir / res.file_sha256).unlink()
    url = f"/api/imports/{res.import_file_id}/reread"
    with client_for(cfg, conn) as client:
        other = client.post(url, files={"file": ("a.csv", OTHER_BUY, "text/csv")}, headers=ORIGIN)
        assert other.status_code == 400, other.text

        prev = client.post(url, files={"file": ("a.csv", ONE_BUY, "text/csv")}, headers=ORIGIN)
        assert prev.status_code == 200, prev.text
        assert prev.json()["reread"]["nothing_changes"] is True
        done = client.post(
            "/api/imports/commit",
            json={"preview_token": prev.json()["preview_token"]},
            headers=ORIGIN,
        )
        assert done.status_code == 200, done.text
    assert units(conn) == Decimal("10")
    conn.close()


def test_lost_edits_lists_only_this_imports_edits_and_changes_nothing(tmp_path: Path) -> None:
    cfg, conn = setup(tmp_path)
    edited = _import(conn, cfg, ONE_BUY, "a.csv")
    untouched = _import(conn, cfg, OTHER_BUY, "b.csv")
    row = conn.execute(
        "SELECT id FROM ledger_events WHERE import_file_id = ?", (edited.import_file_id,)
    ).fetchone()[0]
    edit_event(conn, int(row), quantity="12", price="1600.00", amount="19200.00")

    def rows() -> int:
        return conn.execute("SELECT count(*) FROM ledger_events").fetchone()[0]

    before = rows()
    with client_for(cfg, conn) as client:

        def lost(import_file_id: int):
            return client.get(f"/api/imports/{import_file_id}/lost-edits", headers=ORIGIN)

        assert lost(untouched.import_file_id).json() == []
        (entry,) = lost(edited.import_file_id).json()
        assert entry["kind"] == "edit" and "Reliance" in entry["instrument"].title()
        assert rows() == before and units(conn) == Decimal("12")

        # The warning is true: the undo takes the edited row away.
        undone = client.post(f"/api/imports/{edited.import_file_id}/reverse", headers=ORIGIN)
        assert undone.status_code == 200, undone.text
        assert units(conn) == Decimal("0")
    conn.close()
