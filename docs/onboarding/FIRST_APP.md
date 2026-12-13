# Check your first application

A customer pays $10. You refund $7. A second request for $4 must leave $3 available. This walkthrough changes one line so the second request goes through. You will see the exact difference, replay it and repair the application while the reviewed answers stay fixed.

![The first refund leaves $3. A correct app declines a second request for $4. The broken app accepts it and leaves a negative $1 balance.](../design/infographics/external-workflow.svg)

## 1. Install from trusted source

Use Python 3.12 on macOS or Linux. From the root of a trusted checkout, run the following. If you already installed the [release wheel](../RELEASE.md) in a fresh environment, start at step 2.

```sh
python3.12 -m venv .venv
. .venv/bin/activate
python -m pip install .
rulepin --version
```

The release reports `0.2.0`. The `vah` command remains available. The external example needs no server, formal compiler, database or payment account. It runs a self-contained, standard-library Python file. Only use scripts you trust. The local runner cannot isolate malicious code.

## 2. Review and enroll

Keep this terminal open. Use the commands here with `--registry "$owner"` throughout. The generic commands printed by `init` use your account default. This walkthrough uses a disposable registry outside the example. `init` copies two files into a new or empty directory. It never registers or runs the application.

```sh
work=$(mktemp -d)
owner="$work/operator.json"
cd "$work"
rulepin init refunds
cd refunds
cat app.py
cat rulepin.json
```

Review the code and the expected results separately. In `over-refund`, the second step must read `{"status":"EXCEEDS","remaining":300}`. Once satisfied, record both fingerprints and check them.

```sh
rulepin register app.py --registry "$owner"
rulepin doctor --project rulepin.json --registry "$owner"
rulepin verify --registry "$owner"
rulepin compare-refunds --registry "$owner"
```

Look for **11/11 cases completed · 0 mismatched**. The last command adds an independent Python calculation to the reviewed answers. It prints the location of a [scorecard](../engine-comparison/REFUND_COMPARISON.md). `verify` works for any enrolled rule. `run` exercises the built-in cancellation fixture.

## 3. Break the application and replay the failure

Save the good file and make the comparison use the original payment instead of the remaining balance. Leave `rulepin.json` alone.

```sh
cp app.py app.good
python -c 'from pathlib import Path; p = Path("app.py"); p.write_text(p.read_text().replace("elif cents > remaining:", "elif cents > paid:"))'
rulepin verify --registry "$owner"
```

The check stops with exit **2** because the script changed. Review that one-line change, then update only its fingerprint. Use this disposable test registry for the deliberate defect.

```sh
rulepin register app.py --replace --registry "$owner"
rulepin verify --registry "$owner"
```

Expect exit **1**. The first mismatch is `over-refund` at `/steps/1/remaining`, expected `300`, observed `-100`. Step indexes start at zero. Completed cases include failed cases.

**Copy the printed replay command now**, in the same directory. It includes the registry, run ID and case ID. An exact replay prints `Exact observation reproduced.` and exits **1** because the target still violates the rule. Inspect the new and original `runs/<id>/run.json` files. The original remains unchanged.

## 4. Repair and try a different rule

```sh
cp app.good app.py
rulepin register app.py --replace --registry "$owner"
rulepin verify --registry "$owner"
cd "$work"
rulepin init seats --example reservations
cd seats
cat app.py
cat rulepin.json
```

The refund check should pass again. Replaying the broken run with the repaired script stops on an identity mismatch. To reproduce it later, preserve the original script, project, registry, interpreter and runner versions along with the evidence.

After reviewing the [seat reservation example](../../examples/reservations/README.md), use the same operator file. Each adapter has a distinct entry.

```sh
rulepin register app.py --registry "$owner"
rulepin verify --registry "$owner"
```

Expect five passing cases. A person who did not reserve a seat cannot release it. Follow the example's instructions to exercise that defect.

## 5. Bring a rule of your own

Pick a standalone calculation. Write the expected objects independently. Save this as `rulepin.json` in another new folder and supply your own reviewed `app.py` that reads one JSON object from standard input and writes one JSON object to standard output.

```json
{
  "format": "rulepin.external/1",
  "rule": "cartons",
  "adapter": "packing-v1",
  "cases": [
    {"id": "empty", "input": {"items": 0}, "expected": {"boxes": 0}},
    {"id": "full", "input": {"items": 4}, "expected": {"boxes": 1}},
    {"id": "spill", "input": {"items": 5}, "expected": {"boxes": 2}}
  ]
}
```

For example, a box holds four items. A simple target for this exercise is

```python
import json
import sys

items = json.load(sys.stdin)["items"]
print(json.dumps({"boxes": (items + 3) // 4}))
```

Choose your own `rule` and a unique `adapter` key for the operator file. They can be the same. Use stable case IDs. Each ID starts with a letter or digit and can contain letters, digits, dots, hyphens and underscores up to 96 ASCII characters. Repeat the registration and verification commands in step 4. No harness source changes are needed. Each case gets a fresh process. For a sequence, group the operations into one input and include the result of each step in the expected output.

## When a check stops

| Symptom | Action |
| --- | --- |
| Registry missing or unknown adapter | Put `--registry "$owner"` **after** the command on every operation that uses it. Without that option the default is `~/.config/rulepin/registry.json`. `init` never takes a registry. |
| Application changed | Review the script. Use `register app.py --replace` with the same registry and unchanged manifest. |
| Project changed | Check the rule and cases, including formatting. Restore the original for a repair. For an authorized rule revision, keep the script fixed and use `register app.py --approve-rule` with the same registry. You cannot change both pins in one update. |
| Unexpected execution or output error | Check the trusted script locally. Use standard-library imports, a single JSON object on stdout and no network or child processes. See [limits](../../ARCHITECTURE.md#enroll-a-rule-in-your-own-application). |
| Evidence contains sensitive data | Use synthetic inputs. Before running, choose `verify --redact` for a summary without values or replay. This does not rewrite old runs. The refund comparison retains full observations. |

For a first contribution, record how long you spent choosing the rule separately from installing and connecting it, count integration lines, and note where you needed help. Include the failure, exact replay and repair outcomes in your review. Share only synthetic data. [Contributor guide](../../CONTRIBUTING.md)
