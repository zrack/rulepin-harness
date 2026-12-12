"""Checked one-step refund models. The caller owns request order and ID history."""

import json
import os
from pathlib import Path
import re
import subprocess
import sysconfig
from time import perf_counter

from .engine_registry import METHODS
from .engines import dafny, lean
from .engines._bend_tools import capture, inspect_tools, sha256, success
from .engines.bend import NODE_PIN
from .engines.loan_dafny import _bundled_tools


PINS = {
    "bend": {
        "LAWS.bend": "8176e373e636ecbff4267eaf5f8b49fe5e3d02b6fed30caf26d4f04946d620cc",
        "PROOF.bend": "41e76b81e0ca495590f8e0a848c7c33895b723fbf7d59d354ed925f0a6f03fe7",
        "bridge.mjs": "79cae62d7f7f34f96e86bca46c8089c47bd6f3fa3e8ac7100ddeabd57be7221d",
        "model.bend": "48fc5d904d78f0170db13f6b5407cd426984a348f6d0990574d97a0da93dd61c"
    },
    "dafny": {
        "Driver.dfy": "9f911408364a126ca92a699779f40aa5ccf3424a0debd8a8bd6164648ce7e52d",
        "Laws.dfy": "b1a641319ff4b5ad19456f1168d51e63932bcb098cf085139e325b77677dbdb0",
        "Model.dfy": "c7a565adc5f44cabf426b3b847a5a96fed2a085d47fbe070e429a8a976c447d9"
    },
    "lean": {
        "Audit.lean": "a1eb8aab86860bb69b96342906c80e2da6fa25a356f9b934be8f3c661b62d411",
        "Bridge.lean": "ff01203b5a7027f80e1def85b880ecaee6e41276807b6d01b74e77c527b25c09",
        "Laws.lean": "1e50bd278c09e397ff4517f96e784db41aa5db485e76603dc62a7fcab2d9385f",
        "Model.lean": "9c97691b24452a74c989a85804fe9c21ca3e28d124671ec08eccf7370814a4be"
    }
}
REQUIRED = {"bend": ("bend", "kernel", "node"), "dafny": ("dafny", "z3"), "lean": ("lean",)}
SCOPE = {
    "bend": ("U32 routing for each guard combination and concrete exact/excess boundary witnesses. "
             "The JS bridge maps all nonpositive requests to zero. No general proof of guard arithmetic."),
    "dafny": ("Four integer transition postconditions, including nonnegative remaining balance "
              "on successful refunds."),
    "lean": "Four integer transition equalities under their branch predicates, audited without axioms.",
}
STATUSES = {"DUPLICATE", "INVALID", "EXCEEDS", "REFUNDED"}
PROBES = [(100, -1, True), (100, -1, False), (0, 0, False), (100, 101, False),
          (100, 99, False), (100, 100, False), (1_000_000, 1, False)]
EXPECTED = [("DUPLICATE", 100), ("INVALID", 100), ("INVALID", 0), ("EXCEEDS", 100),
            ("REFUNDED", 1), ("REFUNDED", 0), ("REFUNDED", 999_999)]


def source_dir(engine):
    checkout = Path(__file__).resolve().parents[2] / "contracts" / "refunds"
    installed = Path(sysconfig.get_path("data")) / "share/verified-application-harness/refunds"
    return (checkout if checkout.is_dir() else installed) / engine


def _oracle(call):
    def execute(batch):
        if not 1 <= len(batch) <= 1000:
            raise ValueError("expected 1–1000 refund steps per batch")
        for r, a, seen in batch:
            if (type(r) is not int or type(a) is not int or type(seen) is not bool
                    or not 0 <= r <= 1_000_000 or abs(a) > 1_000_000):
                raise ValueError("invalid refund step or amount outside the enrolled range")
        results = []
        for pos in range(0, len(batch), 128):
            chunk = batch[pos:pos + 128]
            rows = call(chunk)
            if len(rows) != len(chunk):
                raise ValueError("incomplete refund observations")
            for status, balance in rows:
                if status not in STATUSES or type(balance) is not int or not 0 <= balance <= 1_000_000:
                    raise ValueError("invalid refund observation")
                results.append((status, balance))
        return results
    return execute


