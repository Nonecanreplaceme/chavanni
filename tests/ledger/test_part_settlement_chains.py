"""Issue #200: part-settled units go after several bonuses and splits, and across a merger.

A broker purchase of 10 Jan is only partly in the demat on the 11 Jan statement. The next statement,
after the corporate actions, proves how many of those units were the broker's own.
All PANs, names and statements are made up. The totals of the first two tests are worked out by hand;
the random families work out theirs the way a company does: one rounding of the whole holding.
"""

from __future__ import annotations

import random
from decimal import Decimal as D
from itertools import permutations
from pathlib import Path

import pytest

from chavanni.core.ledger.account_links import set_account_link
from chavanni.core.ledger.corporate_actions import create_action, parse_draft
from chavanni.core.ledger.engine import compute_reconcile
from tests.ledger.test_demat_statement_balances import (
    _add_demat,
    _import,
    _ledger,
    _lot_units,
    _statement_spec,
    _total_units,
)
from tests.support.corporate_action_world import PAN_A, World
from tests.support.statement_import_helpers import chavanni_file

DEMAT = "1208160011111111"
OLD = ("INE000A01011", "OLD Ltd")
NEW = ("INE000B01019", "NEW Ltd")


def _family(path: Path, *, buy: int, statements, actions, order=None, sale=None):
    """Import the purchase and the statements, then record the actions; `MERGER` leads to NEW Ltd.

    A statement after the merger lists NEW Ltd. Dates are (month, day) of 2025.
    """
    w = World(path)
    _add_demat(w, DEMAT)
    ids = {share: w.instrument("equity", share[1], share[0]) for share in (OLD, NEW)}
    merged_on = next((day for kind, day, *_ in actions if kind == "MERGER"), None)

    def share_on(day: tuple[int, int]) -> tuple[str, str]:
        return NEW if merged_on is not None and day >= (1, merged_on) else OLD

    trades = [("BUY", (1, 10), buy)] + ([("SELL", (1, sale[0]), sale[1])] if sale else [])
    rows = []
    for side, day, units in trades:
        isin, name = share_on(day)
        rows.append(
            ("Broker", PAN_A, "equity", isin, "", name, side, f"2025-01-{day[1]}", units, 100, 100 * units, 0)
        )
    files = [(chavanni_file(rows), "broker.csv", None)]
    for (month, day), units in statements:
        isin, name = share_on((month, day))
        spec, model = _statement_spec(
            f"s{month}-{day}", f"{day:02d}-{month:02d}-2025", "11111111", isin, name, units
        )
        files.append((spec["raw"], spec["name"], model))
    for i in order or range(len(files)):
        _import(w, *files[i])
    accounts = {r[0]: int(r[1]) for r in w.conn.execute("SELECT external_id, id FROM accounts")}
    set_account_link(w.conn, accounts["Broker"], accounts[DEMAT])
    for kind, day, num, den in actions:
        target = {"new_isin": NEW[0], "new_instrument_id": ids[NEW]} if kind == "MERGER" else {}
        merged = merged_on is not None and day > merged_on
        create_action(
            w.conn,
            parse_draft(
                instrument_id=ids[NEW if merged else OLD],
                action_kind=kind,
                ex_date=f"2025-01-{day}",
                ratio_num=str(num),
                ratio_den=str(den),
                **target,
            ),
        )
    return w, *_ledger(w)


def _check(ledger, rep, *, buy: int, total: int, at_broker: int | None = None) -> None:
    assert _total_units(ledger, rep) == D(total)
    if at_broker is not None:
        assert _lot_units(ledger, rep, "Broker") == D(at_broker)
        # What is left in the demat is the holding from before: no part-settled unit stays.
        assert _lot_units(ledger, rep, DEMAT) == D(total - at_broker)
    known = sum((lot.remaining_cost for lot in rep.open_lots if lot.cost_known), D("0"))
    assert abs(known - D(100 * buy)) < D("1e-9")
    assert all(row.status == "match" for row in compute_reconcile(ledger)), compute_reconcile(ledger)


@pytest.mark.parametrize("order", list(permutations(range(4))))
def test_rounded_bonus_then_two_more_in_any_import_order(tmp_path: Path, order):
    """4 old units and 2 bought: 6 earn 2 (2:5) = 8, 8 more (1:1) = 16, and 32 more (2:1) = 48.

    The broker's 2 earn nothing at first, then 2 = 4, and 8 more = 12.
    """
    w, ledger, rep = _family(
        tmp_path,
        buy=2,
        statements=[((1, 1), 4), ((1, 11), 6), ((1, 31), 48)],
        actions=[("BONUS", 16, 2, 5), ("BONUS", 23, 1, 1), ("BONUS", 25, 2, 1)],
        order=order,
    )
    _check(ledger, rep, buy=2, total=48, at_broker=12)
    assert all(lot.remaining_units == lot.remaining_units.to_integral_value() for lot in rep.open_lots)
    w.conn.close()


