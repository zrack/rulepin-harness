"""Private, create-once experiment artifacts and digest-checked replay inputs."""

import hashlib
import json
import os
import re
from pathlib import Path
from uuid import UUID, uuid4

from .contracts import _parse
from .redaction import SUMMARY_POLICY, matrix_summary, protects_state


def file_digest(data):
    return hashlib.sha256(data).hexdigest()


class MatrixStore:
    def __init__(self, root: Path):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.run_id = str(uuid4())
        self.folder = root / self.run_id
        self.folder.mkdir(mode=0o700)
        self.hashes = {}
        self.redact_state = protects_state()

    def write(self, name, value):
        if name in self.hashes:
            raise ValueError("matrix evidence is create-once")
        if self.redact_state:
            if name == "scorecard.json":
                value = matrix_summary(value)
            elif name != "manifest.json":
                # Run code still references these slots in memory. Only files
                # actually written appear in the persisted manifest.
                self.hashes[name] = None
                return
        path = self.folder / name
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        data = (value if isinstance(value, str) else json.dumps(value, indent=2, allow_nan=False) + "\n").encode()
        partial = path.with_name(path.name + ".pending")
        with os.fdopen(os.open(partial, os.O_WRONLY | os.O_EXCL | os.O_CREAT, 0o600), "wb") as handle:
            handle.write(data)
        partial.rename(path)
        self.hashes[name] = file_digest(data)

    def finish(self):
        manifest = {"format": "vah.matrix/1", "run_id": self.run_id,
                    "artifacts": {name: digest for name, digest in self.hashes.items() if digest is not None}}
        if self.redact_state:
            manifest["redaction"] = SUMMARY_POLICY
        self.write("manifest.json", manifest)


def read_matrix(root: Path, run_id: str):
    if str(UUID(run_id)) != run_id:
        raise ValueError("invalid matrix run ID")
    folder = root / run_id
    if folder.is_symlink():
        raise ValueError("invalid matrix directory")

    def read(name, limit):
        path = folder / name
        if path.is_symlink() or path.parent.is_symlink() or not path.is_file():
            raise ValueError("required matrix artifact missing")
        with path.open("rb") as handle:
            data = handle.read(limit + 1)
        if len(data) > limit:
            raise ValueError("matrix artifact exceeds its size budget")
        return data

    manifest = _parse(read("manifest.json", 65536), "matrix manifest")
    if (not isinstance(manifest, dict) or manifest.get("format") != "vah.matrix/1"
            or manifest.get("run_id") != run_id):
        raise ValueError("incorrect matrix manifest")
    if "redaction" in manifest:
        raise ValueError("redacted evidence omits replay inputs")
    digests = manifest.get("artifacts")
    if not isinstance(digests, dict) or not digests or any(
        not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value) for value in digests.values()
    ):
        raise ValueError("invalid matrix artifact digests")

    def read_json(name):
        if name not in digests or Path(name).is_absolute() or ".." in Path(name).parts:
            raise ValueError("required matrix artifact missing")
        data = read(name, 16 * 1024 * 1024)
        if digests[name] != file_digest(data):
            raise ValueError("matrix artifact failed its integrity check")
        obj = _parse(data, "matrix artifact")
        if not isinstance(obj, dict):
            raise ValueError("expected an object in retained matrix evidence")
        return obj
    return read_json, digests
