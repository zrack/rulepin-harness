"""Store a local run and verify its integrity before replay."""

import hashlib
import json
import os
from pathlib import Path
from uuid import UUID

from .redaction import protects_state, run_summary


class EvidenceError(ValueError):
    pass


def save_run(root: Path, report: dict) -> Path:
    root.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder = root / report["run_id"]
    folder.mkdir(mode=0o700)  # Exclusive per run, including concurrent invocations.
    if protects_state():
        report = run_summary(report)
    contents = json.dumps(report, indent=2, allow_nan=False).encode() + b"\n"
    manifest = {"format": 1, "run_id": report["run_id"],
                "artifacts": {"run.json": hashlib.sha256(contents).hexdigest()}}
    for name, data in (("run.json", contents),
                       ("manifest.json", json.dumps(manifest, indent=2).encode() + b"\n")):
        # manifest.json appears last, after the complete report is available.
        pending = folder / (name + ".pending")
        with os.fdopen(os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as handle:
            handle.write(data)
        pending.rename(folder / name)
    return folder / "run.json"


def load_run(root: Path, run_id: str) -> dict:
    try:
        if str(UUID(run_id)) != run_id:
            raise ValueError
    except ValueError as exc:
        raise EvidenceError("invalid run ID") from exc
    folder = root / run_id
    if folder.is_symlink():
        raise EvidenceError("a saved run must be a local run directory")

    def read(name: str, limit: int) -> bytes:
        path = folder / name
        if path.is_symlink() or not path.is_file():
            raise EvidenceError("run evidence is missing or incomplete")
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
        if len(data) > limit:
            raise EvidenceError("saved run exceeds the evidence limit")
        return data

    def decode(data: bytes):
        try:
            return json.loads(data)
        except (ValueError, RecursionError) as exc:
            raise EvidenceError("invalid saved run JSON") from exc

    try:
        manifest = decode(read("manifest.json", 4096))
        data = read("run.json", 4 * 1024 * 1024)
        if (manifest["format"] != 1 or manifest["run_id"] != run_id
                or manifest["artifacts"]["run.json"] != hashlib.sha256(data).hexdigest()):
            raise EvidenceError("saved run failed its manifest integrity check")
        report = decode(data)
        if report["format"] != 1 or report["run_id"] != run_id:
            raise EvidenceError("unexpected saved run identity")
        if "redaction" in report:
            raise EvidenceError("redacted evidence omits replay inputs")
        return report
    except (KeyError, TypeError) as exc:
        raise EvidenceError("invalid saved run evidence") from exc
