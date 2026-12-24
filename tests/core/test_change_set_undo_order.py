"""Undoing approved batches newest first must put the ledger back exactly, step by step."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw, write_tx
from chavanni.core.db.migrate import migrate
from chavanni.core.ingest.parsers.standard_statement import parse_standard_statement_dict
from chavanni.core.ingest.pipeline.commit import commit_import
from chavanni.core.ingest.pipeline.preview import preview_statement
from chavanni.core.ingest.pipeline.reread import reread_import_preview
from chavanni.core.ingest.pipeline.undo import reverse_import
from chavanni.core.review_queue import (
    ReviewConflictError,
    approve_review_item,
    enqueue_transaction_change_set,
    preview_review_item,
    undo_review_item,
)

ACTIVE = """
    SELECT * FROM ledger_events le WHERE event_type != 'REVERSAL' AND NOT EXISTS (
        SELECT 1 FROM ledger_events r
        WHERE r.event_type = 'REVERSAL' AND r.related_event_id = le.id
    ) ORDER BY trade_date, id
"""


def _world(tmp_path: Path) -> tuple[Config, Any, int]:
    """One import: two purchases of a share on the same day (100 then 200), then a part sale."""
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "config")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    with write_tx(conn):
        conn.execute(
            "INSERT INTO pans (pan, label, is_primary, created_at, pan_id) "
            "VALUES ('ABCDE1234F', 'Person A', 1, '2026-01-01T00:00:00+00:00', 'pan_a')"
        )
    common = {
        "account": "DEMO-1",
        "pan": "ABCDE1234F",
        "institution": "Demo Broker",
        "kind": "equity",
        "isin": "INE002A01018",
        "name": "Demo Shares",
        "fees": "0.00",
    }
    statement = {
        "format": "statement-v1",
        "events": [
            {**common, "event_type": kind, "trade_date": day, "quantity": qty, "price": price,
             "amount": amount}
            for kind, day, qty, price, amount in (
                ("BUY", "2024-04-10", "10", "100.00", "1000.00"),
                ("BUY", "2024-04-10", "10", "200.00", "2000.00"),
                ("SELL", "2024-05-10", "5", "300.00", "1500.00"),
            )
        ],
    }
    raw = json.dumps(statement).encode()
    sha = hashlib.sha256(raw).hexdigest()
    (cfg.imports_dir / sha).write_bytes(raw)
    preview = preview_statement(
        conn, parse_standard_statement_dict(statement), sha, "demo.statement-v1.json"
    )
    return cfg, conn, commit_import(conn, cfg, preview, raw).import_file_id


def _rows(conn: Any) -> list[tuple[Any, ...]]:
    """The rows in force in ledger order (same-day order decides which lot is sold first)."""
    fields = ("origin", "event_type", "trade_date", "quantity", "price", "amount", "fees")
    return [tuple(r[f] for f in fields) for r in conn.execute(ACTIVE)]


def _approve(conn: Any, cfg: Config, price: str, change: dict[str, Any] | None) -> int:
    """Approve one edit (or, without `change`, a deletion) of the purchase at `price`."""
    row = next(r for r in conn.execute(ACTIVE).fetchall() if r["price"] == price)
    fields = ("event_type", "trade_date", "quantity", "price", "amount", "fees")
    op: dict[str, Any] = {
        "op": "transaction_edit" if change else "transaction_delete",
        "event_id": row["id"],
        "expected": {f: row[f] for f in fields},
    }
    if change:
        op["changes"] = change
    receipt = enqueue_transaction_change_set(
        conn, changes=[op], producer="mcp_stdio", producer_label="Demo app"
    )
    item_id = int(
        conn.execute(
            "SELECT review_item_id FROM review_submissions WHERE id = ?", (receipt.submission_id,)
        ).fetchone()[0]
    )
    preview = preview_review_item(conn, cfg, item_id)
    approve_review_item(conn, cfg, item_id, preview_revision=preview["preview_revision"])
    return item_id


FIRST, SECOND = "100.00", "200.00"


@pytest.mark.parametrize(
    ("change_a", "change_b"),
    [
        pytest.param((FIRST, {"fees": "55"}), (FIRST, {"fees": "66"}), id="same row edited twice"),
        pytest.param((FIRST, {"fees": "55"}), (FIRST, None), id="edited row then deleted"),
        pytest.param((SECOND, {"fees": "55"}), (FIRST, {"fees": "66"}), id="two rows of one day"),
        pytest.param((SECOND, None), (FIRST, {"fees": "66"}), id="other row of the day deleted"),
    ],
)
def test_two_batches_undone_newest_first_restore_each_step(
    tmp_path: Path, change_a: tuple[str, Any], change_b: tuple[str, Any]
) -> None:
    cfg, conn, import_id = _world(tmp_path)
    try:
        before = _rows(conn)
        item_a = _approve(conn, cfg, *change_a)
        after_a = _rows(conn)
        item_b = _approve(conn, cfg, *change_b)
        with pytest.raises(ReviewConflictError):  # the later batch must be undone first
            undo_review_item(conn, item_a)

        undo_review_item(conn, item_b)
        assert _rows(conn) == after_a
        undo_review_item(conn, item_a)
        assert _rows(conn) == before

        # Nothing of the user's is left on the import: a re-read loses nothing, an undo takes it all.
        context = reread_import_preview(conn, cfg, import_id)[2]
        assert context is not None and context.lost_edits == ()
        reverse_import(conn, import_id)
        assert _rows(conn) == []
    finally:
        conn.close()
