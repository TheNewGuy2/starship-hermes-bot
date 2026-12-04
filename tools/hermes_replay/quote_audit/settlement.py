"""Cash-settled option payoff at an explicitly supplied official fixing."""
from decimal import Decimal

ZERO = Decimal(0)


def settlement_debit(legs, *, fixing, root, expiry):
    """Signed dollars owed; negative is cash received. Never use a quote here."""
    if not fixing.is_finite() or fixing <= ZERO:
        raise ValueError("need a positive finite official fixing")
    positions = tuple(legs)
    if not positions or len({leg.contract for leg in positions}) != len(positions):
        raise ValueError("need distinct legs")
    result = ZERO
    for leg in positions:
        c = leg.contract
        if c.root != root or c.expiry != expiry:
            raise ValueError("fixing product/date does not match position")
        if (c.right not in ("P", "C") or type(c.multiplier) is not int or c.multiplier <= 0
                or type(leg.contracts) is not int or not leg.contracts
                or not c.strike.is_finite() or c.strike <= ZERO):
            raise ValueError("invalid position terms")
        intrinsic = max(ZERO, fixing - c.strike if c.right == "C" else c.strike - fixing)
        result -= leg.contracts * intrinsic * c.multiplier
    return result
