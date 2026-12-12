# Run the verification engine comparison

The tested profile uses macOS on Apple Silicon, Python 3.12.16 and Node 26.12.1. The package contains the two built-in workflow models and the external refund models. Choose `--workflow cancellation` (the default) or `--workflow library-loan`. Each formal adapter expects the pinned external verifier on disk. Its preparation step verifies tool identity, checks the original model, rejects the workflow’s fixed-law mutation with the laws unchanged, checks the restored model and a semantics-preserving refactor, then prepares the executable bridge.

| Engine | Tested configuration | Setup |
| --- | --- | --- |
| Bend | Bend 2.0.40, BendTT kernel built with Lean 4.34.0, Node 26.12.1 | [Install the pinned tools](#install-the-pinned-tools) |
| Dafny | Dafny 4.11.0 and its bundled Boogie and Z3 4.12.1, Python compilation backend | [Archive, official release and verifier settings](../../contracts/workflow-cancel/dafny/README.md) |
| Lean | Standalone Lean 4.34.0 with its kernel and an executable model | [Install the pinned tools](#install-the-pinned-tools) |
| Python | Installed VAH package and its independent in-process model | Uses the same target, scenarios and comparator. Formal proof is `NOT_CONFIGURED`. |

Install VAH as described in the [README](../../README.md). Supply a local JSON profile with absolute paths to the designated executables. The generic tools profile below shows the directory layout. The Dafny adapter locates the verified release archive beside the extracted distribution, or accepts its path in `dafny_archive`.

```json
{
  "bend": "/path/to/bend/bin/bend",
  "kernel": "/path/to/kernel/bendtt",
  "node": "/path/to/node",
  "dafny": "/path/to/dafny/dafny",
  "z3": "/path/to/dafny/z3/bin/z3-4.12.1",
  "python": "/path/to/python3.12",
  "lean": "/path/to/lean-4.34.0-darwin_aarch64/bin/lean"
}
```

Save it as `.vah-tools.local.json` in the checkout. It is ignored by Git. Missing or incompatible tools appear in the scorecard and cause selected formal runs to return a nonzero exit.

```sh
vah matrix --workflow library-loan --tools .vah-tools.local.json
vah matrix --workflow cancellation --tools .vah-tools.local.json
vah matrix --engine bend --tools .vah-tools.local.json
vah matrix --engine dafny --tools .vah-tools.local.json
vah matrix --engine lean --tools .vah-tools.local.json
vah matrix --engine python
```

Each invocation creates a fresh directory under `runs/`. Read `scorecard.md` for the results and `scorecard.json` for the metrics. Each engine directory contains its own proof transcript, oracle observations, correct/defective target records and counterexample replays. A matrix exit of 0 means the selected experiment reproduced the expected behavior, including intentional failures. `expanded_acceptance` requires all four engines and at least 100 generated cases for current matrix runs. Ordinary `vah run` returns 1 for a behavioral mismatch.

## Compare an external refund app

Complete the [first app guide](FIRST_APP.md) through registration. From the refunds folder, run `rulepin compare-refunds --registry "$owner"` for Python. Append `--engine python --engine dafny --tools /absolute/path/to/tools.json` for two references or `--all --tools /absolute/path/to/tools.json` for all four. The tool profile has the same format as above.

The [comparison](../engine-comparison/REFUND_COMPARISON.md) uses one recorded application run for all references. The command returns 0 for agreement, 1 for a target mismatch and 2 for an incomplete check or a disagreement with reviewed answers. Replay with `rulepin replay --project rulepin.json --registry "$owner" --run APPLICATION_RUN_ID --case over-refund`. Use the external application ID printed by the CLI. An exact replay of a failing target exits 1. This differs from the built-in matrix experiment below.

## Install the pinned tools

For Dafny, extract the official macOS ARM64 release and keep the release archive alongside the extracted directory. The adapter checks the archive and installed files against the pinned distribution. [Dafny setup and digest](../../contracts/workflow-cancel/dafny/README.md)

For Bend and Lean, download the Apple Silicon assets below into a scratch directory. Verify the archives before extracting them. Use the Lean executable directly from the extracted distribution. [Bend 2.0.40 release](https://github.com/bendlang/bend/releases/tag/v2.0.40) · [Lean 4.34.0 release](https://github.com/leanprover/lean4/releases/tag/v4.34.0)

```sh
echo 'b2be003b041eb6cfc65326be18f79eb2e0bae2189be79a18c507e661b4b6900b  bend-2.0.40-darwin-arm64.tar.gz' | shasum -a 256 -c -
echo '69f263fa6e21bbc2466bbfb1affcd92479ee2714c883a07de548e099a5922932  lean-4.34.0-darwin_aarch64.tar.zst' | shasum -a 256 -c -
```

After both digests match, extract the archives in that directory and build BendTT from the release's kernel source.

```sh
tar xf bend-2.0.40-darwin-arm64.tar.gz
tar xf lean-4.34.0-darwin_aarch64.tar.zst
mkdir kernel
cp bend/bend2/bendtt.lean kernel/
cd kernel
../lean-4.34.0-darwin_aarch64/bin/lean -c bendtt.c bendtt.lean
../lean-4.34.0-darwin_aarch64/bin/leanc -O3 -DNDEBUG bendtt.c -o bendtt
shasum -a 256 bendtt
```

The expected BendTT executable SHA-256 is `7742fd5db4799db967e784df997263e9df673122608c3fdacd375dd55c4a325a`. The pinned Node executable is the Apple Silicon Homebrew `26.12.1_1` build with SHA-256 `92a0c4293164f55741d9b3fbf00bd61c50263ccfa847b583348f5eb5f64f6d08`. The adapter checks those executable bytes before running a proof or bridge. If a pinned build is unavailable, run the Python baseline or another configured formal engine.

## Check readiness

```sh
rulepin doctor --workflow library-loan
rulepin doctor --engine bend --engine dafny --engine lean --tools .vah-tools.local.json
```

Check the loaded source or package, revision and digest. With no selected engine, only Python and local loopback are required. A requested but missing tool, an invalid contract or a mismatched install exits 2. An available tool still needs its pinned matrix checks. `--contract` supports the cancellation profile for `doctor`, `validate`, `run` and `replay`. Both registered workflows support `matrix`. Replay reads the workflow from the run.

## Replay independently

| Output | Question it answers |
| --- | --- |
| Experiment | Did the normal fixture match, did the required checks run, and did all deliberate controls fail and replay as expected? |
| Execution | Did all target trials finish? A completed trial can contain a mismatch. |
| Normal target | What happened on the ordinary fixture? `NOT_RUN` means the engine did not reach it. |
| Proof | What did the verifier establish about the model? Python reports `NOT_CONFIGURED`. |

For a newly discovered failure, copy the command printed alongside the first divergent step. For example, if a third cancellation incorrectly changes a completed job and the retained case is `generated-030`, run the following command with the affected run ID.

```sh
rulepin matrix-replay --engine python --variant correct --run RUN_ID --case generated-030
```

A passing fixture produces no such counterexample. Find the recorded observations under `runs/RUN_ID/python/correct.json`. Preserve any original `--tools` and `--runs-dir` options. Exact replay checks the original implementation and uses the saved inputs without regenerating the suite. A repair on different source needs a new run. Archived v1 matrices only support the intentional controls.


The completed matrix retains the exact ordered scenarios before checking any engine and binds them to the results by SHA-256. Use the run ID shown by the CLI and a counterexample listed in that engine's JSON record. This reproves the selected engine, checks the bound toolchain and runtime identities, resets a fresh fixture, and compares the repeated observations with the saved mismatch.

```sh
vah matrix-replay --tools .vah-tools.local.json --engine dafny --variant M2 \
  --run RUN_ID --case cancel-completed
```

For circulation, replay `M2` with `--case checkout-then-reserve`, `M1` with `--case reserve-then-checkout` or `M3` with `--case loan-cycle`. Use a run ID from your circulation matrix. Replay reads the workflow identity and exact ordered inputs from that run.

For cancellation, use `cancel-queued` for M1 and `cancel-running` for M3. For either workflow, select the same engine as the original run. Omit `--tools` for Python. A successful counterexample reproduction returns 0 and reports the observed target conformance as `FAIL`. If you stored the run outside `runs/`, supply its parent directory with `--runs-dir`.

## Run the tool-backed regression suite

After activating the project environment, install the test dependencies, set the variables below from your local profile and run the suite. The matrix command reads the profile directly.

```sh
python -m pip install '.[test]'
export VAH_TEST_BEND_TOOLS="$PWD/.vah-tools.local.json"
export VAH_TEST_LOAN_DAFNY_PROFILE="$VAH_TEST_BEND_TOOLS"
export VAH_LEAN="$(python -c 'import json, os; print(json.load(open(os.environ["VAH_TEST_BEND_TOOLS"]))["lean"])')"
export VAH_TEST_DAFNY="$(python -c 'import json, os; print(json.load(open(os.environ["VAH_TEST_BEND_TOOLS"]))["dafny"])')"
export VAH_TEST_Z3="$(python -c 'import json, os; print(json.load(open(os.environ["VAH_TEST_BEND_TOOLS"]))["z3"])')"
export VAH_TEST_DAFNY_PYTHON="$(python -c 'import json, os; print(json.load(open(os.environ["VAH_TEST_BEND_TOOLS"]))["python"])')"
python -m pytest -q
```

## Compare both workflows

Run both workflow matrices, then substitute the printed run IDs below. The two source scorecards remain next to the combined report so its links work.

```sh
comparison=runs/comparison
mkdir -p "$comparison/cancellation" "$comparison/library-loan"
cp runs/CANCELLATION_RUN_ID/scorecard.* "$comparison/cancellation/"
cp runs/LIBRARY_RUN_ID/scorecard.* "$comparison/library-loan/"
python scripts/update_workflow_scorecard.py \
  "$comparison/cancellation/scorecard.json" \
  "$comparison/library-loan/scorecard.json" \
  --output-dir "$comparison"
```

## Review behavioral drift

Use `rulepin drift --workflow external --baseline REVIEWED_COMMIT` for the bundled case packs, enrollment, comparison code and refund models. Application scripts are reviewed separately. The drift check examines the harness checkout. For an enrolled app outside it, `doctor --project rulepin.json` checks both registered pins, including script identity. Supply the same `--registry` used at enrollment.

Use an installed VAH command and a local Git checkout containing the approved revision. Supply the reviewed commit SHA for a repeatable baseline. A local ref such as `origin/main` resolves to its current commit in that checkout. Run the check before staging or committing a repair.

```sh
vah drift --baseline REVIEWED_COMMIT
vah drift --repo . --baseline REVIEWED_COMMIT --workflow library-loan --json
```

VAH compares the files on disk with the selected commit, including working edits. The default covers both built-in workflows and external behavioral sources. The report names each affected workflow, the source's role and path, before/after SHA-256 values, and a unified diff. A deleted source has a null after-hash in JSON. For the library module containing both target and comparator, the comparison uses the parsed checker code and its top-level bindings. Editing the fixture alone leaves that comparison unchanged. Shared checker or adapter changes can appear under both workflows.

| Exit | Meaning |
| ---: | --- |
| 0 | The enrolled behavioral sources match the selected baseline. |
| 1 | At least one enrolled source changed. Read the diff before accepting the repair. |
| 2 | The comparison could not complete. Check the repository, baseline revision and reported path. |

Pull requests report drift against their base commit in the project-integrity job. A changed baseline produces a review warning and a diff in the job log. An incomplete check fails the job. Use the CLI exit code directly when a repair must preserve all enrolled sources. Run the engine matrix separately to measure proof and target conformance.

## CLI exits and evidence redaction

For the conventional cancellation runner, including `vah replay`, incomplete execution takes precedence over an unmet proof requirement. An unmet proof requirement takes precedence over an observed mismatch. The run summary retains the three outcomes independently.

| Code | Conventional run or replay |
| ---: | --- |
| 0 | Required cases completed and matched under the selected proof policy. |
| 1 | Required cases completed with an observed mismatch. A replay of a mismatch returns 1. |
| 2 | The request or execution was inconclusive, including invalid evidence, invalid configuration, limits, an oracle disagreement or a fixture timeout. |
| 3 | Cases completed and the selected contract still requires a formal verdict that this runner cannot supply. |

`vah matrix` returns 0 when the selected experiment succeeds, including its intentional negative controls, and 2 when a target fails unexpectedly or the experiment is incomplete. `vah matrix-replay` returns 0 for successful reproduction and 2 when unable to reproduce. Read the reported conformance separately.

```sh
vah run --variant M2 --redact-field state
vah matrix --workflow library-loan --engine python --redact-field state
```

`state` is the payload field in both enrolled workflows. Its value can also appear in case labels, diffs, diagnostic text and scenario digests. Selecting it keeps the run outcomes and counts, plus statuses and timings in the matrix, and withholds the detailed artifacts and console diagnostics. Redaction applies before the first evidence write. The manifest hashes the bytes actually retained. The comparison and the matrix's immediate counterexample checks still use the exact inputs in memory.

Redacted summaries carry `replayable: false`. A matrix summary keeps `selected_passed` for the execution result and leaves `expanded_acceptance` false because a later independent replay needs the omitted artifacts. Redacted runs cannot be used as sources for replay. To make a private summary of a replay from a separate full run, pass `--redact-field state` to `vah replay`. Keep the source record wherever its unredacted data is authorized.
