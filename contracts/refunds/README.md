# Refund decision models

A payment has 1,000 cents left. The first request refunds 700. A later request for 400 would still fit the original payment, but only 300 remain. The [external refund example](../../examples/refunds/README.md) checks every step of that sequence.

## Run the comparison

From an enrolled refund example directory, use `rulepin compare-refunds` for the conventional Python reference. To compare all four references, point the command at your [pinned tool profile](../../docs/onboarding/ENGINE_MATRIX.md).

```sh
rulepin compare-refunds --all --tools /absolute/path/to/tools.json
```

The [runner](../../src/vah/refunds.py) gives each reference its own payment balance and set of successful IDs. The model receives integer cents remaining, the signed request amount and a Boolean indicating whether that ID already succeeded. The model returns a status and the next balance. A rejected ID can be reused. An ID that already succeeded always takes precedence over any change in amount.

| Law | First matching condition | Result | Next balance |
| --- | --- | --- | --- |
| REFUND-01 | Successful ID seen before | DUPLICATE | Unchanged |
| REFUND-02 | Amount ≤ 0 | INVALID | Unchanged |
| REFUND-03 | Amount > remaining | EXCEEDS | Unchanged |
| REFUND-04 | Otherwise | REFUNDED | Remaining − amount |

## What each verifier establishes

- **Python** executes the rule directly. Agreement with the reviewed cases gives a concrete comparison.
- **[Dafny](dafny/Laws.dfy)** verifies four integer postconditions. The successful branch also proves that the balance remains nonnegative and strictly decreases. A compiled Python driver calls the verified model.
- **[Lean 4](lean/Laws.lean)** proves the four integer branch equalities. An [audit](lean/Audit.lean) checks that the theorems have no axiom dependencies. Lean executes the bridge against the restored model.
- **[Bend 2](bend/LAWS.bend)** checks the decision for every combination of guard flags and unsigned 32-bit amounts. It also checks two concrete end-to-end witnesses, 10 of 10 and 11 of 10. The JavaScript bridge maps nonpositive amounts to zero. General correctness of the unsigned comparisons and the signed conversion remains outside these proofs. The BendTT kernel checks the verdict. Node runs the compiled model.

The [adapters](../../src/vah/refund_engines.py) require the approved source and tool identities. Each changes the duplicate branch to return INVALID and requires the corresponding proof to fail while the laws stay fixed. It then checks the restored model and a refactor. A timeout, unavailable tool or unrelated error cannot satisfy that control. Seven bridge witnesses exercise the executable before comparison.

The enrolled balance range is 0 through 1,000,000 cents. Requests may range from −1,000,000 to 1,000,000 cents. The formal claims apply to a **single decision**. The host tracks successful IDs and call order. The reviewed cases exercise that bookkeeping along with the external app. Database transactions, concurrent execution and production payment processing remain outside the proof.
