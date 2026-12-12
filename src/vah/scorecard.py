"""Render the measured engine comparison from the persisted matrix result."""


def number(value):
    return "—" if value is None else f"{value:.3f}"


def notes(value):
    return " ".join(map(str, value)) if isinstance(value, list) else str(value or "")


def render(card):
    s = card["scenarios"]
    rows = list(card["engines"].values())
    total = s["golden"] + s["generated"]
    workflow = card.get("workflow", "cancellation")
    label = {"cancellation": "Workflow cancellation", "library-loan": "Library circulation"}[workflow]
    lines = [
        f"# {label} verification engine comparison", "",
        f"Run `{card['run_id']}` started {card['started_at']}. "
        f"The frozen suite contains {s['golden']} golden and {s['generated']} generated cases, "
        f"with {s['unique_inputs']} distinct initial-state/ordered-operation pairs. "
        f"Hypothesis {s['version']} used seed {s['seed']}.", "",
        f"**Expanded experiment acceptance:** {'passed' if card['expanded_acceptance'] else 'incomplete'}. "
        "Each available engine exercises a fresh loopback fixture per target variant. "
        "Proof results describe the model. Target results describe these recorded cases.", "",
        "| Engine | Formal result | Broken rule | Restored | Refactor | Golden cases | All oracle cases | Normal target | Mutants caught | Mutant replays |",
        "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        def status(name):
            return row.get("checks", {}).get(name, {}).get("status", "—")
        targets = row.get("target", {})
        detected = sum(targets.get(v, {}).get("conformance") == "FAIL" for v in ("M1", "M2", "M3"))
        reproduced = sum(v["reproduced"] for v in row.get("replays", {}).values())
        available = "total_agreement" in row
        result = targets.get("correct", {}).get("conformance", "—")
        if result in ("PASS", "FAIL"):
            result += f" ({targets['correct']['mismatched_cases']} mismatches)"
        lines.append(f"| {row['engine']} | {row['proof']} | {status('negative')} | {status('restored')} | "
                     f"{status('refactor')} | {str(row['golden_agreement']) + '/' + str(s['golden']) if available else '—'} | "
                     f"{str(row['total_agreement']) + '/' + str(total) if available else '—'} | {result} | "
                     f"{str(detected) + '/3' if targets else '—'} | {str(reproduced) + '/3' if targets else '—'} |")
    failures = [(row["engine"], row["target"]["correct"]["first_failure"]) for row in rows
                if row.get("target", {}).get("correct", {}).get("first_failure")]
    if failures:
        lines += ["", "## Unexpected target failures", "",
                  "The normal target (`correct`) broke the rule. The mutant replay count covers only the "
                  "deliberately broken controls. Each example below shows the first difference in the shortest "
                  "failing case saved for that engine.", ""]
        for engine, failure in failures:
            laws = ", ".join(failure["law_ids"]) or "model mismatch"
            lines += [f"- **{engine}** · `{failure['case']}`, step {failure['step']} · {laws}. "
                      f"Expected `{failure['expected']}`, observed `{failure['actual']}`. "
                      f"[Full trial]({engine}/correct.json)", "",
                      f"  `vah matrix-replay --run {card['run_id']} --engine {engine} "
                      f"--variant correct --case {failure['case']}`", ""]
        lines += ["Reuse the original `--runs-dir` and `--tools` options if supplied."]
    lines += ["", "## Time and effort", "",
              "Seconds are wall time on this host. Proof is the valid-model check. Build is the adapter’s "
              "oracle preparation stage. Oracle time covers the complete frozen input batch, excluding HTTP "
              "and replay. Engines can include different work in their build phase, including rechecking proofs.", "",
              "| Engine | Valid proof (s) | Negative check (s) | Refactor recheck (s) | Build (s) | Oracle batch (s) | Recorded authoring window (s) | Attempts | Refactor attempts |",
              "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |"]
    for row in rows:
        checks = row.get("checks", {})
        effort = row.get("effort", {})
        vals = [checks.get(n, {}).get("seconds") for n in ("valid", "negative", "refactor")]
        vals += [row.get("build_seconds"), row.get("oracle_seconds"), effort.get("elapsed_seconds")]
        lines.append("| " + " | ".join([row["engine"], *map(number, vals),
            str(effort.get("attempts") if effort.get("attempts") is not None else "—"),
            str(effort.get("refactor_attempts") if effort.get("refactor_attempts") is not None else "—")]) + " |")
    lines += ["", "## Integration and limits", ""]
    for row in rows:
        effort = row.get("effort", {})
        lines += [f"### {row['engine']}", "", row.get("method", row["proof"]) + ". "
                  + ", ".join(f"{k} = {v}" for k, v in row.get("versions", {}).items()) + ".", "",
                  notes(row.get("integration_notes")), "", notes(row.get("assumptions")), "",
                  notes(row.get("limitations")), ""]
        if effort:
            lines.extend([notes(effort.get("notes")), "",
                          f"Human interventions observed: {effort.get('human_interventions') if effort.get('human_interventions') is not None else 'unmeasured'}. "
                          f"Cost: {effort.get('cost') if effort.get('cost') is not None else 'unmeasured'}.", ""])
        if row.get("error"):
            lines.extend([f"Recorded issue: {row['error']}", ""])
    lines += ["This experiment covers one finite behavioral contract on one host. A proof for "
              "this model and one timed integration do not establish a universal engine ranking. "
              "The JSON scorecard retains per-variant counts and the check timings.", ""]
    return "\n".join(lines)
