# Verified Application Harness architecture

VAH checks one defined workflow at a time. A reviewed contract sets the behavior. An independent model predicts what the application should do. A resettable target runs the same inputs so the harness can compare each observed result with the expected result. The harness saves the comparison and the inputs needed to reproduce a failure.

This file describes the current implementation and how to adapt the design to your own application. Use the [README](README.md#run-the-local-demo) to run the built-in examples.

## Design at a glance

```mermaid
flowchart TD
    Rules["Reviewed contract and examples"] --> Cases["Freeze and validate ordered cases"]
    Cases --> Reference["Independent reference model"]
    Cases --> App["Resettable application target"]
    Laws["Named laws"] --> Proof["Formal verification when selected"]
    Proof --> Reference
    Reference -->|Expected observations| Compare["Compare after each step"]
    App -->|Actual observations| Compare
    Compare --> Record["Save run, differences and identities"]
    Proof --> Record
    Record --> Replay["Replay a saved case on a fresh fixture"]
```

The reference receives the initial state and ordered actions. The target's response goes to the comparator. Review the expected cases against the rule before using them to judge a change. An oracle and an application can agree while both misread the intended behavior.

## Components and source

| Component | Responsibility | Where to start |
| --- | --- | --- |
| **Entry point and workflow registry** | The installed `rulepin` and `vah` commands select a command, workflow and engine. Matrix profiles bind the contract, generator, oracle, proof policy, target, comparator and replay identity. | [CLI](src/vah/cli.py) · [Workflow profiles](src/vah/workflow_profiles.py) |
| **Contracts and cases** | Registered manifests specify operations, law IDs and limits. Schemas validate cases and observations. Human-reviewed examples anchor the expectations. Matrix runs add generated cases, freeze the concrete sequences and save them before running an engine or target. | [Cancellation resources](src/vah/data/workflow_cancel/) · [Library resources](src/vah/data/library_loan/) · [Scenario generation](src/vah/scenarios.py) |
| **References and proof** | The Python reference predicts behavior without a proof. Bend 2, Dafny and Lean 4 verify named laws using the selected pinned toolchain. The formal adapters check that an intentional model change fails under unchanged laws, then recheck the restored model and a refactor. The executable oracle must agree with the reviewed cases and the expected values for generated cases. | [Engine registry](src/vah/engine_registry.py) · [Engine adapters](src/vah/engines/) · [Formal models](contracts/) |
| **Target and comparison** | The built-in adapter starts an isolated HTTP fixture on loopback. It resets before each scenario, runs enrolled operations in order and checks response size, timeout and wire format. The comparator checks exact state after each step, including drift or failed idempotence where the contract requires it. | [Target](src/vah/target.py) · [Cancellation comparison](src/vah/runner.py) · [Library target and comparison](src/vah/loan_target.py) |
| **Evidence and replay** | Each run creates a new local evidence directory. Reports record the observations, differences and relevant identities. Manifests record file digests. Replay verifies retained evidence against the current implementation or a known release identity before executing the recorded case. The v0.1.0 compatibility path verifies the original evidence and translates the cancellation state in memory. | [Run storage](src/vah/evidence.py) · [Matrix storage](src/vah/matrix_store.py) · [Matrix and replay](src/vah/workflow_matrix.py) |
| **Contract drift** | A source comparison reports changes to reviewed laws, examples, models, schemas and checkers relative to a Git baseline. | [Drift comparison](src/vah/drift.py) · [Review procedure](docs/onboarding/ENGINE_MATRIX.md#review-behavioral-drift) |

## Run and replay design

[Preflight](src/vah/doctor.py) resolves the loaded package and prints a contract digest. It compares packaged inputs against a nearby checkout before accepting work. It checks tool paths and whether the local fixture can bind and connect. The matrix verifies pinned tools and checks the model. The checkout revision identifies the working directory. Local edits can exist at that revision.

[Workflow replay](src/vah/workflow_matrix.py) validates the stored identities and proof, rechecks the recorded observations against the comparator, then runs the selected case on a fresh target. A match requires the same steps and observations. A failure at a different step cannot count as a reproduction. New ordinary-target mismatches are reported separately from M1–M3. The CLI chooses the shortest saved failing case, keeping the first tie, and prints its first divergent step. Redacted summaries omit this detail and cannot be replayed.

[Compatibility pins](src/vah/replay_compat.py) recognize specific earlier writers. Original bytes stay intact. A local manifest detects inconsistency. It cannot authenticate who created the evidence.


| Path | What happens | What to inspect |
| --- | --- | --- |
| `vah run` | Validates the cancellation contract, compares the Python reference with the chosen fixture on the four golden cases and records the results. | `runs/<run-id>/run.json` and `manifest.json` |
| `vah matrix` | Freezes one scenario batch for the selected workflow. For each selected engine, prepares its reference and proof, compares the correct fixture and three deliberately broken variants, then reproduces one named failure per variant. | `scorecard.md`, `scenarios.json`, each engine's `proof.json` and recorded target results |
| `vah replay` | Validates the manifest and implementation identities, then repeats one saved cancellation case on a fresh fixture. | The new run's `replay_of` and per-step observations |
| `vah matrix-replay` | Validates the saved case, workflow and proof identities, prepares the selected engine again and compares the new failure observations with the retained ones. | The printed reproduction result and the original case record |

The matrix treats an expected defect that it detects and replays as a successful experiment. The same defect is an application conformance failure. Keep those results separate in release or review notes.

## Enroll a rule in your own application

Start with one high-value behavior that has clear inputs and an observable output. Good candidates include a state transition, an eligibility decision, or a calculation shared by several reports. For the first version, use a local fixture and a few cases whose expected results you can check by hand.

In the bundled library workflow, start with an available copy. Reserve, checkout and return should produce `HELD`, `CHECKED_OUT` and `AVAILABLE` in that order. A second case starts with an available copy and attempts checkout first. That operation should leave the copy `AVAILABLE`. Record the expected state after each operation so a failure identifies the first wrong transition. [Library circulation contract](contracts/library-loan/README.md)

| Step | What to implement |
| --- | --- |
| **1. Freeze the rule.** | Give the rule and cases stable IDs. Document the preconditions, accepted inputs, expected observations and any limits. For an ordered workflow, record the observation after each step. |
| **2. Write an independent reference.** | Return expected values from the case inputs. Keep the reference independent of the application's implementation. For a money calculation, integer cents or exact rational arithmetic can make the expected value easy to review. |
| **3. Run the real application path.** | Use a fixture database, disposable files or a scoped local service. Reset between cases, call the actual handler or CLI and retain the outputs needed to evaluate the rule. Normalize wire values into the same shape as the reference. |
| **4. Prove the check can detect the defect.** | Run the reviewed behavior and a controlled bad change on isolated inputs. Save the case ID, inputs, expected and actual output, app revision and test identity. Turn a confirmed failure into a routine regression case. |
| **5. Add a formal engine when the rule warrants it.** | Model the smallest relevant domain. Express the law separately and require a deliberately broken model to fail it. Compare the verified model's executable predictions with the same cases. |

Choose one integration path:

- **Start with a pilot runner.** Write a small script that resets a fixture, calls the application's CLI or local API, and compares the result with independently reviewed expectations. Save the case inputs, observed outputs and application revision so another person can reproduce a mismatch.
- **Add a registered workflow for a shared CLI entry point.** Follow the [library circulation contract](contracts/library-loan/README.md). Add the contract resources, a resettable target, a Python reference, a case generator, a comparator and the workflow registration in [workflow profiles](src/vah/workflow_profiles.py). For an additional formal profile, supply its model, laws, tool identity checks and executable bridge. Include correct-target, seeded-failure and replay evidence in the review.

The current `--contract` option selects a manifest within the registered cancellation profile. Its schemas, examples, engine policy and destination are constrained by that profile. New applications enter through a pilot runner or an explicit workflow registration.

## Assurance and operating boundaries

- **Proof.** A verified result covers the named laws, exact model sources and tool profile. App behavior is measured by executing the enrolled cases. Bridges, transport and application logic have their own checks.
- **Scope.** The bundled target is an isolated local fixture with synthetic data. Current built-in runs are bounded and serial. Test app integrations in a controlled fixture environment and keep real customer data out of shared evidence.
- **Evidence.** Standard evidence contains replayable inputs and observations. The CLI's `--redact-field state` policy retains only a summary, so that run cannot be replayed. Keep full evidence in a location appropriate to its contents.
- **Coverage.** Generated cases exercise the declared domain. Add explicit boundary cases for behaviors worth preserving.

[Tool setup, replay, and comparisons](docs/onboarding/ENGINE_MATRIX.md)
