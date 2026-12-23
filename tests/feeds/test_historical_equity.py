"""Price history from Yahoo: failures are shown, and a split never gives a wrong price."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D
from pathlib import Path

import httpx
import pytest
from tests.support.corporate_action_world import World

from chavanni.core.db.connect import write_tx
from chavanni.core.feeds.historical_equity import (
    HistoryUnavailableError,
    sync_historical_equity_prices,
)
from chavanni.core.feeds.nse_bhavcopy import BhavcopyRow, _upsert_latest
from chavanni.core.ledger.corporate_actions import create_action, parse_draft

TODAY = date(2026, 12, 10)


@pytest.fixture
def world(tmp_path: Path) -> Iterator[World]:
    w = World(tmp_path)
    yield w
    w.conn.close()


def _share(world: World, ticker: str = "ALPHA", isin: str | None = "INE000A01011") -> int:
    iid = world.instrument("equity", f"{ticker} Ltd", isin)
    with write_tx(world.conn):
        world.conn.execute("UPDATE instruments SET ticker = ? WHERE id = ?", (ticker, iid))
    return iid


def _ts(day: date) -> int:
    return int(datetime(day.year, day.month, day.day, 5, tzinfo=UTC).timestamp())


def _yahoo(start: date, closes_until: dict[date, float], splits: dict[date, int]) -> httpx.Response:
    """Weekly closes, given as Yahoo does: per unit of today."""
    days, closes, day = [], [], start
    while day <= TODAY:
        days.append(_ts(day))
        closes.append(next(px for until, px in sorted(closes_until.items()) if day <= until))
        day += timedelta(days=7)
    events = {str(_ts(d)): {"date": _ts(d), "numerator": n, "denominator": 1} for d, n in splits.items()}
    result = {
        "timestamp": days,
        "indicators": {"quote": [{"close": closes}]},
        "events": {"splits": events},
    }
    return httpx.Response(200, json={"chart": {"result": [result]}})


def _sync(world: World, answer: httpx.Response, **kwargs) -> tuple[dict, int]:
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        asked.append(str(request.url))
        return answer

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        return sync_historical_equity_prices(world.conn, http, as_of=TODAY, **kwargs), len(asked)


def _history(world: World, iid: int) -> dict[date, D]:
    return {
        date.fromisoformat(r[0]): D(r[1])
        for r in world.conn.execute(
            "SELECT as_of, price FROM prices WHERE instrument_id = ? AND source = 'yahoo_historical'",
            (iid,),
        )
    }


def _price_file(world: World, day: date, isin: str, price: str, ticker: str = "ALPHA") -> None:
    _upsert_latest(world.conn, [BhavcopyRow(day, ticker, "EQ", isin, D(price), D(price))])


def test_nothing_loaded_is_a_failure(world: World) -> None:
    world.buy(world.acc_a, _share(world), "2025-01-06", "10", "1000")
    with pytest.raises(HistoryUnavailableError):
        _sync(world, httpx.Response(429))
    # Yahoo not knowing a ticker is an answer.
    assert _sync(world, httpx.Response(404))[0]["failed_tickers"] == ["ALPHA"]


def test_history_is_still_loaded_after_a_week_of_daily_prices(world: World) -> None:
    """The daily price file filled in a few days before the history could be loaded."""
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-06", "10", "1000")
    for n in range(8):
        _price_file(world, TODAY - timedelta(days=n), "INE000A01011", "150")
    answer = _yahoo(date(2025, 1, 1), {date.max: 120.0}, {})
    assert _sync(world, answer, only_gaps=True)[0]["synced_instruments"] == 1
    assert min(_history(world, iid)) == date(2025, 1, 1)
    assert _sync(world, answer, only_gaps=True)[1] == 0


SPLIT_DAY = date(2025, 6, 16)
# A 2:1 split and a 4:1 bonus on one day: 10 units for 1. Yahoo's closes count both, its event one.
SAME_DAY = _yahoo(date(2025, 1, 1), {date.max: 930.0}, {SPLIT_DAY: 2})


def test_split_and_bonus_on_one_day(world: World) -> None:
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-08", "10", "93000")
    _price_file(world, TODAY, "INE000A01011", "930")
    _sync(world, SAME_DAY)
    # Bought at 9,300, so 1,860 can't have been the price: no price is better than that one.
    assert min(_history(world, iid)) >= SPLIT_DAY

    for kind, num in (("SPLIT", "2"), ("BONUS", "4")):
        draft = parse_draft(
            instrument_id=iid, action_kind=kind, ex_date=SPLIT_DAY.isoformat(), ratio_num=num, ratio_den="1"
        )
        create_action(world.conn, draft)
    # The time without prices is asked for again, now with the recorded actions.
    _sync(world, SAME_DAY, only_gaps=True)
    history = _history(world, iid)
    assert min(history) == date(2025, 1, 1)
    assert {px for day, px in history.items() if day < SPLIT_DAY} == {D("9300")}
    assert {px for day, px in history.items() if day >= SPLIT_DAY} == {D("930")}


def test_an_old_isin_gets_no_price_from_after_its_split(world: World) -> None:
    """10 shares from before a 10:1 split aren't worth 10 of today's: the units are still the old ones."""
    old = _share(world)
    world.buy(world.acc_a, old, "2025-01-08", "10", "11000")
    _price_file(world, TODAY, "INE000A01029", "120")
    answer = _yahoo(date(2025, 1, 1), {date.max: 110.0}, {SPLIT_DAY: 10})
    _sync(world, answer)
    history = _history(world, old)
    assert max(history) < SPLIT_DAY
    assert set(history.values()) == {D("1100")}


def test_current_isin_keeps_prices_from_after_a_bonus(world: World) -> None:
    iid = _share(world)
    world.buy(world.acc_a, iid, "2025-01-08", "10", "2200")
    _price_file(world, TODAY, "INE000A01011", "120")
    _sync(world, _yahoo(date(2025, 1, 1), {date.max: 110.0}, {SPLIT_DAY: 2}))
    history = _history(world, iid)
    assert history[date(2025, 1, 1)] == D("220")
    assert max(history) > TODAY - timedelta(days=7)