def _controls(report, files, filename, correct, broken, refactor, check):
    """Mutate only the model. The laws, proof scripts and bridge stay fixed for all runs."""
    model = files[filename]
    if model.count(correct) != 1 or len({model, model.replace(correct, broken), refactor}) != 3:
        raise ValueError("expected one reviewed refund transition")
    variants = {"valid": model, "negative": model.replace(correct, broken), "restored": model,
                "refactor": refactor}
    for name, text in variants.items():
        start = perf_counter()
        digest = dafny._sha(text.encode())
        status = check(name, text)
        report["checks"][name] = {"status": status, "seconds": round(perf_counter() - start, 6),
                                  "model_sha256": digest}
        if status != ("REJECTED" if name == "negative" else "PASS"):
            raise ValueError(f"refund {name} proof check failed")


def _bend(files, work, tools, report):
    bend, kernel, node = (tools[key].resolve() for key in REQUIRED["bend"])
    env = {"PATH": os.defpath, "TMPDIR": str(work), "BENDTT": str(kernel), "BEND_NO_TELEMETRY": "1"}
    if sha256(node) != NODE_PIN:
        raise ValueError("unrecognized Node runtime")
    identity = {}
    inspect_tools(identity, bend, kernel, node, work, env)
    report["versions"] = {"bend": identity["bend_version"]["stdout"].strip(),
                          "node": identity["node_version"]["stdout"].strip()}
    report["tools"] = {k: v for k, v in identity.items() if k.endswith("_sha256")}

    def check(name, model):
        directory = work / name
        directory.mkdir()
        for filename, text in {**files, "model.bend": model}.items():
            (directory / filename).write_text(text)
        call = capture(bend, ["PROOF.bend", "--verdict"], directory, env)
        if call["exit"] == 0 and call["stdout"] == "ALL PROOFS CHECK\n" and not call["stderr"]:
            return "PASS"
        lines = (call["stdout"] + call["stderr"]).splitlines()
        if (call["exit"] == 1 and "SOME PROOFS FAIL" in lines
                and [line for line in lines if line.startswith("Location:")] == ["Location: Laws.duplicate"]
                and "- expected : Refund.Invalid{r}" in lines and "- observed : Refund.Duplicate{r}" in lines):
            return "REJECTED"
        return "ERROR"

    decl = "def step(+left: U32, +amount: U32, seen: Bool) -> Decision:"
    refactor = files["model.bend"].replace(decl, decl.replace("step(", "apply_refund("))
    refactor += f"\n{decl}\n  apply_refund(left, amount, seen)\n"
    _controls(report, files, "model.bend", "Duplicate{left}", "Invalid{left}", refactor, check)
    directory = work / "restored"
    start = perf_counter()
    success(capture(bend, ["model.bend", "-o", "model.mjs"], directory, env))
    report["build_seconds"] = round(perf_counter() - start, 6)
    digest = sha256(directory / "model.mjs")
    report["runtime_sha256"] = {"model.mjs": digest}

    def call(batch):
        if (sha256(directory / "model.mjs") != digest
                or sha256(directory / "bridge.mjs") != PINS["bend"]["bridge.mjs"]):
            raise ValueError("Bend refund executable changed after verification")
        output = capture(node, ["bridge.mjs", json.dumps(batch)], directory, env)
        success(output)
        return json.loads(output["stdout"])
    return call


def _text_rows(text):
    return [(status, int(balance)) for status, balance in (row.split() for row in text.splitlines())]


