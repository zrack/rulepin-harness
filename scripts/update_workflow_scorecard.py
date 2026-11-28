"""Combine two recorded workflow experiments without rerunning or changing their evidence."""

import argparse
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import UUID


PROFILES = {
    "cancellation": {(None, "workflow-cancel-engine-comparison/1"),
                     ("cancellation", "workflow-cancel-engine-comparison/2")},
    "library-loan": {("library-loan", "library-loan-engine-comparison/2")},
}
ENGINES = ("bend", "dafny", "lean", "python")


def read_card(path, workflow):
    card = json.loads(path.read_bytes())
    if (not isinstance(card, dict) or ("workflow" in card and card["workflow"] is None)
            or (card.get("workflow"), card.get("profile")) not in PROFILES[workflow]):
        raise ValueError(f"{path}: expected a {workflow} scorecard with its matching profile")
    if (card.get("format") not in ("vah.scorecard/1", "vah.scorecard/2")
            or not re.fullmatch(r"[a-f0-9]{64}", str(card.get("scenario_sha256", "")))
            or str(UUID(str(card.get("run_id", "")))) != card["run_id"]):
        raise ValueError(f"{path}: missing or invalid scorecard identity")
    scenarios = card.get("scenarios")
    if not isinstance(scenarios, dict) or not all(
        type(scenarios.get(key)) is int and scenarios[key] >= 0 for key in ("golden", "generated", "unique_inputs")
    ):
        raise ValueError(f"{path}: missing or invalid scenario counts")
    engines = card.get("engines")
    if (not isinstance(engines, dict) or set(engines) - set(ENGINES)
            or any(not isinstance(row, dict) or row.get("engine") != name for name, row in engines.items())
            or any(type(card.get(key)) is not bool for key in ("expanded_acceptance", "selected_passed"))):
        raise ValueError(f"{path}: missing or invalid recorded engine results")
    return card


def accepted(card):
    return (card["expanded_acceptance"] and card["selected_passed"]
            and set(ENGINES) == card["engines"].keys()
            and all(row.get("passed") is True for row in card["engines"].values()))


def cell(value):
    return "—" if value is None else str(value).replace("|", "\\|").replace("\n", " ")


def seconds(value):
    return "—" if value is None else f"{value:.3f}"


