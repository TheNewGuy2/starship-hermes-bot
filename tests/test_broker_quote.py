from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from starship_shared.trade_ticket import TradeTicketV1
from starship_web import app as web
from starship_web.broker_quote import QuoteUnavailable, get_ticket_broker_quote
from starship_web.etrade_client import ETradeClient


NOW = datetime(2026, 12, 3, 16, 0, 10, tzinfo=timezone.utc)
LEGS = [
    ("PUT", 7330, "SELL_OPEN", ".45", ".55"),
    ("PUT", 7320, "BUY_OPEN", ".10", ".15"),
    ("CALL", 7470, "SELL_OPEN", ".50", ".60"),
    ("CALL", 7480, "BUY_OPEN", ".10", ".15"),
]


def osi(right, strike):
    return f"SPXW--261203{right[0]}{strike*1000:08d}"


def sample_ticket():
    return TradeTicketV1.model_validate(
        dict(ticket_id="tt-demo", underlier="SPX", strategy="condor", source="signal",
             status="draft", broker={"provider":"etrade","account_id_key":"not-shown","order_type":"IRON_CONDOR"},
             pricing={"price_type":"NET_CREDIT","limit_price":.85},
             legs=[
                 dict(leg_id=str(i), symbol="SPXW", security_type="OPTN", order_action=action, quantity=1,
                      call_put=right, expiry_year=2026, expiry_month=12, expiry_day=3, strike_price=strike,
                      osi_key=osi(right,strike))
                 for i, (right,strike,action,_,_) in enumerate(LEGS)
             ])
    )


def sample_quote():
    return [
        dict(quoteStatus="REALTIME", ahFlag=False,
             All=dict(osiKey=osi(right,strike), adjustedFlag=False, optionMultiplier=100,
                      bid=bid, ask=ask, bidSize=5, askSize=5,
                      bidTime="11:00:08 EST 12-03-2026", askTime="11:00:09 EST 12-03-2026"))
        for right,strike,_,bid,ask in LEGS
    ]


class FakeMarketClient:
    def __init__(self, rows=None):
        self.rows = sample_quote() if rows is None else rows
        self.calls = []

    def get_market_quotes(self, symbols):
        self.calls.append(symbols)
        return {"QuoteResponse":{"QuoteData": list(reversed(self.rows))}}


def test_exact_reordered_contracts_returns_three_prices():
    c = FakeMarketClient()
    t = sample_ticket()
    before = t.model_dump()
    quote = get_ticket_broker_quote(t, client=c, clock=lambda:NOW)
    assert quote["mid_usd"] == Decimal("80")
    assert quote["natural_open_usd"] == Decimal("65")
    assert quote["natural_close_usd"] == Decimal("95")
    assert c.calls == [[f"SPXW:2026:12:3:{right}:{strike}.0" for right,strike,*_ in LEGS]]
    assert t.model_dump() == before


@pytest.mark.parametrize("key,value,message", [
    ("osiKey", "SPXO--261203P07330000", "did not match"),
    ("osiKey", "SPXW--261202P07330000", "did not match"),
    ("bidTime", "11:00:11 EST 12-03-2026", "dated in the future"),
    ("bidTime", "10:59:54 EST 12-03-2026", "stale"),
    ("askTime", "11:00:01 EST 12-03-2026", "too far apart"),
    ("askTime", None, "usable bid and ask timestamps"),
    ("ask", "0.01", "crossed or invalid"),
    ("optionMultiplier", 10, "multiplier"),
])
def test_invalid_or_mismatched_quote_is_not_replaced_with_model(key,value,message):
    q = sample_quote()
    q[0]["All"][key] = value
    with pytest.raises(QuoteUnavailable, match=message):
        get_ticket_broker_quote(sample_ticket(),client=FakeMarketClient(q),clock=lambda:NOW)


def test_no_natural_price_if_leg_cannot_be_sold():
    rows = sample_quote()
    rows[1]["All"].update(bid="0",bidSize=0)
    quote = get_ticket_broker_quote(sample_ticket(),client=FakeMarketClient(rows),clock=lambda:NOW)
    assert quote["mid_usd"] == Decimal("85")
    assert quote["natural_close_usd"] is None


@pytest.mark.parametrize("status", ["DELAYED", "INDICATIVE_REALTIME", "CLOSING"])
def test_non_realtime_status_rejected(status):
    rows = sample_quote()
    rows[0]["quoteStatus"] = status
    with pytest.raises(QuoteUnavailable, match="Real-time"):
        get_ticket_broker_quote(sample_ticket(),client=FakeMarketClient(rows),clock=lambda:NOW)