def _dafny_outcome(result):
    if result["timed_out"] or result["truncated"]:
        return "ERROR"
    text = result["output"]
    groups = re.findall(r"^Results for (\w+) \(correctness\)\n  Overall outcome: (\w+)$", text, re.MULTILINE)
    expected = dict.fromkeys(("DuplicateFirst", "RejectInvalid", "RejectExcess", "RefundExactly", "Main"), "Correct")
    if len(groups) != len(expected):
        return "ERROR"
    if (result["exit"] == 0 and dict(groups) == expected
            and "Dafny program verifier finished with 5 verified, 0 errors" in text.splitlines()):
        return "PASS"
    if (result["exit"] == 4 and dict(groups) == {**expected, "DuplicateFirst": "Errors"}
            and "Dafny program verifier finished with 4 verified, 1 error" in text.splitlines()
            and "this is the postcondition that could not be proved" in text
            and "ensures Step(r, a, true) == Duplicate(r)" in text):
        return "REJECTED"
    return "ERROR"


def _dafny(files, work, tools, report):
    # Retain tool identities without copying local filesystem paths into the report.
    identity = {"versions": {}, "tool_identities": {}}
    compiler, solver, python, env = _bundled_tools(work, tools, identity)
    report["versions"] = identity["versions"]
    report["tools"] = {k: v["sha256"] for k, v in identity["tool_identities"].items()}
    report["tools"]["distribution"] = identity["toolchain_package"]["sha256"]
    flags = ["--cores", "1", "--solver-path", solver, "--verification-time-limit", "10", "--log-format", "text"]

    def check(name, model):
        path = work / f"{name}.dfy"
        path.write_text("\n".join((model, files["Laws.dfy"], files["Driver.dfy"])))
        return _dafny_outcome(dafny._run([compiler, "verify", *flags, path.name], work, env))

    refactor = files["Model.dfy"].replace("function Step(", "function ApplyRefund(")
    refactor += "\nfunction Step(r: int, a: int, seen: bool): Decision { ApplyRefund(r, a, seen) }\n"
    _controls(report, files, "Model.dfy", "then Duplicate(r)", "then Invalid(r)", refactor, check)
    build = dafny._run([compiler, "build", "--target", "py", *flags, "restored.dfy"], work, env)
    if _dafny_outcome(build) != "PASS":
        raise ValueError("could not build the verified Dafny refund model")
    report["build_seconds"] = build["seconds"]
    program = work / "restored-py"
    hashes = dafny._artifact_hashes(program)
    report["runtime_sha256"] = hashes.copy()

    def call(batch):
        if dafny._artifact_hashes(program) != hashes:
            raise ValueError("Dafny refund executable changed after verification")
        tokens = [f"{int(seen)}{int(a < 0)}{r:07d}{abs(a):07d}" for r, a, seen in batch]
        run = dafny._run([python, "-I", "-B", program.name, *tokens], work, env)
        if run["exit"] or run["timed_out"] or run["truncated"]:
            raise ValueError("Dafny refund executable failed")
        return _text_rows(run["output"])
    return call


