"""Zero-leak synthetic recipe contribution tests (issue #211)."""

from __future__ import annotations

import base64
import io
from pathlib import Path

import openpyxl
import pytest

from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw
from chavanni.core.db.migrate import migrate
from chavanni.core.ingest.pipeline.commit import commit_import
from chavanni.core.ingest.pipeline.preview import preview_import
from chavanni.core.ingest.recipes import (
    GITHUB_RECIPE_ISSUE_URL,
    ContributionUnsafeError,
    build_contribution_for_import,
    extract_safe_contribution_spec,
    install_user_recipe,
)

SAMPLE_PAN = "ABCDE1234F"

CANARIES = [
    "Secret Canary Holdings Pvt Ltd",
    "INE999Z99999",
    "SECRETCANARY",
    "ORD-CANARY-778899",
    "FOLIO-CANARY-554433",
    "987654.32",
    "12345.67",
    "19-11-2023",
    "Private Canary Remark",
    "My Secret Personal Account",
    SAMPLE_PAN,
]


def _setup(tmp_path: Path):
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    return cfg, connect_rw(cfg.db_path)


def _assert_zero_canaries(generated, is_xlsx: bool = False) -> None:
    blobs = [
        generated.recipe_toml,
        generated.sample_preview_text,
        generated.issue_url,
    ]
    raw_sample = base64.b64decode(generated.sample_base64)
    if is_xlsx:
        wb = openpyxl.load_workbook(io.BytesIO(raw_sample), data_only=True)
        for ws in wb.worksheets:
            for row in ws.iter_rows(values_only=True):
                blobs.append(" ".join(str(c) for c in row if c is not None))
        wb.close()
    else:
        blobs.append(raw_sample.decode("utf-8"))

    combined = "\n".join(blobs)
    for canary in CANARIES:
        assert canary not in combined, f"Leaked canary '{canary}' into contribution output!"
    assert generated.issue_url == GITHUB_RECIPE_ISSUE_URL
    assert "account_name" not in generated.recipe_toml
    assert "default_account" not in generated.recipe_toml
    assert "instruments" not in generated.recipe_toml


def test_contribute_csv_zero_canary_leak_and_roundtrip_on_clean_db(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path / "owner")
    _cfg_clean, conn_clean = _setup(tmp_path / "clean")
    try:
        source_csv = (
            b"Trade Date,Stock Name,Symbol,ISIN,Side,Qty,Price,Amount,Brokerage,Order Ref,Remark,Status\n"
            b"19-11-2023,Secret Canary Holdings Pvt Ltd,SECRETCANARY,INE999Z99999,BUY,80,12345.67,987654.32,125.00,ORD-CANARY-778899,Private Canary Remark,Executed\n"
            b"19-11-2023,Secret Canary Holdings Pvt Ltd,SECRETCANARY,INE999Z99999,SELL,10,12345.67,123456.70,25.00,ORD-CANARY-778899,Private Canary Remark,Cancelled\n"
        )
        mapping = {
            "file_kind": "csv",
            "columns": [
                "Trade Date",
                "Stock Name",
                "Symbol",
                "ISIN",
                "Side",
                "Qty",
                "Price",
                "Amount",
                "Brokerage",
                "Order Ref",
                "Remark",
                "Status",
            ],
            "fields": [
                "date",
                "name",
                "ticker",
                "isin",
                "type",
                "quantity",
                "price",
                "amount",
                "fees",
                "transaction_id",
                "ignore",
                "ignore",
            ],
            "kind": "shares_etf",
            "account_name": "My Secret Personal Account",
            "date_order": "dmy",
            "type_source": "column",
            "amount_basis": "before_charges",
            "words": {"BUY": "buy", "SELL": "sell"},
            "status_words": {"Status": {"Executed": "use", "Cancelled": "leave_out"}},
        }
        prev = preview_import(conn, source_csv, "canary.csv", mapping=mapping)
        res = commit_import(
            conn,
            cfg,
            prev,
            source_csv,
            pan_confirmations={prev.accounts[0].account_key: SAMPLE_PAN},
        )
        generated = build_contribution_for_import(
            conn,
            cfg,
            res.import_file_id,
            broker="CanaryTestBroker",
            report_name="Equity Export",
            download_hint="Reports -> Equity -> CSV",
        )
        _assert_zero_canaries(generated, is_xlsx=False)

        # Load exported recipe on a clean empty DB and run preview_import on generated sample!
        install_user_recipe(conn_clean, generated.recipe_toml.encode("utf-8"))
        sample_bytes = base64.b64decode(generated.sample_base64)
        clean_prev = preview_import(conn_clean, sample_bytes, generated.sample_filename)
        assert clean_prev.recipe is not None
        assert clean_prev.recipe.id == generated.recipe_id
        assert clean_prev.new_count >= 2
    finally:
        conn.close()
        conn_clean.close()


