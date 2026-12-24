"""Performance-path regressions: single-pass checkpoints must equal per-date full replays."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

from chavanni.core.analytics.overview import compute_overview
from chavanni.core.analytics.returns import (
    _portfolio_values_on_dates,
    _sample_dates,
    twr_and_series,
)
from chavanni.core.clock import today_ist
from chavanni.core.config import Config
from chavanni.core.db.connect import connect_rw, write_tx
from chavanni.core.db.migrate import migrate
from chavanni.core.ledger.cache import LedgerCache
from chavanni.core.ledger.engine import load_ledger, price_on, replay_checkpoints, replay_lots
from chavanni.core.ledger.models import ZERO, Ledger
from chavanni.core.seed_demo import seed_demo_data


def _seeded(tmp_path: Path) -> tuple[Config, Ledger]:
    cfg = Config.load(data_dir=tmp_path / "data", config_dir=tmp_path / "cfg")
    cfg.ensure_dirs()
    migrate(cfg.db_path)
    conn = connect_rw(cfg.db_path)
    seed_demo_data(conn)
    # Add a mid-history split on a held stock so checkpoints straddle a corporate action.
    row = conn.execute("SELECT id FROM instruments WHERE ticker = 'INFY'").fetchone()
    split_day = (today_ist() - timedelta(days=400)).isoformat()
    with write_tx(conn):
        conn.execute(
            "INSERT OR IGNORE INTO corporate_actions (instrument_id, action_kind, ex_date, ratio_num, ratio_den, "
            "source, created_at) VALUES (?, 'SPLIT', ?, '2', '1', 'manual', ?)",
            (row["id"], split_day, datetime.now(UTC).isoformat()),
        )
    ledger = load_ledger(conn)
    conn.close()
    return cfg, ledger


def _reference_value_on(ledger: Ledger, d: date) -> tuple[Decimal, Decimal]:
    """The original O(D x E) per-date algorithm, kept here as the oracle."""
    rep = replay_lots(ledger, as_of=d)
    val = cost_total = ZERO
    trade_px: dict[int, tuple[date, Decimal]] = {}
    for ev in ledger.events:
        if ev.trade_date <= d and ev.price > ZERO and ledger.accounts[ev.account_id].status != "superseded":
            prev = trade_px.get(ev.instrument_id)
            if prev is None or ev.trade_date >= prev[0]:
                trade_px[ev.instrument_id] = (ev.trade_date, ev.price)
    for lot in rep.open_lots:
        if lot.remaining_units <= ZERO:
            continue
        cost = lot.remaining_cost + lot.remaining_fees
        if lot.cost_known:  # "invested" counts only what is known to have been paid (#13)
            cost_total += cost
        pt = price_on(ledger, lot.instrument_id, d)
        if pt is not None:
            val += lot.remaining_units * pt.price
        else:
            val += cost
    for state in rep.cash_balances.values():
        val += state.balance
        cost_total += state.total_contributions - state.total_withdrawals
    return val, cost_total


def test_checkpoints_match_full_replay_per_date(tmp_path: Path) -> None:
    _, ledger = _seeded(tmp_path)
    first = min(ev.trade_date for ev in ledger.events)
    dates = _sample_dates(first - timedelta(days=10), ledger.as_of, {ev.trade_date for ev in ledger.events})
    cps = replay_checkpoints(ledger, dates)
    for i, d in enumerate(dates):
        rep = replay_lots(ledger, as_of=d)
        for key, units in rep.units_by_acc_inst.items():
            got = cps[key][i][0] if key in cps else ZERO
            assert got == units, (d, key, got, units)


def test_single_pass_values_match_reference(tmp_path: Path) -> None:
    _, ledger = _seeded(tmp_path)
    first = min(ev.trade_date for ev in ledger.events)
    dates = _sample_dates(first, ledger.as_of, {ev.trade_date for ev in ledger.events})
    fast = _portfolio_values_on_dates(ledger, dates)
    for d, got in zip(dates, fast, strict=True):
        assert got == _reference_value_on(ledger, d), d


def test_twr_max_points_only_thins_series(tmp_path: Path) -> None:
    _, ledger = _seeded(tmp_path)
    start = date(2000, 1, 1)
    full = twr_and_series(ledger, start, ledger.as_of)
    thin = twr_and_series(ledger, start, ledger.as_of, max_points=20)
    assert full.twr_pct == thin.twr_pct
    assert len(thin.points) <= 21
    assert thin.points[0] == full.points[0] and thin.points[-1] == full.points[-1]


def test_ledger_cache_reuses_and_invalidates_on_commit(tmp_path: Path) -> None:
    cfg, _ = _seeded(tmp_path)
    cache = LedgerCache(cfg.db_path)
    try:
        a = cache.get()
        assert cache.get() is a  # reused while DB unchanged
        conn = connect_rw(cfg.db_path)
        with write_tx(conn):
            conn.execute("UPDATE pans SET label = 'Renamed' WHERE is_primary = 1")
        conn.close()
        b = cache.get()
        assert b is not a
        assert any(p.label == "Renamed" for p in b.pans.values())
    finally:
        cache.close()


class _CountedRows(list):
    """Ledger rows that count how often all of them are read."""

    reads = 0

    def __iter__(self):
        self.reads += 1
        return super().__iter__()


def test_summary_reads_the_ledger_as_often_for_many_holdings_as_for_few(tmp_path: Path) -> None:
    """One read of all rows per holding made Summary take minutes with a large ledger (#279)."""
    today = today_ist()

    def reads(holdings: int) -> int:
        cfg = Config.load(
            data_dir=tmp_path / f"data{holdings}", config_dir=tmp_path / f"cfg{holdings}"
        )
        cfg.ensure_dirs()
        migrate(cfg.db_path)
        conn = connect_rw(cfg.db_path)
        now = datetime.now(UTC).isoformat()
        with write_tx(conn):
            conn.execute(
                "INSERT INTO pans (pan, label, is_primary, created_at) "
                "VALUES ('ABCDE1234F', 'Me', 1, ?)",
                (now,),
            )
            account = conn.execute(
                "INSERT INTO accounts (kind, institution, external_id, owner_pan, created_at) "
                "VALUES ('demat', 'Test Broker', 'D1', 'ABCDE1234F', ?)",
                (now,),
            ).lastrowid
            for n in range(holdings):
                share = conn.execute(
                    "INSERT INTO instruments (kind, isin, ticker, exchange, name) "
                    "VALUES ('equity', ?, ?, 'NSE', ?)",
                    (f"INE{n:06d}010", f"TST{n}", f"Test {n} Ltd"),
                ).lastrowid
                conn.execute(
                    "INSERT INTO prices (instrument_id, as_of, source, price) "
                    "VALUES (?, ?, 'nse_bhavcopy', '100')",
                    (share, (today - timedelta(days=1)).isoformat()),
                )
                for side, days_ago, units in (("BUY", 700, 10), ("SELL", 2, 4)):
                    conn.execute(
                        "INSERT INTO ledger_events (event_type, account_id, instrument_id, "
                        "trade_date, quantity, price, amount, source_kind, dedup_key, created_at) "
                        "VALUES (?, ?, ?, ?, ?, '100', ?, 'manual', ?, ?)",
                        (
                            side,
                            account,
                            share,
                            (today - timedelta(days=days_ago)).isoformat(),
                            str(units if side == "BUY" else -units),
                            str(units * 100),
                            f"{side}-{n}",
                            now,
                        ),
                    )
        ledger = load_ledger(conn)
        rows = ledger.events = _CountedRows(ledger.events)
        data = compute_overview(
            ledger, conn, cfg, pan=None, bucket="all", period="ALL", today=today
        )
        conn.close()
        assert data.net_worth == Decimal(600 * holdings)
        return rows.reads

    assert reads(24) == reads(3)
