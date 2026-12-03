"""On-demand, read-only valuation for exact same-day SPXW opening tickets."""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from zoneinfo import ZoneInfo

from starship_shared.trade_ticket import TradeTicketV1

ET = ZoneInfo("America/New_York")
MAX_AGE = timedelta(seconds=15)
MAX_SKEW = timedelta(seconds=5)
SOURCES = {"EDT": -4, "EST": -5, "CDT": -5, "CST": -6, "MDT": -6,
           "MST": -7, "PDT": -7, "PST": -8, "UTC": 0, "GMT": 0}


class QuoteUnavailable(ValueError):
    """Quote is not usable; messages may be shown without provider details."""


def _number(value: object) -> Decimal:
    try:
        result = Decimal(str(value))
        if result.is_finite():
            return result
    except (InvalidOperation, ValueError):
        pass
    raise QuoteUnavailable("Missing or invalid numeric quote data.")


def _osi(value: object) -> str:
    return re.sub(r"[ -]", "", str(value or "").strip().upper())


def _is_explicit_false(value: object) -> bool:
    """Do not confuse a broker's string "false" with a truthy flag."""
    return value is False or (isinstance(value, str) and value.strip().casefold() == "false")


def _side_time(value: object) -> datetime:
    try:
        clock, abbreviation, day = str(value).split()
        offset = SOURCES[abbreviation]
        return datetime.strptime(f"{day} {clock}", "%m-%d-%Y %H:%M:%S").replace(
            tzinfo=timezone(timedelta(hours=offset))
        ).astimezone(timezone.utc)
    except (ValueError, KeyError):
        raise QuoteUnavailable("E*TRADE did not provide usable bid and ask timestamps.") from None


def _ticket_contracts(ticket: TradeTicketV1, as_of: datetime) -> dict[str, tuple[str, int]]:
    if len(ticket.legs) not in (2, 4):
        raise QuoteUnavailable("Select an opening SPXW vertical or iron condor ticket.")
    result = {}
    for leg in ticket.legs:
        if (leg.security_type.upper() not in {"OPTN", "OPTION"}
            or leg.symbol.upper() != "SPXW"
            or leg.call_put not in ("CALL", "PUT")
            or leg.order_action not in ("BUY_OPEN", "SELL_OPEN")):
            raise QuoteUnavailable("Every leg must be an exact SPXW opening contract.")
        try:
            expiry = date(leg.expiry_year, leg.expiry_month, leg.expiry_day)
        except (TypeError, ValueError):
            raise QuoteUnavailable("The ticket is missing a confirmed expiration date.") from None
        if expiry != as_of.astimezone(ET).date():
            raise QuoteUnavailable("This live check only accepts today's SPXW expiry. Historical Replay is separate.")
        strike, qty = _number(leg.strike_price), _number(leg.quantity)
        milli = strike * 1000
        if not 0 < milli < 100000000 or milli != milli.to_integral_value() or qty < 1 or qty != qty.to_integral_value():
            raise QuoteUnavailable("The ticket has invalid strikes or quantities.")
        key = f"SPXW{expiry:%y%m%d}{leg.call_put[0]}{int(milli):08d}"
        if _osi(leg.osi_key) != key or key in result:
            raise QuoteUnavailable("Exact ticket contract IDs are missing, inconsistent, or duplicated.")
        symbol = f"SPXW:{expiry.year}:{expiry.month}:{expiry.day}:{leg.call_put}:{strike:f}"
        result[key] = (symbol, int(qty) * (-1 if leg.order_action == "SELL_OPEN" else 1))
    # Accept paired short credit spreads, not arbitrary or partial ticket legs.
    for right in ("P", "C"):
        pair = sorted((k, n) for k, (_, n) in result.items() if k[10] == right)
        if not pair:
            continue
        if len(pair) != 2 or pair[0][1] != -pair[1][1] or (pair[0][1] > 0) != (right == "P"):
            raise QuoteUnavailable("The ticket is not a balanced opening credit spread.")
    if len({abs(n) for _, n in result.values()}) != 1:
        raise QuoteUnavailable("All ticket legs must use the same contract quantity.")
    return result


def _price_snapshot(contracts, payload: dict, at: datetime) -> dict:
    response = payload.get("QuoteResponse")
    rows = response.get("QuoteData") if isinstance(response, dict) else None
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list) or len(rows) != len(contracts):
        raise QuoteUnavailable("E*TRADE did not return all requested contracts.")
    seen, times = set(), []
    mid = entry = close = Decimal(0)
    entry_available = close_available = True
    for row in rows:
        if not isinstance(row, dict) or row.get("quoteStatus") != "REALTIME":
            raise QuoteUnavailable("Real-time quotes are unavailable; no live estimate was published.")
        if not _is_explicit_false(row.get("ahFlag")):
            raise QuoteUnavailable("E*TRADE did not confirm a regular-session quote.")
        fields = row.get("All")
        if not isinstance(fields, dict):
            raise QuoteUnavailable("The quote response was missing required details.")
        key = _osi(fields.get("osiKey"))
        if key not in contracts or key in seen:
            raise QuoteUnavailable("A returned contract ID did not match the ticket exactly.")
        seen.add(key)
        if not _is_explicit_false(fields.get("adjustedFlag")) or _number(fields.get("optionMultiplier")) != 100:
            raise QuoteUnavailable("A returned contract may be adjusted or lacks the expected multiplier.")
        bid, ask = _number(fields.get("bid")), _number(fields.get("ask"))
        bid_size, ask_size = _number(fields.get("bidSize")), _number(fields.get("askSize"))
        if bid < 0 or ask <= 0 or bid > ask or any(s < 0 or s != s.to_integral_value() for s in (bid_size, ask_size)):
            raise QuoteUnavailable("A quote was crossed or invalid.")
        times += [_side_time(fields.get("bidTime")), _side_time(fields.get("askTime"))]
        _, quantity = contracts[key]
        short, size = quantity < 0, abs(quantity)
        has_bid, has_ask = bid > 0 and bid_size >= size, ask_size >= size
        mid += -quantity * 100 * (bid + ask) / 2
        entry += -quantity * 100 * (bid if short else ask)
        close += -quantity * 100 * (ask if short else bid)
        entry_available &= has_bid if short else has_ask
        close_available &= has_ask if short else has_bid
    oldest, newest = min(times), max(times)
    if newest > at or at - oldest > MAX_AGE:
        raise QuoteUnavailable("A bid or ask was stale or dated in the future.")
    if newest - oldest > MAX_SKEW:
        raise QuoteUnavailable("The option quotes were too far apart in time.")
    quantity = abs(next(iter(contracts.values()))[1])
    return {
        "capture_time": at.isoformat(timespec="seconds"),
        "oldest_quote_time": oldest.isoformat(timespec="seconds"),
        "quantity": quantity,
        "mid_usd": mid,
        "natural_open_usd": entry if entry_available else None,
        "natural_close_usd": close if close_available else None,
    }


def get_ticket_broker_quote(ticket: TradeTicketV1, *, client, clock=lambda: datetime.now(timezone.utc)) -> dict:
    contracts = _ticket_contracts(ticket, clock())
    payload = client.get_market_quotes([symbol for symbol, _ in contracts.values()])
    return _price_snapshot(contracts, payload, clock())
