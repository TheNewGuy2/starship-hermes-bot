# Offline quote and payoff audit

Run the synthetic checks from the repository root:

```sh
python -m unittest discover -s tools/hermes_replay/quote_audit -v
```

This is a standard-library audit helper, not a data provider or a trading
integration. It includes no market dataset or broker credentials and cannot
connect to a broker. It does not alter Pine, app behavior, or deployment.

- Use `QuoteHistory.price` with exact normalized contracts and timezone-aware
  decision times. Use a documented observation clock and a separate clock for
  when the observation could first be known. Do not relabel a minute bar end
  or a consolidated packet timestamp as both bid/ask source timestamps.
- Stale, not-yet-available, withdrawn, ambiguous, and mismatched quotes do not
  fall back to a synthetic mark. Report unmatched cases instead of dropping
  them silently. Check capture coverage before comparing worst day or drawdown.
- Compare the model's opening credit and closing debit separately. The midpoint
  is a reference; crossing the leg quotes is not a multi-leg order fill.
  Realized P&L requires fills and fees; use a consistent fee scenario for
  hypothetical quoted P&L.
- `settlement_debit` takes a separately sourced official fixing for the exact
  product and expiration. Do not substitute the underlying's last chart bar
  or use that fixing to price an earlier exit.

A provider adapter and validation with properly licensed historical quotes are
separate steps. All committed test inputs are synthetic.
