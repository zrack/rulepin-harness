"""Keep outcome summaries when the enrolled state field is sensitive."""

from contextlib import contextmanager
from contextvars import ContextVar


_redact_state = ContextVar("redact_state", default=False)
SUMMARY_POLICY = {"fields": ["state"], "replayable": False}


@contextmanager
def evidence_policy(redact_field):
    token = _redact_state.set(redact_field == "state")
    try:
        yield
    finally:
        _redact_state.reset(token)


def protects_state():
    return _redact_state.get()


def run_summary(report):
    summary = {key: report[key] for key in (
        "format", "run_id", "started_at", "finished_at", "identity", "proof",
        "conformance", "integration", "counts", "exit_code",
    )}
    summary["replay_of"] = report["replay_of"]
    if summary["replay_of"] is not None:
        summary["replay_of"] = {"run_id": summary["replay_of"]["run_id"]}
    summary["redaction"] = SUMMARY_POLICY
    return summary


def matrix_summary(card):
    summary = {key: card[key] for key in (
        "format", "workflow", "run_id", "started_at", "finished_at", "profile",
        "selected_passed",
    )}
    summary["expanded_acceptance"] = False
    summary["scenarios"] = {key: card["scenarios"][key] for key in ("golden", "generated", "unique_inputs")}
    summary["engines"] = {}
    for engine, row in card["engines"].items():
        retained = {key: row[key] for key in (
            "proof", "integration", "passed", "build_seconds", "oracle_seconds", "golden_agreement",
            "total_agreement", "observations",
        ) if key in row}
        retained["checks"] = row.get("checks", {})
        retained["target"] = {
            variant: {key: trial[key] for key in ("conformance", "integration", "completed",
                                                  "mismatched_cases", "target_seconds")}
            for variant, trial in row["target"].items()
        }
        retained["replays"] = {variant: {"reproduced": replay["reproduced"]}
                               for variant, replay in row["replays"].items()}
        summary["engines"][engine] = retained
    summary["redaction"] = SUMMARY_POLICY
    return summary
