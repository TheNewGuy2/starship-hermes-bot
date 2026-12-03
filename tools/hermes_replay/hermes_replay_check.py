"""Check one ordered TradingView Hermes Replay log; no broker or network use."""
import argparse
from decimal import Decimal as D
import json
import re
import sys

MARKER = "HERMES_REPLAY_V1|"
NUMBER = re.compile(r"-?\d{1,18}(?:\.\d{1,8})?\Z")
VAL = {
    "MODELED_CLOSE_DEBIT", "PREVIOUS_CHART_CLOSE_INTRINSIC",
    "BREACH_LOSS_RULE", "TIME_STOP_MULTIPLE", "LEGACY_TP_MULTIPLE",
}
FIELDS = set("""bar_close_ms bar count reason valuation entry_source entry_credit_pts
morph_pts model_close_debit_pts booked_debit_pts implied_debit_pts fee_usd_unit
point_value qty net_usd_unit net_usd_total equity_before equity_after settlement_proxy""".split())

def near(a, b):
    # The log rounds to eight decimals; tolerate less than one cent, never a cent.
    return abs(a - b) < D("0.01")

def read_row(line):
    """A copied TradingView timestamp/level prefix is allowed; fields remain strict."""
    pairs = [field.partition("=") for field in line.split(MARKER, 1)[1].strip().split("|")]
    row = {k: v for k, sep, v in pairs if sep}
    if len(row) != len(pairs) or set(row) != FIELDS:
        raise ValueError("missing, unknown, repeated or malformed fields")
    if not row["reason"] or row["valuation"] not in VAL:
        raise ValueError("invalid exit reason or valuation")
    return row

def number(row, field, optional=False):
    value = row[field]
    if value == "NA" and optional:
        return None
    if not NUMBER.fullmatch(value):
        raise ValueError(f"invalid {field}")
    return D(value)

def check(lines):
    results = {"events": 0, "modeled_debits": 0, "intrinsic_proxies": 0,
               "rule_only": 0, "model_sign_differences": 0, "errors": []}
    previous = None
    for lineno, line in enumerate(lines, 1):
        if MARKER not in line:
            continue
        results["events"] += 1
        try:
            r = read_row(line)
            t, bar, count, qty = (number(r, f) for f in ("bar_close_ms", "bar", "count", "qty"))
            if min(t, count, qty) <= 0 or bar < 0 or any(n != int(n) for n in (t, bar, count, qty)):
                raise ValueError("invalid timestamp, bar, count or quantity")
            credit, morph, fee, multiplier, unit, total, before, after = (
                number(r, f) for f in ("entry_credit_pts", "morph_pts", "fee_usd_unit",
                    "point_value", "net_usd_unit", "net_usd_total", "equity_before", "equity_after")
            )
            model, debit, _implied, proxy = (number(r, f, True) for f in (
                "model_close_debit_pts", "booked_debit_pts", "implied_debit_pts", "settlement_proxy"
            ))
            if multiplier <= 0 or fee < 0:
                raise ValueError("invalid fee or point value")
        except ValueError as exc:
            results["errors"].append(f"line {lineno}: {exc}")
            continue
        errors = []
        if previous is not None:
            pt, pbar, pc, peq = previous
            if t < pt or bar < pbar or count != pc + 1 or ((bar == pbar) != (t == pt)):
                errors.append("out-of-order, missing or repeated event")
            if not near(before, peq):
                errors.append("equity discontinuity between events")
        previous = t, bar, count, after
        if not near(unit * qty, total):
            errors.append("quantity times per-unit P&L differs from booking")
        if not near(after - before, total):
            errors.append("equity change differs from booking")
        value = r["valuation"]
        if value in ("MODELED_CLOSE_DEBIT", "PREVIOUS_CHART_CLOSE_INTRINSIC"):
            eod = value == "PREVIOUS_CHART_CLOSE_INTRINSIC"
            inconsistent_model = not eod and (model is None or debit != model)
            if debit is None or debit < 0 or inconsistent_model or (eod and proxy is None):
                errors.append("missing or inconsistent direct valuation evidence")
            elif not near((credit + morph - debit) * multiplier - fee, unit):
                errors.append("direct debit and fees differ from per-unit P&L")
            elif not errors:
                results["intrinsic_proxies" if eod else "modeled_debits"] += 1
        elif not errors:
            results["rule_only"] += 1
            if model is not None:
                model_net = (credit + morph - model) * multiplier - fee
                if abs(model_net) >= D("0.01") and abs(unit) >= D("0.01") and model_net * unit < 0:
                    results["model_sign_differences"] += 1
        results["errors"].extend(f"line {lineno}: {error}" for error in errors)
    if not results["events"]:
        results["errors"].append("no Hermes exit rows: this cannot validate booked P&L")
    return results

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", help="Text copied from Pine Logs, oldest to newest; - for stdin")
    args = parser.parse_args()
    if args.log == "-":
        result = check(sys.stdin)
    else:
        with open(args.log, encoding="utf-8-sig") as file:
            result = check(file)
    print(json.dumps(result, indent=2))
    return int(bool(result["errors"]))

if __name__ == "__main__":
    raise SystemExit(main())
