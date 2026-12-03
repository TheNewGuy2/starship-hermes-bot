# Hermes: read-only broker price check

The feature is **off by default**. Set `HERMES_BROKER_QUOTE_ENABLED=1` in a non-production
environment for a read-only smoke test. Leave it unset for ordinary deployment until
a real-time matched SPXW smoke test passes. Remove the setting to disable the check;
disabled requests will not access the broker.

On a matched same-day SPXW opening ticket, click **Get E*TRADE quotes (read only)**.
The check requires the app's existing admin credentials and an authenticated
E*TRADE connection with real-time market-data access. A quote refresh sends
only a market-data request. It does not create a broker preview, mutate the
ticket, change its limit, or submit an order.

The result separates the leg-midpoint reference from crossing the individual
leg bids and asks, in points per package and total dollars. The opening limit
already on the ticket is a comparison only, not a confirmed fill. An unavailable
leg, wrong OSI identity, wrong multiplier, delayed/stale quote, or unaligned
timestamps returns no estimate. If the displayed leg size cannot support either
natural package price, that price is unavailable; the midpoint is still a
reference. Prices are not fill guarantees, complex-order-book quotes, or P&L
after fees.

The first revision uses a 15-second age limit and a 5-second maximum difference
between the oldest and newest bid/ask timestamps. These bounds are intentionally
conservative; collect observed coverage before relaxing them. Standard, balanced
same-day SPXW credit spreads are supported. Keep the quote check separate from
TradingView Replay. For backtests, feed matching historical option quotes with
source timestamps no later than the event; do not use the live endpoint.

See the official [E*TRADE Get Quotes documentation](https://apisb.etrade.com/docs/api/market/api-quote-v1.html).
