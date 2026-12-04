"""Offline price benchmark. No broker adapter, orders, or implicit fallbacks."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Literal

D = Decimal


@dataclass(frozen=True)
class Contract:
    root: str
    expiry: date
    right: Literal["P", "C"]
    strike: D
    multiplier: int = 100


@dataclass(frozen=True)
class Leg:
    contract: Contract
    contracts: int  # Signed position quantity: negative for short legs.


@dataclass(frozen=True)
class Quote:
    contract: Contract
    bid: D
    ask: D
    bid_at: datetime
    ask_at: datetime
    bid_size: int
    ask_size: int
    status: Literal["realtime", "historical", "delayed"]


def aware(t):
    return t.tzinfo is not None and t.utcoffset() is not None


def aggregate(legs, quotes, *, at, status, max_age, max_skew):
    """Return signed entry credit / close debit; all values in total USD.

    The midpoint is a reference, not the broker's mark. Natural prices
    estimate crossing the single-leg spreads, not a complex-order fill.
    A zero bid is admissible for a midpoint but not a sale-side estimate.
    """
    if not aware(at) or status not in ("realtime", "historical") or min(max_age, max_skew) < timedelta(0):
        raise ValueError("invalid benchmark settings")
    positions = list(legs)
    if not positions or any(type(l.contracts) is not int or not l.contracts for l in positions):
        raise ValueError("need nonzero signed integer quantities")
    contracts = {l.contract for l in positions}
    if len(contracts) != len(positions):
        raise ValueError("duplicate position contract")
    if len({(c.root, c.expiry, c.multiplier) for c in contracts}) != 1:
        raise ValueError("mixed root, expiry, or multiplier")
    if any(c.right not in ("P", "C") or c.multiplier <= 0 or not c.strike.is_finite() or c.strike <= 0 for c in contracts):
        raise ValueError("invalid contract terms")
    by_contract = {}
    for q in quotes:
        if q.contract in by_contract:
            raise ValueError("duplicate quote contract")
        by_contract[q.contract] = q
    if by_contract.keys() != contracts:
        raise ValueError("quotes must match exactly the active contracts")
    stamps = []
    mid = D(0)
    natural_entry = D(0)
    natural_close = D(0)
    entry_available = close_available = True
    for l in positions:
        q = by_contract[l.contract]
        if q.status != status or not all(aware(t) and timedelta(0) <= at-t <= max_age for t in (q.bid_at,q.ask_at)):
            raise ValueError("stale, delayed, future, or incompatible quote")
        if any(not p.is_finite() for p in (q.bid,q.ask)) or q.bid < 0 or q.ask <= 0 or q.bid > q.ask:
            raise ValueError("invalid or crossed bid/ask")
        if min(q.bid_size,q.ask_size) < 0:
            raise ValueError("invalid quote size")
        stamps.extend((q.bid_at,q.ask_at))
        n = abs(l.contracts)
        dollars = -l.contracts * l.contract.multiplier
        mid += dollars * (q.bid+q.ask)/2
        is_short = l.contracts < 0
        natural_entry += dollars * (q.bid if is_short else q.ask)
        natural_close += dollars * (q.ask if is_short else q.bid)
        has_bid = q.bid > 0 and q.bid_size >= n
        has_ask = q.ask_size >= n
        entry_available &= has_bid if is_short else has_ask
        close_available &= has_ask if is_short else has_bid
    if max(stamps)-min(stamps) > max_skew:
        raise ValueError("legs or sides not aligned in time")
    return {
        "mid_signed_value_usd": mid,
        "natural_entry_credit_usd": natural_entry if entry_available else None,
        "natural_close_debit_usd": natural_close if close_available else None,
    }


def pnl(*, opening_credit_usd, closing_debit_usd, fees_usd):
    if any(not v.is_finite() for v in (opening_credit_usd,closing_debit_usd,fees_usd)) or fees_usd < 0:
        raise ValueError("invalid cash flows")
    return opening_credit_usd - closing_debit_usd - fees_usd