@pytest.mark.parametrize(
    ("old", "buy", "part", "actions", "total", "at_broker"),
    [
        # 15 earn 22 = 37, 55 = 92, 30 = 122. Broker: 8 + 12 = 20, + 30 = 50, + 16 = 66.
        (7, 8, 5, [("BONUS", 13, 3, 2), ("BONUS", 19, 3, 2), ("BONUS", 24, 1, 3)], 122, 66),
        # 17 earn 25 = 42, x3 = 126, x3 = 378. Broker: 12 + 18 = 30, x9 = 270.
        (5, 12, 3, [("BONUS", 27, 3, 2), ("BONUS", 28, 2, 1), ("BONUS", 29, 2, 1)], 378, 270),
        # 6 earn 2 = 8, x2 = 16, x3 = 48. Broker: 2 earn 0, x6 = 12.
        (4, 2, 2, [("BONUS", 16, 2, 5), ("BONUS", 23, 1, 1), ("BONUS", 25, 2, 1)], 48, 12),
        # 7 earn 3 = 10, x5 = 50, x3 = 150. Broker: 2 + 1 = 3, x15 = 45.
        (5, 2, 1, [("BONUS", 18, 1, 2), ("SPLIT", 20, 5, 1), ("BONUS", 21, 2, 1)], 150, 45),
        # A merger alone, one new share for two: 10 become 5, all the broker's.
        (0, 10, 6, [("MERGER", 20, 1, 2)], 5, 5),
        # 1:1 bonus first: 20 become 10.
        (0, 10, 6, [("BONUS", 15, 1, 1), ("MERGER", 20, 1, 2)], 10, 10),
        # 9 become 15.75, so 15; the broker's 8 become 14.
        (1, 8, 5, [("MERGER", 13, 7, 4)], 15, 14),
        # 13 become 7.8, so 7, x3 = 21. Broker: 10 become 6, x3 = 18.
        (3, 10, 9, [("MERGER", 24, 3, 5), ("BONUS", 28, 2, 1)], 21, 18),
        # 12 earn 4 = 16, become 10.67, so 10, x2 = 20. Broker: 5 + 2 = 7, 4.67 so 4, x2 = 8.
        (7, 5, 5, [("BONUS", 13, 2, 5), ("MERGER", 17, 2, 3), ("SPLIT", 25, 2, 1)], 20, 8),
        # All 6 of the 11 Jan statement were older units: (6 + 10) / 2 = 8, and nothing goes.
        (6, 10, 0, [("MERGER", 20, 1, 2)], 8, 5),
    ],
)
def test_chains_worked_by_hand(tmp_path: Path, old, buy, part, actions, total, at_broker):
    first = [((1, 1), old)] if old else []
    w, ledger, rep = _family(
        tmp_path,
        buy=buy,
        statements=[*first, ((1, 11), old + part), ((1, 31), total)],
        actions=actions,
    )
    _check(ledger, rep, buy=buy, total=total, at_broker=at_broker)
    w.conn.close()


def test_merger_page_leaves_out_released_units(tmp_path: Path):
    """The demat had nothing of its own, so the merger only turned the broker's 10 into 5."""
    w, ledger, rep = _family(
        tmp_path,
        buy=10,
        statements=[((1, 11), 6), ((1, 31), 5)],
        actions=[("MERGER", 20, 1, 2)],
    )
    effects = [e for e in rep.share_action_effects if e.action_kind == "MERGER"]
    assert [(e.units_before, e.units_after, e.cost_before) for e in effects] == [(D(10), D(5), D(1000))]
    w.conn.close()


def test_sale_before_the_second_statement(tmp_path: Path):
    """2 old + 11 bought earn 5 (2:5) = 18; 14 sold leave 4.

    First in, first out sells one unit of the 11 Jan balance, so a bonus share stands in for it.
    """
    w, ledger, rep = _family(
        tmp_path,
        buy=11,
        statements=[((1, 1), 2), ((1, 11), 9), ((1, 31), 4)],
        actions=[("BONUS", 17, 2, 5)],
        sale=(21, 14),
    )
    assert _total_units(ledger, rep) == D(4)
    assert all(row.status == "match" for row in compute_reconcile(ledger)), compute_reconcile(ledger)
    w.conn.close()


_RATIOS = {
    "BONUS": [(1, 1), (1, 2), (1, 3), (2, 1), (3, 2), (2, 5)],
    "SPLIT": [(2, 1), (5, 1)],
    "MERGER": [(1, 1), (1, 2), (2, 1), (2, 3), (3, 5), (7, 4)],
}


@pytest.mark.parametrize("merger", [False, True])
@pytest.mark.parametrize("chunk", range(4))
def test_random_chains(tmp_path: Path, chunk: int, merger: bool):
    for number in range(8):
        rng = random.Random(f"{chunk}-{number}-{merger}")
        old, buy = rng.randint(0, 7), rng.randint(1, 12)
        part = rng.randint(1, buy)
        days = sorted(rng.sample(range(13, 31), 3))
        merged = rng.randrange(3) if merger else None
        total, at_broker, actions = old + buy, buy, []
        for i, day in enumerate(days):
            kind = "MERGER" if i == merged else rng.choice(["BONUS", "BONUS", "SPLIT"])
            num, den = rng.choice(_RATIOS[kind])
            actions.append((kind, day, num, den))
            kept = 1 if kind == "BONUS" else 0
            total = kept * total + total * num // den
            at_broker = kept * at_broker + at_broker * num // den
        first = [((1, 1), old)] if old else []
        folder = tmp_path / str(number)
        folder.mkdir()
        w, ledger, rep = _family(
            folder,
            buy=buy,
            statements=[*first, ((1, 11), old + part), *([((1, 31), total)] if total else [])],
            actions=actions,
        )
        if total:
            _check(ledger, rep, buy=buy, total=total)
        w.conn.close()
