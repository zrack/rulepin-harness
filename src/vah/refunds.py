"""Compare one observed external refund run with independent decision models."""

from pathlib import Path
import subprocess
import tempfile
from time import perf_counter

from . import external
from .engine_registry import ENGINES, REQUIRED_CHECKS
from .matrix_store import MatrixStore, file_digest
from .redaction import protects_state

STATUSES = {"REFUNDED", "DUPLICATE", "EXCEEDS", "INVALID"}
LIMIT = 1_000_000


def _python(batch):
    def decide(remaining, cents, seen):
        if seen:
            return "DUPLICATE", remaining
        if cents < 1:
            return "INVALID", remaining
        if remaining - cents < 0:
            return "EXCEEDS", remaining
        return "REFUNDED", remaining - cents
    return [decide(*step) for step in batch]


def _validate(cases):
    total = 0
    for case in cases:
        data, expected = case["input"], case["expected"]
        if (set(data) != {"paid", "requests"} or type(data["paid"]) is not int
                or not 0 <= data["paid"] <= LIMIT or not isinstance(data["requests"], list)
                or not data["requests"] or set(expected) != {"steps"} or not isinstance(expected["steps"], list)
                or len(expected["steps"]) != len(data["requests"])):
            raise ValueError("expected paid cents, requests and one reviewed step per request")
        total += len(data["requests"])
        for req, step in zip(data["requests"], expected["steps"], strict=True):
            if (not isinstance(req, dict) or set(req) != {"id", "cents"} or type(req["id"]) is not int
                    or req["id"] <= 0 or type(req["cents"]) is not int or abs(req["cents"]) > LIMIT
                    or not isinstance(step, dict) or set(step) != {"status", "remaining"}
                    or not isinstance(step["status"], str) or step["status"] not in STATUSES
                    or type(step["remaining"]) is not int or not 0 <= step["remaining"] <= LIMIT):
                raise ValueError("invalid refund request or expected step. Use integer cents and positive request IDs.")
    if total > 1000:
        raise ValueError("compare at most 1000 refund steps")


def _predict(cases, oracle):
    """Each engine advances its own ledger. Batch independent cases at the same depth."""
    states = [[case["input"]["paid"], set()] for case in cases]
    predicted = [{"steps": []} for case in cases]
    sequences = [case["input"]["requests"] for case in cases]
    for index in range(max(map(len, sequences))):
        active = [(i, requests[index]) for i, requests in enumerate(sequences) if index < len(requests)]
        batch = [(states[i][0], req["cents"], req["id"] in states[i][1]) for i, req in active]
        for (i, req), (status, remaining) in zip(active, oracle(batch), strict=True):
            if type(remaining) is not int or not 0 <= remaining <= LIMIT or status not in STATUSES:
                raise ValueError("invalid model observation")
            states[i][0] = remaining
            if status == "REFUNDED":
                states[i][1].add(req["id"])
            predicted[i]["steps"].append({"status": status, "remaining": remaining})
    return predicted


def _lane(engine, work, tools, cases, store):
    start = perf_counter()
    row = {"proof": "ERROR", "examples": "NOT_RUN", "target": "NOT_RUN"}
    try:
        if engine == "python":
            proof, oracle = {"status": "NOT_CONFIGURED", "method": "Python executable reference"}, _python
        else:
            from .refund_engines import prepare
            proof, oracle = prepare(engine, work, tools)
        row["proof"] = proof["status"]
        store.write(f"{engine}/proof.json", proof)
        if engine != "python" and (proof["status"] != "VERIFIED" or oracle is None or any(
                proof.get("checks", {}).get(k, {}).get("status") != status for k, status in REQUIRED_CHECKS.items())):
            row["error"] = "Required tool, proof or negative control unavailable. Check the tool profile."
            return row
        predicted = _predict(cases, oracle)
        store.write(f"{engine}/predictions.json", {"outputs": predicted})
        row["examples"] = "PASS" if all(
            predicted[i] == case["expected"] for i, case in enumerate(cases)) else "FAIL"
        if row["examples"] == "PASS":
            failed = [case["id"] for case, reference in zip(cases, predicted, strict=True)
                      if external._difference(reference, case["actual"]) is not None]
            row.update(target="FAIL" if failed else "PASS", failed=failed)
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError):
        row["error"] = "Engine execution incomplete. Inspect the proof record and check the tool profile."
    finally:
        row["seconds"] = round(perf_counter() - start, 4)
    return row


def _render(card):
    lines = ["# Refund comparison", "",
             f"All selected references used the same {card['cases']} cases and {card['steps']} ordered requests. "
             f"The application ran once per case. [Application evidence](../{card['application_run']}/run.json).",
             "", "| Reference | Model proof | Reviewed answers | Application | Seconds |",
             "| --- | --- | --- | --- | ---: |"]
    for name, row in card["engines"].items():
        lines.append(f"| {name} | {row['proof']} | {row['examples']} | {row['target']} | {row['seconds']:.4f} |")
    lines += ["", "Times include reference preparation and evaluation. Application time is shared. "
              "The models check one refund decision. Python tracks successful request IDs and orders the calls. "
              "Neither the application code nor concurrent execution is proved.", ""]
    for name, row in card["engines"].items():
        if row.get("failed"):
            lines.append(f"- {name} disagreed on " + ", ".join(f"`{x}`" for x in row["failed"]))
        elif row.get("error"):
            lines.append(f"- {name} · {row['error']}")
        elif row["examples"] == "FAIL":
            lines.append(f"- {name} disagreed with the reviewed answers. Resolve the model difference first.")
    return "\n".join(lines) + "\n"


def compare(project, registry, runs_dir, engines, tools):
    if protects_state():
        raise ValueError("use verify --redact for summary-only evidence")
    if not engines or len(set(engines)) != len(engines) or not set(engines) <= set(ENGINES):
        raise ValueError("select distinct registered references")
    pack, source, identity = external._resolve(project, registry)
    if pack["rule"] != "refunds":
        raise ValueError("compare-refunds requires the refunds rule")
    _validate(pack["cases"])
    start = perf_counter()
    report, path = external._execute(pack["cases"], source, identity, runs_dir)
    store = MatrixStore(runs_dir)
    card = {"format": "rulepin.refunds/1", "run_id": store.run_id, "application_run": report["run_id"],
            "application_sha256": file_digest(path.read_bytes()), "application_seconds": round(perf_counter() - start, 4),
            "identity": identity, "comparator_sha256": file_digest(Path(__file__).read_bytes()),
            "cases": len(report["cases"]), "steps": sum(len(c["input"]["requests"]) for c in report["cases"])}
    with tempfile.TemporaryDirectory(prefix="rulepin-refunds-") as tmp:
        rows = {name: _lane(name, Path(tmp) / name, tools, report["cases"], store) for name in engines}
    card["engines"] = rows
    incomplete = any(row["target"] == "NOT_RUN" for row in rows.values())
    card["exit_code"] = 2 if incomplete else report["exit_code"]
    store.write("scorecard.json", card)
    store.write("scorecard.md", _render(card))
    store.finish()
    return card, store.folder / "scorecard.md"
