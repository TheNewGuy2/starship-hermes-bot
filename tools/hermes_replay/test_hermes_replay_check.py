import subprocess
import sys
import unittest
from pathlib import Path

from hermes_replay_check import MARKER, check

def row(**changes):
    fields = dict(bar_close_ms=1000, bar=1, count=9, reason="TP_GIVEBACK",
        valuation="MODELED_CLOSE_DEBIT", entry_source="MODEL", entry_credit_pts="2.9",
        morph_pts=0, model_close_debit_pts=4, booked_debit_pts=4, implied_debit_pts=4,
        fee_usd_unit=5, point_value=100, qty=2, net_usd_unit=-115, net_usd_total=-230,
        equity_before=100000, equity_after=99770, settlement_proxy="NA")
    fields.update(changes)
    return "[2026-12-02T14:50:00-05:00]: " + MARKER + "|".join(f"{k}={v}" for k, v in fields.items())

class CheckTests(unittest.TestCase):
    def test_good_independent_model(self):
        result = check(["unrelated", row()])
        self.assertEqual(result["errors"], [])
        self.assertEqual(result["modeled_debits"], 1)

    def test_rule_sign_flip_not_a_booking_error(self):
        result = check([row(valuation="TIME_STOP_MULTIPLE", reason="TIME_STOP", booked_debit_pts="NA",
                            implied_debit_pts="2.32", net_usd_unit=53, net_usd_total=106, equity_after=100106)])
        self.assertEqual(result["errors"], [])
        self.assertEqual((result["rule_only"], result["model_sign_differences"]), (1, 1))

    def test_eod_is_not_market_settlement(self):
        result = check([row(valuation="PREVIOUS_CHART_CLOSE_INTRINSIC", reason="EOD_SETTLE", settlement_proxy=7370,
                            booked_debit_pts="1.2", net_usd_unit=165, net_usd_total=330, equity_after=100330)])
        self.assertEqual((result["errors"], result["intrinsic_proxies"]), ([], 1))

    def test_repeat_gap_and_out_of_order(self):
        for second in [row(), row(count=11, equity_before=99770, equity_after=99540),
                       row(count=10, bar_close_ms=999, equity_before=99770, equity_after=99540)]:
            with self.subTest(second=second):
                self.assertTrue(check([row(), second])["errors"])

    def test_same_bar_multiple_bookings_can_be_ordered(self):
        self.assertEqual(check([row(), row(count=10, equity_before=99770, equity_after=99540)])["errors"], [])

    def test_equity_quantity_fee_and_valuation_errors(self):
        for changes in [dict(equity_after=99770.01), dict(qty=1), dict(fee_usd_unit=0),
                        dict(model_close_debit_pts="NA"), dict(booked_debit_pts="NA"),
                        dict(qty="NaN"), dict(unexpected_field=1)]:
            with self.subTest(changes=changes):
                self.assertTrue(check([row(**changes)])["errors"])

    def test_no_exits_cannot_pass(self):
        result = check(["These logs contain no bookings."])
        self.assertEqual(result["events"], 0)
        self.assertTrue(result["errors"])

    def test_cli(self):
        cmd = [sys.executable, str(Path(__file__).with_name("hermes_replay_check.py")), "-"]
        self.assertEqual(subprocess.run(cmd, input=row(), text=True, capture_output=True).returncode, 0)
        self.assertEqual(subprocess.run(cmd, input="", text=True, capture_output=True).returncode, 1)
