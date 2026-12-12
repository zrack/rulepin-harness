# Does a second refund fit?

**December 12, 2026 · RulePin Harness v0.2.0-rc.1**

All four references accepted the original app on **11 cases and 25 ordered requests**. Changing the application to check the initial payment instead of the remaining balance broke four cases. Python found all four. Each formal verifier also rejected a separate defect in its own decision model with the laws held fixed.

![The four refund references, when to run each and their proof boundaries](../design/infographics/refund-engines.svg)

## What failed

The application starts with 1,000 cents and refunds 700. The next request asks for 400. The reviewed second step returns `EXCEEDS` with 300 remaining. The changed app returns `REFUNDED` with −100 remaining. RulePin reports the first difference at `/steps/1/remaining`. Its saved record also shows the incorrect status.

| Reference | Correct app | Changed app | Model control | Reference seconds, correct / changed |
| --- | ---: | ---: | --- | ---: |
| Python 3.12.16 | 11 matched | 7 matched, 4 failed | Executable reference only | 0.0007 / 0.0006 |
| Dafny 4.11.0 | 11 matched | 7 matched, 4 failed | Verified, mutation rejected | 9.1131 / 10.0172 |
| Lean 4.34.0 | 11 matched | 7 matched, 4 failed | Verified, mutation rejected | 8.2386 / 11.0303 |
| Bend 2.0.40 | 11 matched | 7 matched, 4 failed | Verified, mutation rejected | 2.0547 / 2.3974 |

The four failures were `over-refund`, `last-cent`, `competing-first` and `competing-second`. All references agreed with the unchanged [reviewed answers](../../examples/refunds/rulepin.json). The application ran once per case per variant. Its shared cost, including execution and recording, was 0.7681 seconds on the correct app and 0.9941 seconds on the changed app.

These are two individual runs on Apple Silicon macOS with an installed public wheel and the [pinned tools](../onboarding/ENGINE_MATRIX.md). Other checks were running on the host. Reference times include preparation, formal controls where selected, prediction and comparison. They exclude the shared application run, tool installation and human setup. Use these observations to choose a test strategy. A performance benchmark would require repeated trials under controlled load.

## What the proof adds

Run Python on ordinary edits. It caught every observed target failure here. Use Dafny to check the integer balance contract when the rule changes. Lean supplies independent proofs of the branch results and checks their assumptions. Bend checks the branch choice given the guard flags and two concrete arithmetic witnesses. General conversion and comparison correctness remains outside the Bend proof.

Each formal control changes a successful request’s retry verdict from `DUPLICATE` to `INVALID`. The verifier must reject the altered model, then accept a restoration and a behavior-preserving refactor. This checks the strength of the declared law. A successful proof can coexist with a failing app.

The models each decide a single request. Python manages sequence order and the set of successful request IDs for each reference. The separate [thread tests](../../tests/test_example_apps.py) exercise contention inside one in-memory ledger. Interprocess coordination, database isolation, settlement and the production application are outside the proof. [Read the four laws and exact scope](../../contracts/refunds/README.md).

## Repeat the experiment

Complete steps 1 and 2 of the [first app guide](../onboarding/FIRST_APP.md). From the enrolled refunds directory, substitute the absolute path to your reviewed tool profile.

```sh
rulepin compare-refunds --registry "$owner" --all --tools /absolute/path/to/tools.json
```

Expect exit 0. Follow step 3 of the guide, including the script-only registration and replay, then repeat the comparison before restoring the app. Expect exit 1. The command prints both the scorecard path and the external run ID. Read `scorecard.json`, the per-engine `proof.json` and `predictions.json`, and the linked application `run.json`. A missing verifier or disagreement with reviewed answers returns 2.

For a fast check, omit `--all --tools ...`. To require two engines, replace `--all` with `--engine python --engine dafny`. The report includes only the references you selected.