def render(result):
    cards = result["workflows"]
    lines = ["# Verification across two workflows", "",
             "**Both recorded experiments passed.**" if result["both_workflows_accepted"]
             else "**Cross-workflow acceptance is incomplete.**", ""]
    for workflow, card in cards.items():
        scenarios = card["scenarios"]
        name = "Workflow cancellation" if workflow == "cancellation" else "Library circulation"
        state = "passed" if accepted(card) else "incomplete"
        lines.extend([f"- **{name}** ({state}). Run `{card['run_id']}` used {scenarios['golden']} golden "
                      f"and {scenarios['generated']} generated cases, with {scenarios['unique_inputs']} distinct "
                      f"initial-state/operation sequences. [Workflow scorecard]({workflow}/scorecard.md)",
                      f"  Scenario SHA-256 `{card['scenario_sha256']}`."])
    lines += ["", "Cancellation repeats a single operation. Library circulation exercises ordered reserve, checkout "
              "and return operations and records the state after each step."]
    loan = cards["library-loan"]["scenarios"]
    if "mixed_operation_cases" in loan:
        lines.append(f"The library run recorded {loan['mixed_operation_cases']} mixed-operation cases.")
    if isinstance(loan.get("adjacent_operation_pairs"), list):
        lines.append(f"It observed {len(loan['adjacent_operation_pairs'])} distinct adjacent operation pairs.")
    lines += ["", "| Workflow | Engine | Experiment | Model proof | Broken rule | Oracle agreement | "
              "Correct target (mismatches) | Mutants caught / tried | Replays reproduced / tried |",
              "| --- | --- | --- | --- | --- | ---: | --- | ---: | ---: |"]
    timings, issues, costs = [], [], []
    for workflow, card in cards.items():
        count = card["scenarios"]["golden"] + card["scenarios"]["generated"]
        for engine in ENGINES:
            row = card["engines"].get(engine)
            if row is None:
                lines.append(f"| {workflow} | {engine} | Unrecorded | — | — | — | — | — | — |")
                continue
            checks, targets, replays = row.get("checks", {}), row.get("target", {}), row.get("replays", {})
            correct = targets.get("correct", {})
            mutants = [trial for name, trial in targets.items() if name != "correct"]
            caught = sum(trial.get("conformance") == "FAIL" and trial.get("integration") == "COMPLETE"
                         for trial in mutants)
            reproduced = sum(trial.get("reproduced") is True for trial in replays.values())
            agreement = f"{row['total_agreement']}/{count}" if row.get("total_agreement") is not None else "—"
            correct_result = f"{correct.get('conformance', '—')} ({cell(correct.get('mismatched_cases'))})" if correct else "—"
            status = "Passed" if row.get("passed") is True else "Incomplete"
            values = (workflow, engine, status, row.get("proof"), checks.get("negative", {}).get("status"),
                      agreement, correct_result, f"{caught}/{len(mutants)}" if mutants else None,
                      f"{reproduced}/{len(replays)}" if replays else None)
            lines.append("| " + " | ".join(map(cell, values)) + " |")
            times = (checks.get("valid", {}).get("seconds"), row.get("build_seconds"), row.get("oracle_seconds"))
            timings.append(f"| {workflow} | {engine} | " + " | ".join(map(seconds, times)) + " |")
            if row.get("error"):
                issues.append(f"- {workflow} / {engine}: {cell(row['error'])}")
            if row.get("effort", {}).get("cost") is not None:
                costs.append(f"{workflow} / {engine}: {cell(row['effort']['cost'])}")
    lines += ["", "## Measured wall time", "",
              "| Workflow | Engine | Valid proof (s) | Executable build (s) | Oracle batch (s) |",
              "| --- | --- | ---: | ---: | ---: |", *timings, "",
              "Build timings can include proof rechecks. Oracle timings cover the recorded batch and exclude "
              "the target HTTP calls. Each workflow has its own cases and batch size.", "",
              "Recorded costs: " + ", ".join(costs) + "." if costs else "Neither workflow recorded monetary cost.", "",
              "The proofs concern the named models. Target conformance and replay cover the synthetic cases executed. "
              "These two domains do not establish an engine ranking."]
    if issues:
        lines += ["", "## Recorded issues", "", *issues]
    return "\n".join(lines) + "\n"


def write_atomic(path, contents):
    with NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as file:
        file.write(contents)
    Path(file.name).replace(path)


def generate(cancellation, library, output):
    inputs = (cancellation.resolve(), library.resolve())
    destinations = (output / "scorecard.json", output / "scorecard.md")
    if any(path.resolve() in inputs for path in destinations):
        raise ValueError("output directory would overwrite an input scorecard")
    cards = {name: read_card(path, name) for name, path in zip(PROFILES, inputs, strict=True)}
    if cards["cancellation"]["run_id"] == cards["library-loan"]["run_id"]:
        raise ValueError("expected distinct workflow run IDs")
    result = {"format": "vah.cross-workflow-scorecard/1",
              "both_workflows_accepted": all(accepted(card) for card in cards.values()), "workflows": cards}
    markdown = render(result)
    machine = json.dumps(result, indent=2, allow_nan=False, ensure_ascii=False) + "\n"
    output.mkdir(parents=True, exist_ok=True)
    for path, content in zip(destinations, (machine, markdown), strict=True):
        write_atomic(path, content)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cancellation_json", type=Path)
    parser.add_argument("library_json", type=Path)
    parser.add_argument("--output-dir", required=True, type=Path)
    args = parser.parse_args()
    try:
        generate(args.cancellation_json, args.library_json, args.output_dir)
    except (OSError, ValueError, TypeError, KeyError) as exc:
        parser.exit(2, f"scorecard: {exc}\n")


if __name__ == "__main__":
    main()
