from starship_shared.trade_ticket import TradeTicketLeg
from starship_web.trade_tickets import _preserve_preview_leg_roots


def _leg(strike, symbol="SPXW", root=None):
    return TradeTicketLeg(
        leg_id=f"leg-{strike}", symbol=symbol, security_type="OPT",
        order_action="SELL_OPEN", call_put="PUT", expiry_year=2026,
        expiry_month=5, expiry_day=15, strike_price=strike, quantity=1,
        broker_payload={"option_root_symbol": root} if root else {"retained": True},
    )


def test_preview_roots_follow_contract_identity_not_leg_order():
    requested = [_leg(6100, root="SPXW"), _leg(6200, root="SPXW")]
    previewed = [_leg(6200), _leg(6100)]
    result = _preserve_preview_leg_roots(requested, previewed)
    assert [leg.strike_price for leg in result] == [6200, 6100]
    assert all(leg.broker_payload == {
        "retained": True, "option_root_symbol": "SPXW"
    } for leg in result)
    assert previewed[0].broker_payload == {"retained": True}


def test_preview_does_not_borrow_a_root_for_other_or_ambiguous_contracts():
    requested = [_leg(6100, root="SPXW"), _leg(6100, root="SPXW"), _leg(6200, root="SPXW")]
    previewed = [
        _leg(6100), _leg(6200, symbol="SPX"), _leg(6300),
        _leg(6200).model_copy(update={"expiry_day": 16}),
        _leg(6200).model_copy(update={"order_action": "BUY_OPEN"}),
    ]
    assert _preserve_preview_leg_roots(requested, previewed) == previewed


def test_preview_does_not_preserve_a_root_that_disagrees_with_original_symbol():
    previewed = [_leg(6100)]
    assert _preserve_preview_leg_roots(
        [_leg(6100, root="SPX")], previewed
    ) == previewed
