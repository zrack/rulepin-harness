# RulePin Harness v0.2.0-rc.1

**Historical candidate.** For current instructions use the [v0.2.0 release guide](RELEASE.md). To reproduce this candidate use the [original public source](https://github.com/zrack/rulepin-harness/tree/3dd4c8f2e949705d03c9e55f2788a2edd7fee337) and package version `0.2.0rc1`. The [v0.1.0 release](https://github.com/zrack/rulepin-harness/releases/tag/v0.1.0) remains available.

## What to try

- [Enroll your first application](onboarding/FIRST_APP.md). A trusted Python file reads one JSON object per case and returns one object. Keep the owner registry outside the app. Test a repair without accepting a new expected result.
- Exercise [partial refunds](../examples/refunds/README.md) and [seat reservations](../examples/reservations/README.md). Reproduce a negative balance or an unauthorized seat release and confirm that the repair restores conformance.
- [Compare the refund references](engine-comparison/REFUND_COMPARISON.md). All four found the same four failing cases. Each formal tool also rejected a deliberate violation of its model's duplicate rule.
- Run the [cancellation demo](../README.md#run-the-local-demo) and [library matrix](onboarding/ENGINE_MATRIX.md) from a matching installation. Both `rulepin` and `vah` remain available.

## Install a candidate wheel

Check the supplied digests against a trusted copy of the checksums. From a directory containing the candidate files, use Python 3.12 and a new environment.

```sh
shasum -a 256 -c SHA256SUMS
python3.12 -m venv .rc
. .rc/bin/activate
python -m pip install ./verified_application_harness-0.2.0rc1-py3-none-any.whl
python -m pip check
rulepin --version
rulepin doctor
rulepin run
```

The built-in fixtures need loopback access. External applications need a POSIX host and only the Python standard library in the target. Package installation requires dependencies from a trusted index or a local cache. Do not run scripts supplied by an untrusted contributor. Read the [trust and evidence limits](../SECURITY.md).

## Rebuild and qualify from public source

From the public checkout, build the source archive and wheel. Install the wheel into a different clean environment. For a repeatable wheel timestamp use `SOURCE_DATE_EPOCH=1797033600`. Release testing used build 1.6.1 and setuptools 84.2.1.

```sh
python3.12 -m venv .builder
.builder/bin/python -m pip install build==1.6.1
SOURCE_DATE_EPOCH=1797033600 .builder/bin/python -m build
python3.12 -m venv .candidate
.candidate/bin/python -m pip install dist/verified_application_harness-0.2.0rc1-py3-none-any.whl
.candidate/bin/python scripts/check_candidate.py
```

The last command runs from temporary application directories and exercises the installed entry points. It checks registration, refusal of changed answers, both seeded failures, exact replay, redaction, repair and the Python refund comparison. Ordinary CI runs this check in addition to the [contributor suite](../CONTRIBUTING.md).

For release verification, supply the [pinned tool profile](onboarding/ENGINE_MATRIX.md). This requires all four refund references on both variants, the formal controls, the 104-case cancellation and 106-case library experiments per engine, and eight additional M2 replays. A skipped tool check cannot qualify a formal profile.

```sh
.candidate/bin/python scripts/check_candidate.py --tools .vah-tools.local.json
```

The formal profile has been exercised on Apple Silicon macOS. Human onboarding and formal verification on a second host remain open. External applications are self-contained scripts. This candidate adds no hosted service, general command execution, production payment processing or authenticated approval service.

## Upgrade and recovery

Preserve existing environments, source identities and full evidence before upgrading. New cancellation results use `CANCELED`. Existing `CANCELLED` inputs and supported older replay profiles remain readable. A matching identity is still required for replay. Use the previous environment for other historical records. Never rewrite an archived result to make it match. An external app can be repaired under an unchanged reviewed manifest. Keep the pre-repair bytes to reproduce the original failure.

To remove the candidate, use `python -m pip uninstall verified-application-harness` in its environment and return to the previous environment. Operator registries and evidence are separate local files. Uninstallation leaves them in place.
