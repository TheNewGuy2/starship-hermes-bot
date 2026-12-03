# Hermes v4.4 Replay accounting checker

Paste the audit build's `HERMES_REPLAY_V1` Pine Logs for **one** Replay run into a UTF-8 text file, oldest first. Keep all exits inside the exported range, including zero-P&L exits. Don't mix alerts, multiple runs, or account data. This checker uses the standard library and makes no network or broker calls.

```sh
python hermes_replay_check.py replay.txt
python -m unittest -v
```

The checker verifies event order, quantity, equity continuity, and consistency between the recorded debit, fees, and booked dollars where there is a direct debit. It reports:

- **Modeled debit**: reconciles to the model's recorded close debit, not a market quote or a fill.
- **Intrinsic proxy**: reconciles to the indicator's expiry calculation using the previous chart close as a proxy, not the published settlement.
- **Rule only**: breach, legacy TP, or time-stop dollars can reconcile to equity without an independently recorded close debit. The implied debit is not independent evidence. A sign difference against the model is flagged for investigation, not treated as a booking error by itself.

No rows returns a failed check, not proof that the script's P&L is correct. A successful check can establish reconciliation of the exported rows only, not whether TradingView missed the first or last booking, whether the strikes and quote timestamps match a broker, or whether the model is accurate. Use the same warmed chart, inputs, and timestamps for A/B runs. Do not commit account data or raw Replay logs to this public repository.