def _lean(files, work, tools, report):
    tool = tools["lean"].resolve()
    shared = tool.parents[1] / "lib/lean/libleanshared.dylib"
    if sha256(tool) != lean.BINARY_SHA or sha256(shared) != lean.SHARED_SHA:
        raise ValueError("unrecognized Lean kernel")
    version = lean._command(tool, work, ["--version"])
    if version["exit"] or version["stdout"].strip() != lean.VERSION:
        raise ValueError("unrecognized Lean version")
    report["versions"] = {"lean": lean.VERSION}
    report["tools"] = {"lean": lean.BINARY_SHA, "kernel": lean.SHARED_SHA}
    expected = [f"'Refund.{law}' does not depend on any axioms"
                for law in ("duplicate", "invalid", "exceeds", "refunded")]

    def check(name, model):
        directory = work / name
        directory.mkdir()
        for filename, text in {**files, "Model.lean": model}.items():
            if lean.FORBIDDEN.search(text):
                raise ValueError("unsupported Lean construct")
            (directory / filename).write_text(text)
        for module in ("Model", "Laws", "Audit"):
            flags = ["-DwarningAsError=true", "-o", module + ".olean", module + ".lean"]
            result = lean._command(tool, directory, ["--trust=0", *flags] if module == "Audit" else flags)
            if result["exit"]:
                text = result["stdout"] + result["stderr"]
                line = next(i for i, s in enumerate(files["Laws.lean"].splitlines(), 1)
                            if s.startswith("theorem duplicate "))
                locations = re.findall(r"^(\S+\.lean):(\d+):\d+: error:", text, re.MULTILINE)
                if (result["exit"] == 1 and module == "Laws" and set(locations) == {("Laws.lean", str(line))}
                        and "step r a true" in text and "(Status.duplicate, r)" in text):
                    return "REJECTED"
                return "ERROR"
            if result["stderr"] or (module == "Audit" and result["stdout"].splitlines() != expected):
                return "ERROR"
        return "PASS"

    refactor = files["Model.lean"].replace("then (.duplicate, r)", "then duplicateDecision r").replace(
        "def step ", "private def duplicateDecision (r : Int) : Status × Int := (.duplicate, r)\n\ndef step ")
    _controls(report, files, "Model.lean", "then (.duplicate, r)", "then (.invalid, r)", refactor, check)
    directory = work / "restored"
    build = lean._command(tool, directory, ["-DwarningAsError=true", "-o", "Bridge.olean", "Bridge.lean"])
    if build["exit"] or build["stderr"]:
        raise ValueError("Lean refund bridge failed to elaborate")
    report["build_seconds"] = build["seconds"]
    hashes = {f: sha256(directory / f) for f in ("Model.lean", "Model.olean", "Bridge.lean", "Bridge.olean")}
    report["runtime_sha256"] = hashes.copy()

    def call(batch):
        if any(sha256(directory / name) != digest for name, digest in hashes.items()):
            raise ValueError("Lean refund executable changed after verification")
        payload = "".join(f"{r} {a} {int(seen)}\n" for r, a, seen in batch)
        run = lean._command(tool, directory, ["-DwarningAsError=true", "--run", "Bridge.lean"], payload)
        if run["exit"] or run["stderr"]:
            raise ValueError("Lean refund executable failed")
        return _text_rows(run["stdout"])
    return call


def prepare(engine: str, work: Path, tools: dict[str, Path]):
    """Verify a pinned refund model and return its measured report and executable batch oracle."""
    if engine not in REQUIRED:
        raise ValueError("unknown formal refund engine")
    report = {"status": "ERROR", "method": METHODS[engine], "checks": {}, "build_seconds": None,
              "law_ids": ["REFUND-01", "REFUND-02", "REFUND-03", "REFUND-04"],
              "versions": {}, "source_hashes": {}, "scope": SCOPE[engine],
              "limitations": ["The caller supplies prior successful IDs, balances and order. "
                              "Proof excludes the bridge, host, application and concurrency."]}
    start = perf_counter()
    try:
        missing = [k for k in REQUIRED[engine] if not tools.get(k) or not tools[k].is_absolute()
                   or not tools[k].is_file()]
        if missing:
            report.update(status="UNAVAILABLE", error="Missing refund tools: " + ", ".join(missing))
            return report, None
        work = work.resolve()
        work.mkdir(parents=True, exist_ok=True)
        if any(work.iterdir()):
            raise ValueError("refund verifier requires an empty working directory")
        files = {}
        for name, wanted in PINS[engine].items():
            path = source_dir(engine) / name
            if path.is_symlink() or not path.is_file() or path.stat().st_size > 8192:
                raise ValueError(f"missing or unsupported refund source: {name}")
            raw = path.read_bytes()
            if dafny._sha(raw) != wanted:
                raise ValueError(f"refund source differs from the checked profile: {name}")
            report["source_hashes"][name] = wanted
            files[name] = raw.decode()
        prepare_tool = {"bend": _bend, "dafny": _dafny, "lean": _lean}[engine]
        execute = _oracle(prepare_tool(files, work, tools, report))
        if execute(PROBES) != EXPECTED:
            raise ValueError("compiled refund bridge disagrees with transition witnesses")
        report.update(status="VERIFIED", bridge_witnesses=len(PROBES))
        return report, execute
    except (OSError, ValueError, TypeError, KeyError, subprocess.SubprocessError) as error:
        report["error"] = str(error) if isinstance(error, ValueError) else "refund verification failed"
        return report, None
    finally:
        report["prepare_seconds"] = round(perf_counter() - start, 6)
