# Can two refunds exceed one payment?

A customer paid 1,000 cents. Refund 700 cents, then request 400 more under another ID. The first refund leaves 300. The second request must preserve that balance.

[The app](app.py) reads one JSON object from standard input and writes one JSON object to standard output. It needs only the Python standard library. Start each case with a fresh payment. For example, the `over-refund` input is

```json
{"paid":1000,"requests":[{"id":1,"cents":700},{"id":2,"cents":400}]}
```

[The case pack](rulepin.json) records the expected observation after every request.

```json
{"steps":[{"status":"REFUNDED","remaining":300},{"status":"EXCEEDS","remaining":300}]}
```

## Decision order

Use nonnegative integer cents for the payment and a positive integer for each request ID. Amounts are integer cents throughout. Ten cents plus twenty cents consumes a thirty-cent payment exactly.

1. An ID that already succeeded returns `DUPLICATE`, even if the retry changes the amount.
2. A zero or negative amount returns `INVALID`.
3. An amount above the remaining balance returns `EXCEEDS`.
4. Otherwise return `REFUNDED`, deduct the amount and record the ID.

Only success changes the balance. A rejected ID can try again. The 11 cases cover 25 requests, including both orders of two competing refunds. Separate Python tests release two threads together against one in-memory ledger. They check the observed outcome against an allowed order and exercise duplicate delivery. The case pack is sequential. These checks do not establish behavior across processes, databases or all possible schedules.

## Introduce the defect

In a disposable copy of `app.py`, replace `elif cents > remaining:` with `elif cents > paid:`. Keep the expected observations fixed. The `over-refund` case now reports `REFUNDED` and a balance of −100 cents at step 2. Restore the original comparison to repair the app.

The [first app walkthrough](../../docs/onboarding/FIRST_APP.md) shows the separate registration, verification, replay and repair steps. The [four-engine comparison](../../docs/engine-comparison/REFUND_COMPARISON.md) records the application and proof results separately.