def test_no_request_for_historical_ticket():
    c = FakeMarketClient()
    with pytest.raises(QuoteUnavailable, match="Historical Replay is separate"):
        get_ticket_broker_quote(sample_ticket(),client=c,clock=lambda:NOW.replace(day=4))
    assert not c.calls


def test_quote_api_method_is_get_only(monkeypatch):
    calls = []
    client = SimpleNamespace(_request=lambda *args, **kw: calls.append((args,kw)) or {})
    ETradeClient.get_market_quotes(client,["SPXW:2026:12:3:PUT:7330"])
    assert calls == [(("GET","market/quote/SPXW:2026:12:3:PUT:7330.json"),{"params":{"detailFlag":"ALL"}})]
    with pytest.raises(ValueError):
        ETradeClient.get_market_quotes(client,["../../orders"])
    assert len(calls) == 1


def test_quote_page_authenticates_shows_references_and_does_not_preview(monkeypatch):
    monkeypatch.setenv("HERMES_BROKER_QUOTE_ENABLED","1")
    monkeypatch.setenv("STARSHIP_ADMIN_USER","test-user")
    monkeypatch.setenv("STARSHIP_ADMIN_PASSWORD","test-password")
    t, c = sample_ticket(), FakeMarketClient()
    monkeypatch.setattr(web, "load_ticket", lambda _: t)
    monkeypatch.setattr(web, "load_client", lambda: c)
    monkeypatch.setattr(web,"get_ticket_broker_quote",
        lambda ticket,client: get_ticket_broker_quote(ticket,client=client,clock=lambda:NOW))
    monkeypatch.setattr(web,"save_ticket",lambda _: pytest.fail("Quote page attempted a write"))
    with TestClient(web.app) as http:
        path = "/tickets/tt-demo/broker-quote"
        assert http.post(path).status_code == 401
        assert not c.calls
        result = http.post(path,auth=("test-user","test-password"))
    assert result.status_code == 200 and result.headers["Cache-Control"] == "no-store"
    assert len(c.calls) == 1
    for text in ("$80.00", "$65.00", "$95.00", "0.85 pts", "not a verified fill", "before fees"):
        assert text in result.text
    assert "not-shown" not in result.text

def test_disabled_by_default_even_for_admin(monkeypatch):
    monkeypatch.delenv("HERMES_BROKER_QUOTE_ENABLED", raising=False)
    monkeypatch.setenv("STARSHIP_ADMIN_USER", "test-user")
    monkeypatch.setenv("STARSHIP_ADMIN_PASSWORD", "test-password")
    monkeypatch.setattr(web, "load_client", lambda: pytest.fail("Disabled feature loaded broker client"))
    monkeypatch.setattr(web, "load_ticket", lambda _: pytest.fail("Disabled feature accessed ticket"))
    with TestClient(web.app) as http:
        result = http.post("/tickets/tt-demo/broker-quote", auth=("test-user","test-password"))
    assert result.status_code == 404


def test_documented_string_false_accepts_regular_session_quote():
    rows = sample_quote()
    for row in rows:
        row["ahFlag"] = "false"
        row["All"]["adjustedFlag"] = "false"
    quote = get_ticket_broker_quote(sample_ticket(), client=FakeMarketClient(rows), clock=lambda: NOW)
    assert quote["mid_usd"] == Decimal("80")


@pytest.mark.parametrize("flag", ["true", True, "unknown", "", None, 0])
def test_after_hours_or_unrecognized_session_flag_refuses_live_mark(flag):
    rows = sample_quote()
    rows[0]["ahFlag"] = flag
    with pytest.raises(QuoteUnavailable, match="regular-session"):
        get_ticket_broker_quote(sample_ticket(), client=FakeMarketClient(rows), clock=lambda: NOW)


@pytest.mark.parametrize("flag", ["true", True, "unknown", None, 0])
def test_adjusted_or_unrecognized_adjustment_flag_refuses_live_mark(flag):
    rows = sample_quote()
    rows[0]["All"]["adjustedFlag"] = flag
    with pytest.raises(QuoteUnavailable, match="adjusted"):
        get_ticket_broker_quote(sample_ticket(), client=FakeMarketClient(rows), clock=lambda: NOW)
