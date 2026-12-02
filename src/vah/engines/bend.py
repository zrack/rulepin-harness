"""Proof and executable-oracle adapter for the enrolled Bend cancellation model."""

import json
import os
import shutil
import subprocess
from pathlib import Path

from ._bend_tools import capture, inspect_tools, sha256, success, verify_bridge, verify_proofs

# Each pin comes from the independently recorded VAH-SPIKE-001 result.
INPUT_PINS = {
    "model.bend": "abb21a967f478dcddb6b7aca6cd1a828c08f0bc6e60c52168da900705f625a31",
    "LAWS.bend": "a56996f9eb348fd6dd6e6af45f24b821f3a20cadf83b182efe79b123970ba249",
    "PROOF.bend": "a8731e3af68d7e073f178c715d0878b1f8c24bd3b9f4b3bd71e15f13425ac839",
    "bridge.mjs": "835dc7b402259c6b1e2dbdd76a8a88fcd183d7b8912ee5f497a91c54132eaa59",
    "bridge-cases.json": "dce84ded77adb1bbc134e1924a5cb8d0ddb855c926a3fa782df1dcce873fc2b1",
}
NODE_PIN = "92a0c4293164f55741d9b3fbf00bd61c50263ccfa847b583348f5eb5f64f6d08"
STAGES = {"valid": "valid", "negative": "broken", "restored": "restored", "refactor": "refactor"}


def _report():
    return {
        "status": "ERROR",
        "method": "Bend 2 type check and BendTT kernel verdict",
        "law_ids": ["CANCEL-01", "CANCEL-02", "CANCEL-03", "CANCEL-04"],
        "versions": {},
        "checks": {name: {"status": "ERROR", "attempted": False, "seconds": None} for name in STAGES},
        "build_seconds": None,
        "source_hashes": {},
        "effort": {},
        "assumptions": ["Exactly four job states, one cancellation operation and the approved wire mapping.",
                        "The pinned Bend front end translates the proof to the separately built BendTT kernel."],
        "integration_notes": ["The release needs a separately built BendTT kernel for verdict. The shipped "
                              "ES-module backend and Node run the pure model across a strict JSON bridge."],
        "limitations": ["The tested executable profile is macOS arm64; other tool builds require review.",
                        "Model proofs do not establish target conformance, translator soundness or HTTP correctness."],
    }


def _collect_checks(report, experiment, timings):
    for name, source_name in STAGES.items():
        variant = experiment["variants"].get(source_name)
        if variant is None:
            continue
        methods = variant["checks"]
        statuses = tuple(methods.get(key, {}).get("status") for key in ("ordinary", "verdict"))
        if statuses == ("CHECK_PASS_ONLY", "VERDICT_PASS"):
            status = "FAIL" if name == "negative" else "PASS"
        elif statuses == ("FAIL", "FAIL"):
            status = "REJECTED" if name == "negative" else "FAIL"
        else:
            status = "ERROR"
        report["checks"][name] = {
            "status": status, "seconds": timings.get(source_name), "attempted": True,
            "exit": methods.get("verdict", {}).get("exit"), "methods": methods,
            "hashes": variant["source_sha256"],
        }
    if "refactor" in experiment["variants"]:
        report["effort"]["refactor_attempts"] = 1
        report["effort"]["refactor_seconds"] = timings.get("refactor")
        report["effort"]["refactor_change"] = "Extract the transition into a helper, preserve the public cancel function."


def _oracle(node, work, environment, module_hash):
    def execute(scenarios):
        if sha256(work / "bridge.mjs") != INPUT_PINS["bridge.mjs"] or sha256(work / "compiled-model.mjs") != module_hash:
            raise ValueError("Bend bridge or compiled oracle changed after verification")
        observations = []
        for scenario in scenarios:
            wire = {"initial_state": scenario["initial_state"], "steps": scenario["steps"]}
            result = capture(node, ["bridge.mjs", json.dumps(wire, separators=(",", ":"))], work, environment)
            success(result)
            rows = json.loads(result["stdout"])
            if not isinstance(rows, list) or len(rows) != len(wire["steps"]):
                raise ValueError("Bend bridge returned the wrong observation count")
            observations.append(rows)
        return observations

    return execute


def prepare(source: Path, work: Path, tools: dict[str, Path]):
    """Check the source-bound positive/negative gates and prepare the restored compiled oracle."""
    report = _report()
    experiment = {"variants": {}}
    timings = {}
    try:
        missing = [name for name in ("bend", "kernel", "node")
                   if not tools.get(name) or not Path(tools[name]).is_file()]
        if missing:
            report.update(status="UNAVAILABLE", diagnostic="Missing local tools: " + ", ".join(missing))
            return report, None
        bend, kernel, node = (Path(tools[k]).resolve() for k in ("bend", "kernel", "node"))
        work = work.resolve()
        work.mkdir(parents=True, exist_ok=True)
        if any(work.iterdir()):
            raise ValueError("Bend preparation requires an empty work directory")
        for name, pin in INPUT_PINS.items():
            shutil.copyfile(source / name, work / name)
            digest = report["source_hashes"][name] = sha256(work / name)
            if digest != pin:
                raise ValueError(f"{name} differs from the enrolled workflow.cancel model profile")
        if sha256(node) != NODE_PIN:
            raise ValueError("Node does not match the reviewed executable for the Bend bridge")
        environment = {"PATH": os.defpath, "TMPDIR": str(work), "BENDTT": str(kernel), "BEND_NO_TELEMETRY": "1"}
        identity = report["toolchain"] = {}
        inspect_tools(identity, bend, kernel, node, work, environment)
        report["versions"] = {
            "bend": identity["bend_version"]["stdout"].strip(), "node": identity["node_version"]["stdout"].strip(),
            "kernel": "BendTT from Bend 2.0.40, independently compiled with Lean 4.34.0",
        }
        try:
            verify_proofs(experiment, work, bend, environment, refactor=True, timings=timings)
        finally:
            _collect_checks(report, experiment, timings)
        if any(item["status"] != ("REJECTED" if name == "negative" else "PASS")
               for name, item in report["checks"].items()):
            report["status"] = "ERROR" if any(c["status"] == "ERROR" for c in report["checks"].values()) else "FAIL"
            report["diagnostic"] = "The positive, negative, restoration or refactor verdict missed its expected outcome"
            return report, None
        if sha256(work / "model.bend") != report["source_hashes"]["model.bend"]:
            raise ValueError("Build input differs from restored proof input")
        try:
            verify_bridge(experiment, work, bend, node, environment, timings=timings)
        finally:
            report["build_seconds"] = timings.get("build")
            report["bridge"] = experiment.get("bridge", {})
        if not all(row["matched"] for row in report["bridge"]["cases"]):
            raise ValueError("Compiled Bend oracle disagreed with its independent golden table")
        report["status"] = "VERIFIED"
        return report, _oracle(node, work, environment, report["bridge"]["module_sha256"])
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        report["diagnostic"] = str(error)[:1000]
        return report, None
