# RulePin Harness

![An AI coding agent updates the app and its test so Ben can release Ana’s seat. The edited test passes. RulePin checks the independently reviewed answer and reports a mismatch.](docs/design/infographics/ai-coding-agent.svg)

**RulePin checks a change against the business rule you approved.** It runs your application on reviewed cases, shows the first difference and saves the inputs so you can replay a failure.

**[Install or upgrade to v0.2.0](docs/RELEASE.md)** · [Connect your first app](docs/onboarding/FIRST_APP.md) · [Compare the four engines on refunds](docs/engine-comparison/REFUND_COMPARISON.md)

[Why this exists](#why-this-exists) · [How it works](#how-rulepin-works) · [Why use formal engines?](#why-use-formal-engines) · [Run the demo](#run-the-local-demo) · [Choose a use case](#choose-a-use-case) · [Test your own application](#test-a-rule-in-your-own-application) · [Architecture](ARCHITECTURE.md)

## Why this exists

In the [seat reservation example](examples/reservations/README.md), only the person who reserved a seat can release it. Ana reserves seat A. Ben tries to release it. Suppose a coding agent changes the app to accept Ben’s request and updates its test to expect a free seat. That test passes. Ana still loses her reservation.

The reviewer can test the changed script while keeping the original [expected answers](examples/reservations/rulepin.json). RulePin reports that the seat should belong to Ana and the app returned `null`. If someone also edits the registered answers, RulePin stops before execution. The rule change needs a separate review.

[Try the late release case](https://github.com/zrack/zrack/blob/main/cases/reservations.md) in the engineering field manual. Predict what happens when a former owner retries, then compare the two implementations.

## How RulePin works

![For the wrong-owner case, RulePin compares the expected owner Ana with the app’s null result at step two. Inspect the difference, replay the case with the same files, then repair and verify.](docs/design/infographics/how-rulepin-works.svg)

A reviewer records fingerprints of the trusted script and the case file in an operator registry outside the checkout. Keep control of that registry separate from the person or agent proposing the change. Anyone who can write to it can update both approvals in succession.

A mismatch gives you a case to replay. Run the printed command **before changing the app**. After a repair, review and register the new script, keep the expected answers fixed and run the full set again. [See the architecture](ARCHITECTURE.md#design-at-a-glance).

### Why use formal engines?

**Python is the baseline for routine testing.** It calculates expected results for the cases we run, including generated cases, and compares them with what the application actually did. Those cases give us fast feedback and concrete failures we can replay.

**A formal engine checks a rule across the inputs covered by a model.** We write a small model of the relevant behavior and state what must always hold. The verifier checks the rule under the model's assumptions, including combinations we may never have put in a test case. We also deliberately break the model and require the verifier to reject it under the unchanged rule. The harness runs the verified model on the same cases as Python and compares those expectations with the application responses.

**Why these three languages?** Consider a Rust or C# function that accepts a `JobState` and returns a `JobState`. The code can type-check with either `COMPLETED` or `CANCELED` in the branch for a completed job. Both are valid states. The business rule requires `cancel(COMPLETED)` to return `COMPLETED`. We chose tools that can check that specific relationship between inputs and outputs in an executable model. [Rust enums](https://doc.rust-lang.org/stable/reference/types/enum.html) · [C# type system](https://learn.microsoft.com/en-us/dotnet/csharp/fundamentals/types/)

Bend 2 and Lean 4 represent a rule as a proposition and a proof as a term of the corresponding type. Bend 2 started the experiment with proofs checked by BendTT. Lean 4 gives us an independently written theorem and a proof checked by Lean's kernel. Dafny expresses the rule as a contract, such as an `ensures` clause that states what must be true after the function returns. Dafny uses a solver to verify that contract and can compile the reference model to Python. Each approach gives us a checked model and an executable reference for the same cases. [Bend guide](https://github.com/bendlang/bend/blob/main/guide/GUIDE.md) · [Lean proofs](https://lean-lang.org/doc/reference/latest/Tactic-Proofs/) · [Dafny verification](https://dafny.org/dafny/VerificationOptimization/VerificationOptimization)

A Rust or C# target would require a separate integration. The external runner currently accepts a self-contained Python file. A verifier such as Verus can add proof obligations to Rust code. The harness keeps engine selection separate from the application's language so we can run the same cases and compare proof results, tooling, and execution time. [Verus verification model](https://github.com/verus-lang/verus/blob/main/source/CODE.md)

| Engine | Why we use it |
| --- | --- |
| **Dafny** | The first formal check for an important rule change. Dafny's solver verifies a contract against the model. It rejected a model change that let cancellation change a completed job's state. |
| **Lean 4** | An independently written proof for a high-impact rule. Lean's kernel checks the proof, and the harness audits its axiom dependencies. The cancellation theorems passed with an empty axiom dependency list. |
| **Bend 2** | An alternative way to express and verify workflow rules. Bend 2 was our first proof-capable reference for job cancellation. Its BendTT checker rejected the model that let a completed job become canceled. We keep Bend 2 in the shared matrix to see how another proof and execution path handles the same workflows. |

The proof result covers the stated rule in the model. The application result covers the cases we actually ran. Keep Python in the regular test suite, add a formal engine when the rule changes, and use the full matrix when changing the harness, its adapters, or their toolchains. [Run the engine comparison](#run-a-formal-check)

## Try an external app

![Five steps to check a local app. Initialize a starter, register the reviewed files, verify the cases, replay any mismatch, then register the repaired script with --replace and verify again.](docs/design/infographics/integrate-in-five-steps.svg)

The [step-by-step walkthrough](docs/onboarding/FIRST_APP.md) uses a [second refund](docs/design/infographics/external-workflow.svg) that would exceed the remaining balance. The commands below run the working example. The walkthrough shows how to introduce the defect, replay it and repair it.

From the root of a trusted checkout on macOS or Linux, run the following. No loopback service or formal tools are required.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install .
work=$(mktemp -d)
owner="$work/operator.json"
cd "$work"
rulepin init refunds
cd refunds
cat app.py rulepin.json
```

After reviewing both files, keep a separate record of the approved script and expected results.

```sh
rulepin register app.py --registry "$owner"
rulepin verify --registry "$owner"
rulepin compare-refunds --registry "$owner"
```

Expect **11/11 cases completed · 0 mismatched**. The last command adds a Python reference and writes a scorecard. To try the opening example, keep the same terminal open. The [seat example](examples/reservations/README.md) uses a separate entry in the same operator registry.

```sh
cd "$work"
rulepin init seats --example reservations
cd seats
cat app.py rulepin.json
```

After reviewing both files, run the following. Expect five passing cases. Then follow the [instructions for introducing the defect](examples/reservations/README.md#introduce-the-defect) to reproduce the mismatch in the opening diagram.

```sh
rulepin register app.py --registry "$owner"
rulepin verify --registry "$owner"
```

## The best first case

**A rule that must survive a change.** A completed job must stay completed even if someone clicks Cancel twice. The rule is small enough to state in one sentence, it has a clear expected result, and the failure is visible in a response. RulePin Harness ships a correct fixture and a deliberately broken fixture so you can see both results.

## Run the local demo

You need Python 3.12, access to a Python package index, and permission to run a local loopback service. Open a terminal in the source directory that contains this README.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install .
rulepin doctor
rulepin validate
rulepin run
```

`rulepin` and `vah` run the same CLI on this branch. Older installs may expose only `vah`. Use the commands above from the current checkout to get the new preflight. `doctor` shows the installed files, checkout revision when available, contract fingerprint and local fixture access. Missing optional proof tools are fine for this demo. If it reports a stale installation, [follow the contributor setup](CONTRIBUTING.md#working-with-source).

`rulepin validate` and `rulepin run` both exit `0`. The run shows `target PASS`, `execution COMPLETE` and **4/4 cases, 0 mismatched**. This quickstart uses the Python reference. Its proof status is `NOT_CONFIGURED`.

## Replay a saved failure

Run the deliberately broken fixture.

```sh
vah run --variant M2
```

Expect exit `1`. The first mismatch is `CANCEL-03: expected COMPLETED, observed CANCELED`. Copy the UUID at the start of the first output line and replace `RUN_ID` below.

```sh
vah replay --run RUN_ID --case cancel-completed
```

Expect exit `1` again. The replay executes one saved case against a fresh copy of the same fixture. Each run has its own `runs/<run-id>/run.json`. The replay report identifies its source in `replay_of`.

The cancellation workflow accepts `CANCELLED` as an input alias and emits `CANCELED` in new results. The `cancel-cancelled` scenario ID remains valid. Both replay commands can read v0.1.0 evidence after verifying its original integrity and identity. They use the current spelling in new results and leave the retained files as recorded.

### When the normal target fails

Run `rulepin matrix --workflow library-loan --engine python`. On a clean checkout the experiment passes, including its three intentional defects. If the normal fixture breaks, the output identifies a saved case, the first step that diverged, the rule, the expected and observed states, and the evidence path. Copy the printed `matrix-replay --variant correct` command. Here `correct` names the normal fixture even when that fixture is wrong.

An experiment can finish every case and still fail. Matrix exit `2` means a failed or incomplete experiment. An exact matrix replay exits `0` when it reproduces the failure. The target still reads `FAIL`. [Read the three outcomes](docs/onboarding/ENGINE_MATRIX.md#replay-independently).

## Choose a use case

![Python checks concrete cases, Dafny verifies the balance contract, Lean 4 proves branch results, and Bend 2 checks decision order given the flags. All found the same four broken refund cases.](docs/design/infographics/refund-engines.svg)

| Use case | Start here |
| --- | --- |
| **One workflow rule.** Canceling a completed job preserves its state. | Run the [local demo](#run-the-local-demo), then [replay the failure](#replay-a-saved-failure). |
| **Several operations.** A library copy requires a reservation before checkout. | Run `vah matrix --workflow library-loan --engine python`. The cases check the state after each operation. |
| **A rule that applies across many inputs.** A rejected refund preserves the account balance for every valid amount. | Try the [refund example](docs/onboarding/FIRST_APP.md) and read the [comparison](docs/engine-comparison/REFUND_COMPARISON.md). |
| **An implementation repair.** Confirm the approved rule and cases are unchanged. | Run `vah drift --baseline REVIEWED_COMMIT` in a Git checkout, substituting the approved commit SHA. [Drift guide](docs/onboarding/ENGINE_MATRIX.md#review-behavioral-drift) |

### Run a formal check

Set up a [pinned tool profile](docs/onboarding/ENGINE_MATRIX.md) first. The commands below run Dafny alone and then the full matrix.

```sh
vah matrix --workflow library-loan --engine dafny --tools .vah-tools.local.json
vah matrix --workflow library-loan --tools .vah-tools.local.json
```

Use `--workflow cancellation` for the job workflow. Select `--engine bend` for Bend 2 or `--engine lean` for Lean 4. The full matrix includes all three and Python. Open the `scorecard.md` path printed by the CLI for proof, execution, application conformance and timings. The pinned formal tool profile uses Apple Silicon macOS. [Compare both workflows](docs/onboarding/ENGINE_MATRIX.md#compare-both-workflows)

## Test a rule in your own application

1. Pick a small calculation or sequence. Record a normal case, a boundary and a failure in [rulepin.json](examples/refunds/rulepin.json). Choose your own rule and adapter IDs.
2. Supply a trusted, standalone Python file that reads one JSON object and prints one JSON object. The [first app guide](docs/onboarding/FIRST_APP.md) includes a complete example you can adapt.
3. Review both files, register them in a trusted location outside the checkout and run `rulepin verify`. On a mismatch, use the printed replay command **before** changing the app.
4. Keep the expected results fixed while repairing the implementation. Review the new script and use `register app.py --replace`. A policy change requires a separate review and `--approve-rule` with the script unchanged. Keep the same registry for each operation.

Anyone who controls the local registry can change its approvals. Keep that file outside the author's control when independent review matters. Only run trusted code. See the [execution limits](ARCHITECTURE.md#enroll-a-rule-in-your-own-application) and [security guidance](SECURITY.md).

## Read the result before sharing it

- For external apps, `verify` returns 0 on agreement, 1 on mismatch and 2 for an inconclusive check. An exact replay of a mismatch returns 1. Use `verify --redact` for a summary without case values or replay. The refund comparison requires full evidence.
- A **target pass** covers the application cases that ran. A **verified model** covers its named laws and assumptions. The **execution status** tells you whether the required checks finished.
- For `vah run` and `vah replay`, exit `0` means the checks passed, `1` means a mismatch was observed, `2` means the result is inconclusive, and `3` means a required proof verdict is missing. A successful `vah matrix` includes the expected detection of broken fixtures and returns `0`. [Exit and replay details](docs/onboarding/ENGINE_MATRIX.md#cli-exits-and-evidence-redaction)
- Use synthetic inputs for shareable examples. Standard evidence can contain exact states and responses. For the built-in `state` field, `--redact-field state` on `run`, `replay` or `matrix` saves summary evidence without replay inputs. [Evidence and redaction](docs/onboarding/ENGINE_MATRIX.md#cli-exits-and-evidence-redaction)

[Architecture](ARCHITECTURE.md) · [Contributor checks](CONTRIBUTING.md) · [License](LICENSE)

The harness is licensed under [Apache License 2.0](LICENSE). [Rights and reuse](RIGHTS.md) explains the scope and the terms for third-party tools.
