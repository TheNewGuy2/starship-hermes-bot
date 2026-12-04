"""Synthetic payoff controls, not actual positions or prices."""
from dataclasses import replace
from datetime import date
from decimal import Decimal as D
import unittest

from quote_benchmark import Contract, Leg, pnl
from settlement import settlement_debit

DATE = date(2024, 1, 3)
GEOMETRY = [Leg(Contract("SPXW", DATE, right, D(strike)), qty)
            for right, strike, qty in [("P", 4975, -1), ("P", 4950, 1),
                                       ("C", 5025, -1), ("C", 5045, 1)]]


class Settlement(unittest.TestCase):
    def debit(self, fixing=D("5032.25"), legs=GEOMETRY, root="SPXW", expiry=DATE):
        return settlement_debit(legs, fixing=fixing, root=root, expiry=expiry)

    def test_fractional_fixing_only_leaves_short_call_intrinsic(self):
        self.assertEqual(self.debit(), D("725"))
        self.assertEqual([self.debit(legs=[leg]) for leg in GEOMETRY], [D(0), D(0), D(725), D(0)])

    def test_hypothetical_expiry_is_separate_from_a_midday_close(self):
        self.assertEqual(pnl(opening_credit_usd=D(300), closing_debit_usd=self.debit(),
                             fees_usd=D(5)), D(-430))
        self.assertEqual(pnl(opening_credit_usd=D(300), closing_debit_usd=D(200),
                             fees_usd=D(5)), D(95))

    def test_wings_cap_signed_intrinsic(self):
        for fixing, liability in [("4900", "2500"), ("4975", "0"), ("5025", "0"), ("5100", "2000")]:
            with self.subTest(fixing=fixing):
                self.assertEqual(self.debit(D(fixing)), D(liability))
        reversed_legs = [replace(leg, contracts=-2 * leg.contracts) for leg in GEOMETRY]
        self.assertEqual(self.debit(D("5100"), legs=reversed_legs), D("-4000"))

    def test_refuses_wrong_root_or_date_or_bad_fixing(self):
        for kwargs in (dict(root="SPXO"), dict(expiry=date(2024, 1, 4)), dict(fixing=D("NaN")),
                       dict(legs=[GEOMETRY[0], GEOMETRY[0]])):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                self.debit(**kwargs)
