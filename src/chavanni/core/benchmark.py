"""The Nifty 50 price sources and what figures from each are called."""

from __future__ import annotations

TRI_SOURCE = "mfapi_nifty50_tri"  # an index fund's NAV, which follows the total return index
PRICE_INDEX_SOURCE = "yahoo_nse"  # index points, without dividends

_LABELS = {
    TRI_SOURCE: "Nifty 50 TRI",
    PRICE_INDEX_SOURCE: "Nifty 50 (no dividends)",
}


def benchmark_label(source: str) -> str:
    return _LABELS.get(source, "Nifty 50")
