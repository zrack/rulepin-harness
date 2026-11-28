# Dafny cancellation model

Dafny checks four named lemmas over a four-constructor datatype. The finite model is total, and cancellation takes one input state. The independent law file also quantifies idempotence over every state. The driver has a separate obligation for bounded indexing while translating canonical scenarios to executable calls.

| Specification | Obligation |
| --- | --- |
| CANCEL-01 | `Cancel01` requires both queued and running jobs to become cancelled. |
| CANCEL-02 | `Cancel02` preserves cancelled jobs. |
| CANCEL-03 | `Cancel03` preserves completed jobs. |
| CANCEL-04 | `Cancel04` proves idempotence by cases over the datatype. |

## Reproduce

The observed environment used the official Dafny 4.11.0 ARM64 macOS archive, its bundled Z3 4.12.1 and CPython 3.12.16. The archive's GitHub-published SHA-256 is `c90c75e7d5db9c6ccbb7127840dfe43f0ac938b039a7ebed146d8ead383a572f`. Choose the matching archive and compare its digest with the asset metadata before unpacking. The release includes the verifier and Boogie. Its Python backend emits its runtime with the generated program. [Official v4.11.0 release](https://github.com/dafny-lang/dafny/releases/tag/v4.11.0) · [Official platform and backend guide](https://dafny.org/dafny/Installation)

Keep the original archive beside the extracted `dafny/` directory. Before using any executable, the adapter checks the archive against its pinned release digest and compares all extracted files, including the solver, compiler and Boogie, against the archive. It also binds the generated runtime, driver and model to the successful build by hash and rechecks them before each scenario batch.

With the project installed, the following runs the focused integration test on the qualified Apple Silicon macOS profile. Supply the actual locations of the unpacked executables. The third variable can point to a separate pinned Python interpreter when needed.

```sh
VAH_TEST_DAFNY=/path/to/dafny/dafny \
VAH_TEST_Z3=/path/to/dafny/z3/bin/z3-4.12.1 \
VAH_TEST_DAFNY_PYTHON=/path/to/python3.12 \
python -m pytest -q tests/test_dafny_engine.py
```

The adapter assembles the model, laws and driver in a fresh working directory. It first verifies the valid source. In the negative check it changes only the completed-state transition to return cancelled. It then restores the original bytes and checks a semantics-preserving rewrite of cancellation into a conditional. Each version must produce all five named verification groups. The negative check requires the verifier to identify the failed postcondition in `Cancel03` and accept the other groups.

Finally, the adapter builds the restored source with verification enabled and checks the generated executable against all four repeated-cancel scenarios. The host encodes the initial state and number of cancellation operations. The compiled Dafny program applies each transition and emits the observed states. The source profile pins the exact model, driver and obligations to exclude unreviewed axioms, suppression attributes, external declarations, and precondition changes. Updating these files requires updating the reviewed source pins.
