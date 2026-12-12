"""First-time use from outside the checkout, including an independent rule review."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sysconfig

import pytest

from vah import enroll, external, refunds
from vah.redaction import evidence_policy


@pytest.fixture
def app(tmp_path):
    project = tmp_path / "new project" / "rulepin.json"
    registry = tmp_path / "reviewer" / "registry.json"
    enroll.initialize(project.parent, "refunds")
    script = project.with_name("app.py")
    enroll.register(project, registry, script)
    return project, registry, script


def test_separate_target_and_expected_answer_reviews(app, tmp_path):
    project, registry, script = app
    original = registry.read_bytes()
    original_pack = project.read_bytes()
    script.write_text(script.read_text().replace("elif cents > remaining:", "elif cents > paid:"))
    project.write_bytes(original_pack + b" ")
    for flags in ({}, {"replace": True}, {"approve_rule": True}):
        with pytest.raises(ValueError):
            enroll.register(project, registry, script, **flags)
        assert registry.read_bytes() == original
    project.write_bytes(original_pack)
    enroll.register(project, registry, script, replace=True)
    project.write_bytes(original_pack + b" ")
    with pytest.raises(ValueError, match="rule"):
        enroll.register(project, registry, script, replace=True)
    enroll.register(project, registry, script, approve_rule=True)
    assert external.inspect_project(project, registry)["rule"] == "refunds"
    other = tmp_path / "second"
    enroll.initialize(other, "reservations")
    enroll.register(other / "rulepin.json", registry, other / "app.py")
    assert set(external.load_registry(registry)["adapters"]) == {"refunds", "reservations"}
    with pytest.raises(ValueError, match="empty"):
        enroll.initialize(other, "refunds")
    assert registry.stat().st_mode & 0o077 == 0


def test_reject_registry_inside_candidate_and_symlink(app):
    project, registry, script = app
    (project.parent / ".git").mkdir()
    with pytest.raises(ValueError, match="outside"):
        enroll.register(project, project.parent / "registry.json", script)
    link = project.with_name("link.py")
    link.symlink_to(script)
    with pytest.raises(ValueError, match="ordinary"):
        enroll.register(project, registry, link, replace=True)


def test_summary_keeps_no_identity_even_under_ambient_redaction(app, tmp_path):
    project, registry, _ = app
    with evidence_policy("state"):
        report, path = external.verify(project, registry, tmp_path / "runs")
        assert json.loads(path.read_bytes()) == report
        assert "refunds" not in path.read_text() and report["redaction"]["replayable"] is False


def test_installed_starter_workflow_and_exact_command(tmp_path):
    binary = Path(sysconfig.get_path("scripts")) / "rulepin"
    env = {**os.environ, "HOME": str(tmp_path), "PATH": str(binary.parent) + os.pathsep + os.defpath}
    env.pop("PYTHONPATH", None)
    directory = tmp_path / "reservations project"

    def call(*args, code=0, cwd=directory):
        result = subprocess.run([binary, *args], cwd=cwd, env=env, text=True, capture_output=True, timeout=30)
        assert result.returncode == code, (result.stdout, result.stderr)
        assert "Traceback" not in result.stderr
        return result.stdout + result.stderr

    instructions = call("init", directory, "--example", "reservations", cwd=tmp_path)
    assert "~/.config/rulepin/registry.json" in instructions and "--registry PATH" in instructions
    call("verify", code=2)
    call("register", "app.py")
    assert str(directory) in call("doctor", "--project", "rulepin.json")
    assert "5/5 cases" in call("verify")
    script = directory / "app.py"
    healthy = script.read_bytes()
    script.write_text(script.read_text().replace("elif owner != user:", "elif owner is None:"))
    call("verify", code=2)
    call("register", "app.py", "--replace")
    output = call("verify", "--runs-dir", "my runs", code=1)
    assert "wrong-owner" in output
    assert 'at "/steps/1/seats/A" · expected "Ana", observed null' in output
    assert "5/5 cases completed" in output
    command = next(line for line in output.splitlines() if line.startswith("rulepin replay "))
    args = shlex.split(command)[1:]
    assert "reproduced" in call(*args, code=1)
    summary = call("verify", "--redact", code=1)
    assert all(word not in summary for word in ("wrong-owner", "Ana", "seats", "observed"))
    script.write_bytes(healthy)
    call("register", "app.py", "--replace")
    assert "identity" in call(*args, code=2)
    assert "0 mismatched" in call("verify")
    link = directory / "loop"
    link.symlink_to(link)
    call("doctor", "--project", link, code=2)


def test_refund_comparison_keeps_an_independent_verdict(app, tmp_path):
    project, registry, script = app
    dest = tmp_path / "runs"
    card, output = refunds.compare(project, registry, dest, ("python",), {})
    assert output.is_file() and card["cases"] == 11 and card["steps"] == 25
    assert card["exit_code"] == 0 and card["engines"]["python"]["proof"] == "NOT_CONFIGURED"
    script.write_text(script.read_text().replace("elif cents > remaining:", "elif cents > paid:"))
    enroll.register(project, registry, script, replace=True)
    failed, _ = refunds.compare(project, registry, dest, ("python",), {})
    assert failed["exit_code"] == 1 and "over-refund" in failed["engines"]["python"]["failed"]
    replay, _ = external.replay(project, registry, dest, failed["application_run"], "over-refund")
    assert replay["exit_code"] == 1 and replay["reproduced"]
    missing, _ = refunds.compare(project, registry, dest, ("python", "lean"), {})
    assert missing["exit_code"] == 2 and missing["engines"]["lean"]["target"] == "NOT_RUN"
    pack = json.loads(project.read_bytes())
    pack["cases"][0]["expected"]["steps"][0]["remaining"] += 1
    project.write_text(json.dumps(pack))
    enroll.register(project, registry, script, approve_rule=True)
    conflict, _ = refunds.compare(project, registry, dest, ("python",), {})
    assert conflict["exit_code"] == 2 and conflict["engines"]["python"]["examples"] == "FAIL"
    pack["cases"][0]["input"]["paid"] = True
    with pytest.raises(ValueError):
        refunds._validate(pack["cases"])

def test_preview_escapes_control_codes_and_handles_missing_fields():
    from vah.external_cli import _preview
    assert _preview({"a/b~": ["\x1b"]}, "/a~1b~0/0") == '"\\u001b"'
    assert _preview({"items": []}, "/items/0") == "<missing>"
    assert _preview({}, "/missing") == "<missing>"
    assert len(_preview("x" * 200, "")) == 100
