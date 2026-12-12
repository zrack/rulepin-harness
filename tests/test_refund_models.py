"""Qualify model controls and real executable bridges against independent witnesses."""

import hashlib
from pathlib import Path
import sys

import pytest

from vah import refund_engines as models
from vah.engine_registry import REQUIRED_CHECKS


@pytest.mark.parametrize("engine", ["bend", "dafny", "lean"])
def test_sources_and_unavailable_engine(engine, tmp_path):
    source = models.source_dir(engine)
    for name, expected in models.PINS[engine].items():
        assert hashlib.sha256((source / name).read_bytes()).hexdigest() == expected
    report, oracle = models.prepare(engine, tmp_path, {})
    assert report["status"] == "UNAVAILABLE" and oracle is None
    assert not report["checks"]


@pytest.mark.parametrize("engine", ["bend", "dafny", "lean"])
def test_unreviewed_refund_sources_never_run(monkeypatch, tmp_path, engine):
    folder = tmp_path / "sources"
    folder.mkdir()
    for name in models.PINS[engine]:
        (folder / name).write_text("edited")
    monkeypatch.setattr(models, "source_dir", lambda _: folder)
    report, oracle = models.prepare(engine, tmp_path / "work",
                                    {name: Path(sys.executable) for name in models.REQUIRED[engine]})
    assert report["status"] == "ERROR" and oracle is None
    assert "refund source differs" in report["error"]


@pytest.mark.parametrize("row", [(False, 1, True), (12, 1.0, True), (1, 1, 1), (-1, 1, False),
                                 (0, 1_000_001, False), (0, -1_000_001, False), (1_000_001, 1, False)])
def test_invalid_requests_do_not_reach_models(row):
    with pytest.raises(ValueError, match="invalid refund"):
        models._oracle(lambda _: pytest.fail("invalid requests reached the model"))([row])


@pytest.mark.parametrize("engine", ["bend", "dafny", "lean"])
def test_real_refund_model_controls_and_bridges(tmp_path, engine, formal_tools):
    report, oracle = models.prepare(engine, tmp_path, formal_tools)
    assert report["status"] == "VERIFIED", report
    checks = report["checks"]
    assert {k: v["status"] for k, v in checks.items()} == REQUIRED_CHECKS
    assert checks["valid"]["model_sha256"] == checks["restored"]["model_sha256"]
    assert len({check["model_sha256"] for check in checks.values()}) == 3
    batch = [(100, -1_000_000, True), (1, 1, False), (0, 1, False), (8, 10, True),
             (40, 0, False), (30, 20, False), (1_000_000, 1_000_000, False), (0, -1, False)]
    expected = [("DUPLICATE", 100), ("REFUNDED", 0), ("EXCEEDS", 0), ("DUPLICATE", 8),
                ("INVALID", 40), ("REFUNDED", 10), ("REFUNDED", 0), ("INVALID", 0)]
    assert oracle(batch * 17) == expected * 17
    files = {"bend": "restored/model.mjs", "lean": "restored/Model.olean", "dafny": "restored-py/__main__.py"}
    (tmp_path / files[engine]).write_text("changed after verification")
    with pytest.raises(ValueError, match="changed after verification"):
        oracle(batch)
