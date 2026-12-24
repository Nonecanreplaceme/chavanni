"""One entry added on several dates at once (issue #234)."""

from __future__ import annotations

import sqlite3
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from chavanni.core.ledger.engine import load_ledger
from tests.tax.test_epf_and_sgb import ORIGIN, PAN, _client, _setup

FEB, MAR = "2025-02-05", "2025-03-05"


def _add(client: TestClient, **over: object):
    body: dict[str, object] = {
        "pan": PAN, "kind": "epf", "name": "My EPF", "account_external_id": "EPF-1",
        "event_type": "CONTRIBUTION", "trade_date": "2025-01-05", "amount": "7200",
        "employee_amount": "3600", "employer_amount": "3600",
    }
    return client.post("/api/manual-events", json={**body, **over}, headers=ORIGIN)


def _rows(conn: sqlite3.Connection) -> list[tuple[str, Decimal]]:
    return [(ev.trade_date.isoformat(), ev.amount) for ev in load_ledger(conn).listed_events]


def test_every_date_gets_the_entry_and_a_retry_adds_nothing(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    with _client(cfg, conn) as client:
        sent = {"more_dates": [FEB, MAR], "save_key": "0123456789abcdef0123456789abcdef"}
        first = _add(client, **sent)
        assert first.status_code == 200, first.text
        assert _rows(conn) == [(day, Decimal("7200")) for day in ("2025-01-05", FEB, MAR)]
        assert _add(client, **sent).json() == first.json()
        assert len(_rows(conn)) == 3

        # After one of them is deleted, the same request must not bring it back.
        event_id = first.json()["event_ids"][1]
        assert client.delete(f"/api/events/{event_id}", headers=ORIGIN).status_code == 200
        assert _add(client, **sent).status_code == 409
        assert len(_rows(conn)) == 2
    conn.close()


@pytest.mark.parametrize(
    "bad",
    [
        {"more_dates": [FEB, "2025-02-30"]},
        {"more_dates": [FEB, "2999-01-05"]},
        {"more_dates": [FEB, FEB]},
        {"more_dates": ["2025-01-05"]},
        {"more_dates": [FEB], "event_type": "WITHDRAWAL", "employee_amount": None, "employer_amount": None},
        {
            "more_dates": [FEB], "kind": "equity", "name": "Made Up Ltd", "event_type": "BUY",
            "quantity": "1", "price": "7200", "employee_amount": None, "employer_amount": None,
        },
    ],
)
def test_one_wrong_date_or_kind_saves_nothing(tmp_path: Path, bad: dict[str, object]) -> None:
    cfg, conn = _setup(tmp_path)
    with _client(cfg, conn) as client:
        response = _add(client, **bad)
        assert response.status_code == 400, response.text
        assert _rows(conn) == []
    conn.close()


def test_a_deposit_cannot_mature_before_its_earliest_date(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    deposit = {
        "kind": "fixed_deposit", "name": "Sample FD", "account_external_id": "FD-1",
        "employee_amount": None, "employer_amount": None, "trade_date": MAR,
    }
    with _client(cfg, conn) as client:
        assert _add(client, **deposit, more_dates=[FEB], fd_maturity_date="2025-02-01").status_code == 400
        assert _add(client, **deposit, more_dates=[FEB], fd_maturity_date="2026-02-05").status_code == 200
        assert sorted(_rows(conn))[0][0] == FEB
    conn.close()


def test_each_row_names_its_account(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path)
    with _client(cfg, conn) as client:
        saved = _add(client).json()
        detail = client.get(f"/api/holdings/{saved['instrument_id']}").json()
        assert [ev["account_id"] for ev in detail["events"]] == [saved["account_id"]]
    conn.close()
