"""Replay the first 0.2.0 candidate without loosening identity checks."""

import hashlib
import json
from importlib.metadata import version

import pytest

from vah import matrix, runner, workflow_matrix
from vah.contracts import load_contract
from vah.evidence import EvidenceError

# Capture the historical values independently of the reader under test.
WRITERS = {
    "runner.py": "e38e5ce18365570176cf3517bdbc561deca0191272e61416f7009f8b362c7a91",
    "matrix.py": "93661f80489d1ec462308928e2b4dcb5226a3cb5e2cd5e1bc2ad5121501dc622",
    "workflow_matrix.py": "86fcb81adc18649e23346d20ff77197393f3b3b061af85a3bde1e7f4c66ddd38",
    "matrix_store.py": "656861bfc04062817b11254ed1d78abf443ce7466831e4bb30c1b3749e8ef9d3",
}


def write_fixture(folder, name, value):
    # Recompute the outer checksum so rejection has to come from the inner checks.
    data = json.dumps(value).encode()
    (folder / name).write_bytes(data)
    path = folder / "manifest.json"
    manifest = json.loads(path.read_bytes())
    manifest["artifacts"][name] = hashlib.sha256(data).hexdigest()
    path.write_text(json.dumps(manifest))


def test_candidate_run_requires_the_exact_writer_and_rule(tmp_path):
    contract = load_contract()
    record, path = runner.execute(contract, "M2", tmp_path)
    current = record["identity"]
    candidate = dict(current, harness_version="0.2.0rc1", runner_sha256=WRITERS["runner.py"])

    def replay(identity):
        write_fixture(path.parent, "run.json", dict(record, identity=identity))
        return runner.replay(contract, tmp_path, record["run_id"], "cancel-completed")[0]

    result = replay(candidate)
    assert result["exit_code"] == 1 and result["conformance"] == "FAIL"
    assert result["identity"]["harness_version"] == version("verified-application-harness")
    assert json.loads(path.read_bytes())["identity"] == candidate
    for field, value in (("runner_sha256", current["runner_sha256"]), ("harness_version", "0.2.0rc2"),
                         ("contract_sha256", "0" * 64), ("target_sha256", "0" * 64),
                         ("oracle_sha256", "0" * 64)):
        with pytest.raises(EvidenceError, match="identity"):
            replay({**candidate, field: value})


@pytest.mark.parametrize("workflow", ["cancellation", "library-loan", "archived"])
def test_candidate_profile_and_trial_must_match(tmp_path, workflow):
    if workflow == "archived":
        _, folder = matrix.run_matrix(tmp_path, {}, ("python",), 1)
    else:
        _, folder = workflow_matrix.run_matrix(tmp_path, {}, ("python",), 1, workflow=workflow)
    loan = workflow == "library-loan"
    case = "checkout-then-reserve" if loan else "cancel-completed"

    def replay():
        return workflow_matrix.replay_matrix(tmp_path, folder.name, "python", "M2", case, {})

    profile = json.loads((folder / "profile.json").read_bytes())
    for name in profile["implementation"].keys() & WRITERS.keys():
        profile["implementation"][name] = WRITERS[name]
    write_fixture(folder, "profile.json", profile)
    with pytest.raises(ValueError, match="identity"):
        replay()  # Candidate profile with a final-release trial.

    name = "python/M2.json"
    trial = json.loads((folder / name).read_bytes())
    identity = trial["identity"]
    identity.update(harness_version="0.2.0rc1", runner_sha256=WRITERS["runner.py"])
    if loan:
        identity["runner_sha256"] = identity["components"]["workflow_matrix.py"] = WRITERS["workflow_matrix.py"]
    write_fixture(folder, name, trial)
    assert replay()["reproduced"]

    for changes in ({"harness_version": "0.2.0rc2"}, {"target_sha256": "0" * 64},
                    {"oracle": dict(identity["oracle"], versions={"python": "different"})}):
        write_fixture(folder, name, dict(trial, identity={**identity, **changes}))
        with pytest.raises(ValueError, match="identity"):
            replay()
    write_fixture(folder, name, trial)
    profile["implementation"]["matrix.py"] = "0" * 64
    write_fixture(folder, "profile.json", profile)
    with pytest.raises(ValueError, match="identity"):
        replay()
