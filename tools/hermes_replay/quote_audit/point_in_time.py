"""Offline as-of selection for normalized quote snapshots and withdrawals.

A vendor adapter must supply exchange order time and first knowable time.
For bar-derived snapshots, availability is no earlier than interval completion.
Selection does not estimate IV or interpolate through unavailable data.
"""
from bisect import bisect_right
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime

from quote_benchmark import Contract, Quote, aggregate, aware


@dataclass(frozen=True)
class Observation:
    contract: Contract
    observed_at: datetime
    available_at: datetime
    quote: Quote | None  # None represents an explicit withdrawal.


class QuoteHistory:
    def __init__(self, observations):
        grouped = defaultdict(list)
        for row in observations:
            if (not aware(row.observed_at) or not aware(row.available_at)
                    or row.observed_at > row.available_at):
                raise ValueError("invalid observation clocks")
            if row.quote is not None and (
                row.quote.contract != row.contract
                or not all(aware(t) and t <= row.observed_at
                           for t in (row.quote.bid_at, row.quote.ask_at))
            ):
                raise ValueError("quote identity or side clocks contradict observation")
            grouped[row.contract].append(row)

        self._timeline = {}
        for contract, rows in grouped.items():
            times, states = [], []
            latest = None
            conflict = False
            for row in sorted(rows, key=lambda x: x.available_at):
                if latest is None or row.observed_at > latest.observed_at:
                    latest, conflict = row, False
                elif row.observed_at == latest.observed_at and row.quote != latest.quote:
                    conflict = True
                else:
                    continue  # Duplicate or an old update delivered out of order.
                times.append(row.available_at)
                states.append((latest, conflict))
            self._timeline[contract] = times, states

    def snapshot(self, contracts, *, at):
        if not aware(at):
            raise ValueError("decision time must be timezone-aware")
        selected = []
        for contract in contracts:
            times, states = self._timeline.get(contract, ((), ()))
            i = bisect_right(times, at) - 1
            if i < 0:
                raise ValueError("no quote knowable at decision time")
            row, conflict = states[i]
            if conflict:
                raise ValueError("ambiguous same-time updates")
            if row.quote is None:
                raise ValueError("latest known quote was withdrawn")
            selected.append(row)
        return tuple(selected)

    def price(self, legs, *, at, max_age, max_skew):
        legs = tuple(legs)
        rows = self.snapshot((leg.contract for leg in legs), at=at)
        values = aggregate(legs, (row.quote for row in rows), at=at,
                           status="historical", max_age=max_age, max_skew=max_skew)
        return values, rows
