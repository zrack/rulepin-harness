# Contributing

Run the [local demo](README.md#run-the-local-demo) and [replay the failure](README.md#replay-a-saved-failure) to see what the harness records. Read the [architecture guide](ARCHITECTURE.md) before changing a workflow or an adapter.

Use Python 3.12 or newer, Git and a terminal with permission to run local loopback fixtures. In an activated virtual environment, run:

```sh
python -m pip install '.[test]'
python -m pytest -q
```

Tests that invoke the pinned formal engines require the [tool profile](docs/onboarding/ENGINE_MATRIX.md#run-the-tool-backed-regression-suite). The rest of the suite covers Python conformance, replay, redaction, failure exits and behavioral drift.

Use U.S. English spelling for new code, including identifiers, comments, and user-facing strings. Preserve existing external identifiers and provide compatibility when migrating a released value.

When changing a rule, update the reviewed contract and expected cases independently of the target. Include the result for a correct fixture and a deliberately broken fixture. For engine changes, run both workflow matrices and report the proof and target outcomes separately.

Share synthetic fixtures and the smallest reproducible case. Follow the [security policy](SECURITY.md) for sensitive reports.
