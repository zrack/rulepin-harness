# RulePin Harness architecture

RulePin compares what an application did with an independently reviewed expectation. An [external app](#enroll-a-rule-in-your-own-application) can use the expected results in a case file directly. The [built-in workflows](README.md#run-the-local-demo) run the same cases through an HTTP fixture and a reference model.

## Design at a glance

```mermaid
flowchart TB
    accTitle: RulePin application checks and replay
    accDescr: The external runner checks the script and case file against an operator registry before execution. Built-in workflows use a common set of inputs for fixtures and models. Both paths compare results and record evidence. Replay requires full evidence and matching identities.
    subgraph External["External application"]
        Script["Review app.py"] --> Registry[("Operator registry")]
        Rule["Review rulepin.json"] --> Registry
        Registry --> Pins{"Pins match?"}
        Pins -->|No| Halt["Stop before run"]
        Pins -->|Yes| Run["New Python process per case"]
    end
    subgraph Builtin["Built-in workflows"]
        Contract["Cancellation or library"] --> Examples["Review examples"]
        Examples --> Batch["Freeze case inputs"]
        Laws["Model laws"] --> Proof["Optional proof"]
        Proof --> Ref["Reference model"]
        Batch --> Ref
        Batch --> Fixture["HTTP fixture"]
    end
    Run --> A["Check against reviewed answers"]
    Fixture --> B["Check against model predictions"]
    Ref --> B
    A --> Record["Save results and evidence"]
    B --> Record
    Record -->|Full| Replay["Check identities and integrity before replay"]
    Record -->|Redacted| Summary["Summary only"]
    classDef trust fill:#daf8eb,stroke:#006659,color:#143249
    classDef failure fill:#ffeadc,stroke:#ac3922,color:#7d2615
    classDef result fill:#143249,stroke:#143249,color:#ffffff
    classDef normal fill:#ffffff,color:#143249,stroke:#527d99
    class Registry,Proof,Pins,Replay trust
    class Halt,Summary failure
    class A,B,Record result
    class Script,Rule,Run,Contract,Examples,Batch,Laws,Ref,Fixture normal
    style External fill:#f1f7fb,stroke:#85a6bc,color:#143249
    style Builtin fill:#f1f7fb,stroke:#85a6bc,color:#143249
```

**External applications.** The operator reviews `app.py` and `rulepin.json` and records their SHA-256 fingerprints in a trusted registry outside the checkout. RulePin checks each file against its own fingerprint before execution. An unregistered change stops the check with exit 2. A reviewed script that disagrees with the expected answers produces a mismatch with exit 1.

| Proposed change | What the operator reviews | What stays fixed |
| --- | --- | --- |
| Repair the app | Review the script, then run `rulepin register app.py --replace`. | The rule, input cases and expected results |
| Revise the rule | Review the case file, then run `rulepin register app.py --approve-rule`. | The registered script and its path |

Use the same registry on each command. A single update cannot change both fingerprints. Independent human review depends on who controls the registry. The [first app guide](docs/onboarding/FIRST_APP.md) shows the complete commands.

**Models and fixtures.** The [cancellation and library fixtures](docs/design/infographics/how-the-harness-works.png) execute the same inputs as the selected [reference engines](docs/design/infographics/when-to-use-the-harness.png). For external refunds, `compare-refunds` adds an optional [model comparison](docs/engine-comparison/REFUND_COMPARISON.md). Each reference must agree with the reviewed answers before it can judge the recorded application output. A proof covers the model’s named laws. The app verdict covers the cases executed.

**Replay.** Full evidence includes inputs, observations and identities. The replay command checks the original record and repeats the saved case on a fresh target. Redacted summaries omit case data and cannot be replayed.

## Components and source

| Component | Responsibility | Where to start |
| --- | --- | --- |
| **Entry point and workflow registry** | The installed `rulepin` and `vah` commands select a command, workflow and engine. Matrix profiles bind the contract, generator, oracle, proof policy, target, comparator and replay identity. | [CLI](src/vah/cli.py) · [Workflow profiles](src/vah/workflow_profiles.py) |
| **External registration and execution** | An operator selects a trusted script. The runner checks both fingerprints, runs each case in a fresh process and compares the JSON results. | [Enrollment](src/vah/enroll.py) · [External runner](src/vah/external.py) · [Refund references](src/vah/refunds.py) |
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

For [supported upgrades](docs/RELEASE.md#upgrade-and-recovery), the replay reader recognizes an earlier writer by its package version and the exact file fingerprints recorded for that release. A matrix profile selects the writer. Both the saved trial and the newly prepared engine must then match that identity. An edited version string alone cannot authorize a replay. The reader leaves the original evidence intact.

The matrix treats an expected defect that it detects and replays as a successful experiment. The same defect is an application conformance failure. Keep those results separate in release or review notes.

## Enroll a rule in your own application

[Follow the first app walkthrough](docs/onboarding/FIRST_APP.md). The initial integration supports one trusted local Python script per adapter on a POSIX host. It needs no harness fork. Use the existing [library workflow](contracts/library-loan/README.md) as a design example if the behavior requires HTTP, fixture resets, generated traces or a new formal model.

![A reviewed balance and an observed balance diverge on the second refund](docs/design/infographics/external-workflow.svg)

| Stage | Authority and behavior |
| --- | --- |
| Define | A data-only `rulepin.external/1` manifest specifies a rule ID, adapter ID and cases. Each case has its own ID, input object and expected object. It cannot select a command, path or environment. |
| Register | [Enrollment](src/vah/enroll.py) binds the adapter to the operator-selected absolute script path and SHA-256 fingerprints of both files. Registration runs no application code. Updates require a script-only or policy-only review. |
| Execute | The [runner](src/vah/external.py) checks both pins, snapshots the approved bytes and starts a fresh Python process in a temporary directory per case. It uses isolated mode, the standard library, empty caller environment and one JSON object in each direction. An audit hook discourages network and child-process calls. The operator must trust the code. |
| Compare | Object key order is immaterial. Array order and value types matter. The first differing JSON Pointer, expected and observed objects, run ID and identities are retained. A manifest records the digest of the receipt. |
| Replay | The saved digest, case, expected answer, script, runner and Python identities must still match. Replay uses a new process and records whether the full observation recurred. Keep the matching source and runtime separately. A digest detects changes relative to a trusted manifest. It cannot authenticate a rewritten bundle. |
| Compare refund models | [Refund comparison](src/vah/refunds.py) runs the external target once per case. Each engine advances its own sequence against the fixed examples. Only a reference that matches every reviewed answer can judge the target. The [models](contracts/refunds/README.md) cover individual decisions. |

The runner accepts 1–100 cases, up to 1 MiB per script, project or registry, 64 KiB per compact JSON object and 32 nesting levels. Each case has a five-second execution budget within a 60-second batch. Saved external evidence is limited to 4 MiB. The refund comparison accepts up to 1,000 ordered requests across the cases. Use synthetic data. Financial examples use integer cents.

The operator should control the registry outside both input repositories. Local file access controls who can change it. Independent approval needs separate ownership and a trusted execution environment. A pull request's files alone cannot establish that authority. The built-in `--contract` option remains specific to cancellation.

## Assurance and operating boundaries

- **Proof.** A verified result covers the named laws, exact model sources and tool profile. App behavior is measured by executing the enrolled cases. Bridges, transport and application logic have their own checks.
- **Scope.** The bundled target is an isolated local fixture with synthetic data. Current built-in runs are bounded and serial. Test app integrations in a controlled fixture environment and keep real customer data out of shared evidence.
- **Evidence.** Standard evidence contains replayable inputs and observations. For external apps, use `verify --redact` to keep a summary. The built-in workflows use `--redact-field state`. Both disable replay. Keep full evidence in a location appropriate to its contents.
- **Coverage.** Generated cases exercise the declared domain. Add explicit boundary cases for behaviors worth preserving.

[Tool setup, replay, and comparisons](docs/onboarding/ENGINE_MATRIX.md)
