import unittest
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

from quote_benchmark import Contract, Leg, Quote, aggregate, pnl


class Benchmark(unittest.TestCase):
    def setUp(self):
        self.at = datetime(2022, 2, 2, 14, 39, tzinfo=timezone.utc)
        # Synthetic quote fixture, not exchange data or actual fills.
        spec = [("P", 4510, -1, ".45", ".55"), ("P", 4500, 1, ".10", ".15"),
                ("C", 4635, -1, ".50", ".60"), ("C", 4645, 1, ".10", ".15")]
        self.legs = []
        self.quotes = []
        for right,k,n,b,a in spec:
            c = Contract("SPXW",date(2022,2,2),right,D(k))
            self.legs.append(Leg(c,n))
            self.quotes.append(Quote(c,D(b),D(a),self.at,self.at,4,4,"historical"))

    def run_bench(self, legs=None, quotes=None):
        return aggregate(self.legs if legs is None else legs, self.quotes if quotes is None else quotes,
                         at=self.at,status="historical",max_age=timedelta(seconds=10),max_skew=timedelta(seconds=3))

    def test_mid_and_natural_are_not_fills(self):
        v = self.run_bench()
        self.assertEqual(v,dict(mid_signed_value_usd=D(80),natural_entry_credit_usd=D(65),natural_close_debit_usd=D(95)))
        self.assertEqual(pnl(opening_credit_usd=D(65),closing_debit_usd=D(95),fees_usd=D(5)),D(-35))

    def test_quantity_is_applied_once(self):
        self.assertEqual(self.run_bench([replace(l,contracts=l.contracts*2) for l in self.legs])["mid_signed_value_usd"],D(160))

    def test_one_open_side(self):
        self.assertEqual(self.run_bench(self.legs[:2],self.quotes[:2])["natural_close_debit_usd"],D(45))

    def test_zero_bid_and_insufficient_size_do_not_claim_natural_fill(self):
        q = self.quotes[:]
        q[1] = replace(q[1],bid=D(0),ask_size=0)
        v = self.run_bench(quotes=q)
        self.assertEqual(v["mid_signed_value_usd"],D(85))
        self.assertIsNone(v["natural_close_debit_usd"])
        self.assertIsNone(v["natural_entry_credit_usd"])

    def test_rejects_missing_and_duplicate(self):
        for q in (self.quotes[:-1],self.quotes+[self.quotes[-1]]):
            with self.assertRaises(ValueError):
                self.run_bench(quotes=q)

    def test_rejects_same_strike_wrong_root(self):
        q = self.quotes[:]
        q[0] = replace(q[0], contract=replace(q[0].contract,root="SPXO"))
        with self.assertRaises(ValueError):
            self.run_bench(quotes=q)

    def test_rejects_stale_future_asynchronous_delayed_or_crossed(self):
        for patch in (dict(bid_at=self.at-timedelta(seconds=11)),
                      dict(ask_at=self.at+timedelta(seconds=1)),
                      dict(ask_at=self.at-timedelta(seconds=4)),
                      dict(status="delayed"),
                      dict(bid=D(99))):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.run_bench(quotes=[replace(self.quotes[0],**patch),*self.quotes[1:]])


if __name__ == "__main__":
    unittest.main()
