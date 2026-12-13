# RulePin Harness v0.2.0

You can now check a trusted Python script against reviewed JSON cases, replay a mismatch and test the repair while keeping the answers fixed. The package supplies the `rulepin` and `vah` commands.

## What to try

- [Enroll your first application](onboarding/FIRST_APP.md). A trusted Python file reads one JSON object per case and returns one object. Keep the owner registry outside the app. Test a repair without accepting a new expected result.
- Exercise [partial refunds](../examples/refunds/README.md) and [seat reservations](../examples/reservations/README.md). Reproduce a negative balance or an unauthorized seat release and confirm that the repair restores conformance.
- [Compare the refund references](engine-comparison/REFUND_COMPARISON.md). All four found the same four failing cases. Each formal tool also rejected a deliberate violation of its model's duplicate rule.
- Run the [cancellation demo](../README.md#run-the-local-demo) and [library matrix](onboarding/ENGINE_MATRIX.md) from a matching installation. Both `rulepin` and `vah` remain available.

## Install the release wheel

Download the wheel, source archive and `SHA256SUMS` from [GitHub Releases](https://github.com/zrack/rulepin-harness/releases/tag/v0.2.0). If you use the GitHub CLI, run this in an empty directory.

```sh
gh release download v0.2.0 --repo zrack/rulepin-harness --pattern '*.whl' --pattern '*.tar.gz' --pattern SHA256SUMS
```

Check the supplied digests against a trusted copy of the checksums. From a directory containing the three downloaded files, use Python 3.12 and a new environment.

```sh
shasum -a 256 -c SHA256SUMS
python3.12 -m venv .rulepin
. .rulepin/bin/activate
python -m pip install ./verified_application_harness-0.2.0-py3-none-any.whl
python -m pip check
rulepin --version
rulepin doctor
rulepin run
```

The built-in fixtures need loopback access. External applications need a POSIX host and only the Python standard library in the target. Package installation requires dependencies from a trusted index or a local cache. Do not run scripts supplied by an untrusted contributor. Read the [trust and evidence limits](../SECURITY.md).

## Rebuild and qualify from public source

From the [public v0.2.0 source](https://github.com/zrack/rulepin-harness/tree/v0.2.0), build the source archive and wheel. Install the wheel into a different clean environment. For a repeatable wheel timestamp use `SOURCE_DATE_EPOCH=1797033600`. Release testing used build 1.6.1 and setuptools 84.2.1.

```sh
python3.12 -m venv .builder
.builder/bin/python -m pip install build==1.6.1
SOURCE_DATE_EPOCH=1797033600 .builder/bin/python -m build
python3.12 -m venv .candidate
.candidate/bin/python -m pip install dist/verified_application_harness-0.2.0-py3-none-any.whl
.candidate/bin/python scripts/check_candidate.py
```

The last command runs from temporary application directories and exercises the installed entry points. It checks registration, refusal of changed answers, both seeded failures, exact replay, redaction, repair and the Python refund comparison. Ordinary CI runs this check in addition to the [contributor suite](../CONTRIBUTING.md).

For release verification, supply the [pinned tool profile](onboarding/ENGINE_MATRIX.md). This requires all four refund references on both variants, the formal controls, the 104-case cancellation and 106-case library experiments per engine, and eight additional M2 replays. A skipped tool check cannot qualify a formal profile.

```sh
.candidate/bin/python scripts/check_candidate.py --tools .vah-tools.local.json
```

The formal profile has been exercised on Apple Silicon macOS. Human onboarding and formal verification on a second host remain open. External applications are self-contained scripts. This release adds no hosted service, general command execution, production payment processing or authenticated approval service.

## Upgrade and recovery

Keep your old environment and full evidence. Install the new wheel in a fresh environment first. Use the old run directory and the original run ID and case in the saved replay command.

- **Built-in runs.** The reader accepts matching v0.2.0-rc.1 cancellation runs and both workflow matrices. It also supports the earlier v0.1.0 profiles. New cancellation results use `CANCELED`. Existing `CANCELLED` inputs remain readable. A changed target, contract, reference or required tool identity still stops replay.
- **External apps.** Keep the original script, reviewed case file, registry and matching Python runtime. Reproduce the failure before registering a repaired script. Summary-only evidence cannot be replayed.
- **Reading the result.** An ordinary replay that reproduces a failed target exits 1. A matrix replay that reproduces its expected failure exits 0. Exit 2 means the check was inconclusive. Restore the matching environment and inspect the reason before retrying. Never edit a saved run to force a match.

To roll back, reactivate the previous environment. To remove the new installation, use `python -m pip uninstall verified-application-harness` in its environment. The operator registry and saved runs are separate local files and remain in place. The [v0.1.0 release](https://github.com/zrack/rulepin-harness/releases/tag/v0.1.0) remains available.