def test_contribute_xlsx_zero_canary_leak_and_roundtrip_on_clean_db(tmp_path: Path) -> None:
    cfg, conn = _setup(tmp_path / "owner_x")
    _cfg_clean, conn_clean = _setup(tmp_path / "clean_x")
    try:
        wb = openpyxl.Workbook()
        ws = wb.active
        assert ws is not None
        ws.title = "Folio Trades"
        ws.append(["Date", "Folio", "Scheme", "ISIN", "Type", "Units", "NAV", "Amount"])
        ws.append(
            [
                "19-11-2023",
                "FOLIO-CANARY-554433",
                "Secret Canary Holdings Pvt Ltd",
                "INF999Z99998",
                "Purchase",
                "100",
                "123.45",
                "12345.00",
            ]
        )
        buf = io.BytesIO()
        wb.save(buf)
        wb.close()
        raw_xlsx = buf.getvalue()

        mapping = {
            "file_kind": "excel",
            "sheet": "Folio Trades",
            "columns": ["Date", "Folio", "Scheme", "ISIN", "Type", "Units", "NAV", "Amount"],
            "fields": ["date", "account", "name", "isin", "type", "quantity", "price", "amount"],
            "kind": "mutual_fund",
            "account_name": "My Secret Personal Account",
            "date_order": "dmy",
            "type_source": "column",
            "amount_basis": "before_charges",
            "words": {"Purchase": "buy"},
        }
        prev = preview_import(conn, raw_xlsx, "canary_mf.xlsx", mapping=mapping)
        res = commit_import(
            conn,
            cfg,
            prev,
            raw_xlsx,
            pan_confirmations={prev.accounts[0].account_key: SAMPLE_PAN},
        )
        generated = build_contribution_for_import(
            conn,
            cfg,
            res.import_file_id,
            broker="CanaryMFBroker",
            report_name="MF Sheet",
        )
        _assert_zero_canaries(generated, is_xlsx=True)

        install_user_recipe(conn_clean, generated.recipe_toml.encode("utf-8"))
        sample_bytes = base64.b64decode(generated.sample_base64)
        clean_prev = preview_import(conn_clean, sample_bytes, generated.sample_filename)
        assert clean_prev.recipe is not None
        assert clean_prev.recipe.id == generated.recipe_id
        assert clean_prev.new_count >= 2
    finally:
        conn.close()
        conn_clean.close()


def test_contribute_refuses_unsafe_headings_and_words() -> None:
    base = {
        "file_kind": "csv",
        "columns": ["Date", "ISIN", "Type", "Qty", "Price"],
        "fields": ["date", "isin", "type", "quantity", "price"],
        "kind": "shares_etf",
        "date_order": "dmy",
        "type_source": "column",
        "words": {"BUY": "buy"},
    }
    for unsafe_heading in (
        "Account ABCDE1234F",
        "user@example.com",
        "Client 12345678",
        "=CMD()",
        "Folio ••••9988",
    ):
        bad = {**base, "columns": ["Date", unsafe_heading, "Type", "Qty", "Price"]}
        with pytest.raises(ContributionUnsafeError):
            extract_safe_contribution_spec(bad)

    for unsafe_word in ("BUY1234", "=SUM(A1)", "ABCDE1234F", "user@example.com"):
        bad = {**base, "words": {unsafe_word: "buy"}}
        with pytest.raises(ContributionUnsafeError):
            extract_safe_contribution_spec(bad)
