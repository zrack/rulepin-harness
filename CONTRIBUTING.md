# Contributing

## First contribution

[Run an application outside this repository](docs/onboarding/FIRST_APP.md). Use the refund or seat example, introduce the documented defect, follow the printed replay command and verify a repair. Then try a rule of your own. Report the time to define the rule separately from integration, any assistance and the number of lines needed to connect it. Keep registries and runs local.

## Working with source

Use Python 3.12 and a fresh virtual environment. For a demo, follow the [README](README.md#run-the-local-demo). To edit the harness, install the trusted checkout in editable mode. Reinstall after changing package metadata, dependencies or command names.

```sh
python -m pip install -e '.[test]'
rulepin doctor
rulepin doctor --workflow library-loan
```

The CLI checks the loaded files against the checkout before validation, execution and replay. A stale install exits `2`. For an intentional historical replay, use a separate matching checkout and environment. Preserve the original evidence directory. A change in contract or implementation can invalidate exact replay.

## CI and release checks

CI builds a wheel, installs it in a separate environment and runs `python scripts/check_candidate.py` using that environment. The check exercises both applications, pin changes, replay, redaction, repair and the Python refund comparison. The [release candidate guide](docs/RELEASE_CANDIDATE.md) covers the additional pinned tool checks.

Run the [local demo](README.md#run-the-local-demo) and [replay the failure](README.md#replay-a-saved-failure) to see what the harness records. Read the [architecture guide](ARCHITECTURE.md) before changing a workflow or an adapter.

CI installs a regular package to exercise the installed entry points. With Git and local loopback access, run these commands in a separate, clean environment.

```sh
python -m pip install '.[test]'
python -m pytest -q
```

Tests that invoke the pinned formal engines require the [tool profile](docs/onboarding/ENGINE_MATRIX.md#run-the-tool-backed-regression-suite). The rest of the suite covers Python conformance, replay, redaction, failure exits and behavioral drift.

Use U.S. English spelling for new code, including identifiers, comments, and user-facing strings. Preserve existing external identifiers and provide compatibility when migrating a released value.

When changing a rule, update the reviewed contract and expected cases independently of the target. Include the result for a correct fixture and a deliberately broken fixture. For engine changes, run both workflow matrices and report the proof and target outcomes separately.

Share synthetic fixtures and the smallest reproducible case. Follow the [security policy](SECURITY.md) for sensitive reports.
