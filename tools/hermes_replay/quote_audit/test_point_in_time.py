"""Synthetic controls; no vendor entitlement or trade fills."""
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
import unittest

from point_in_time import Observation, QuoteHistory
from quote_benchmark import Contract, Leg, Quote

T = datetime(2022, 2, 2, 14, 39, tzinfo=timezone.utc)
S = timedelta(seconds=1)
P = Contract("SPXW", date(2022, 2, 2), "P", D("4510"))
W = replace(P, strike=D("4500"))


def obs(contract=P, *, observed=T, available=None, bid=".45", ask=".55"):
    return Observation(contract, observed, observed if available is None else available,
                       Quote(contract, D(bid), D(ask), observed, observed, 4, 4, "historical"))


class PointInTime(unittest.TestCase):
    def snap(self, rows, at=T, contract=P):
        return QuoteHistory(rows).snapshot([contract], at=at)[0]

    def test_quote_at_boundary_is_included_and_next_tick_is_not(self):
        now, future = obs(), obs(observed=T + S, bid=".5")
        self.assertEqual(self.snap([future, now]), now)
        self.assertEqual(self.snap([future, now], T + S), future)

    def test_earlier_exchange_stamp_cannot_bypass_late_release(self):
        delayed = obs(observed=T - S, available=T + S)
        with self.assertRaisesRegex(ValueError, "no quote knowable"):
            self.snap([delayed])
        self.assertEqual(self.snap([delayed], T + S), delayed)

    def test_late_old_update_cannot_replace_newer_state(self):
        old = obs(observed=T - S, available=T + S, bid=".1")
        self.assertEqual(self.snap([old, obs()], T + S), obs())

    def test_withdrawal_blocks_stale_fallback_and_survives_late_old_update(self):
        remove = Observation(P, T, T, None)
        old = obs(observed=T - S, available=T + S)
        with self.assertRaisesRegex(ValueError, "withdrawn"):
            self.snap([obs(observed=T - 2 * S), remove, old], T + S)
        fresh = obs(observed=T + 2 * S)
        self.assertEqual(self.snap([remove, fresh], T + 2 * S), fresh)

    def test_duplicate_is_safe_but_conflict_blocks_until_next_update(self):
        now, conflict = obs(), obs(available=T + S, bid=".1")
        self.assertEqual(self.snap([now, now, conflict]), now)
        for rows in ([now, conflict], [conflict, now]):
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                self.snap(rows, T + S)
        fresh = obs(observed=T + 2 * S)
        self.assertEqual(self.snap([now, conflict, fresh], T + 2 * S), fresh)

    def test_same_strike_wrong_root_does_not_fill_gap(self):
        with self.assertRaisesRegex(ValueError, "no quote knowable"):
            self.snap([obs(replace(P, root="SPXO"))])

    def test_wrong_clocks_or_mismatched_identity_rejected(self):
        for row in (replace(obs(), available_at=T - S),
                    replace(obs(), available_at=T.replace(tzinfo=None)),
                    replace(obs(), observed_at=T - S),
                    replace(obs(), contract=W)):
            with self.subTest(row=row), self.assertRaises(ValueError):
                QuoteHistory([row])
        with self.assertRaisesRegex(ValueError, "timezone"):
            self.snap([obs()], T.replace(tzinfo=None))

    def test_package_returns_knowable_provenance_and_applies_age_skew(self):
        wing = obs(W, observed=T - S, bid=".10", ask=".15")
        legs = [Leg(P, -1), Leg(W, 1)]
        book = QuoteHistory([obs(), wing, obs(W, observed=T + S)])
        values, rows = book.price(legs, at=T, max_age=2 * S, max_skew=S)
        self.assertEqual(rows, (obs(), wing))
        self.assertEqual(values["natural_entry_credit_usd"], D("30"))
        with self.assertRaisesRegex(ValueError, "stale"):
            book.price(legs, at=T, max_age=0 * S, max_skew=S)
        with self.assertRaisesRegex(ValueError, "aligned"):
            book.price(legs, at=T, max_age=2 * S, max_skew=0 * S)

    def test_crossed_latest_quote_rejected_without_fallback(self):
        book = QuoteHistory([obs(observed=T - S), obs(bid=".60")])
        with self.assertRaisesRegex(ValueError, "crossed"):
            book.price([Leg(P, -1)], at=T, max_age=2 * S, max_skew=S)


if __name__ == "__main__":
    unittest.main()
