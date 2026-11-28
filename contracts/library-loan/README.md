# Library circulation, version 1.0.0

The fixture represents one library copy. An available copy must be reserved before checkout. Returning a checked-out copy makes it available for another loan. Every observation records the state after one operation.

| Before | Reserve · LOAN-01 | Checkout · LOAN-02 | Return · LOAN-03 |
| --- | --- | --- | --- |
| `AVAILABLE` | `HELD` | `AVAILABLE` | `AVAILABLE` |
| `HELD` | `HELD` | `CHECKED_OUT` | `HELD` |
| `CHECKED_OUT` | `CHECKED_OUT` | `CHECKED_OUT` | `AVAILABLE` |

Starting from `AVAILABLE`, reserve followed by checkout yields `HELD → CHECKED_OUT`. Reversing the two operations yields `AVAILABLE → HELD`. A full cycle adds a return and ends at `AVAILABLE`.

The versioned [transition table](../../src/vah/data/library_loan/contract.json) and [six explicit examples](../../src/vah/data/library_loan/examples.json) supply expected results. Generated tests extend these expectations to ordered sequences of up to ten operations. The local HTTP fixture, three formal models and Python oracle implement their transitions separately. Each formal model has a fixed-law negative control that permits direct checkout of an available copy.

| Fixture | Injected defect | Retained witness |
| --- | --- | --- |
| M1 | Reserve leaves an available copy available | `reserve-then-checkout` |
| M2 | Checkout bypasses the hold | `checkout-then-reserve` |
| M3 | Return leaves a copy checked out | `loan-cycle` |

Run `vah matrix --workflow library-loan --tools .vah-tools.local.json` in the installed project environment. The [operator guide](../../docs/onboarding/ENGINE_MATRIX.md) covers setup, individual engines and saved-case replay.
