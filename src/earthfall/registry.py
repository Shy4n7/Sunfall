"""A small model store on disk. Versions are never changed. One pointer says which is live."""

from __future__ import annotations

import hashlib
import json
import os
import platform
import subprocess
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pandas as pd
import sklearn

from earthfall import __version__
from earthfall.models import KINDS, ArrivalModel, TravelTime


class RegistryError(RuntimeError):
    pass


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def table_hash(table: pd.DataFrame) -> str:
    """Same rows, same hash, on any machine."""
    return hashlib.sha256(table.to_csv(index=False).encode()).hexdigest()


def _commit() -> str:
    if from_ci := os.environ.get("GITHUB_SHA"):
        return from_ci
    try:
        done = subprocess.run(
            ["git", "rev-parse", "HEAD"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
            timeout=10,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"
    return done.stdout.strip()


@dataclass(frozen=True)
class Version:
    name: str
    arrival: ArrivalModel
    travel: TravelTime
    manifest: dict[str, Any]


class Registry:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self._pointer = folder / "live.json"

    def versions(self) -> list[str]:
        return sorted(p.parent.name for p in self.folder.glob("v*/manifest.json"))

    def add(
        self, arrival: ArrivalModel, travel: TravelTime, trained_on: pd.DataFrame, as_of: str
    ) -> str:
        existing = self.versions()
        name = f"v{int(existing[-1][1:]) + 1 if existing else 1:04d}"
        folder = self.folder / name
        folder.mkdir(parents=True)
        files = [arrival.save(folder), travel.save(folder)]
        settled = trained_on.dropna(subset=["arrived"])
        manifest = {
            "version": name,
            "kind": arrival.kind,
            "made_at": datetime.now(UTC).isoformat(timespec="seconds"),
            "known_as_of": as_of,
            "cmes": len(settled),
            "arrivals": int(settled["arrived"].sum()),
            "data_sha256": table_hash(trained_on),
            "files": {f.name: file_hash(f) for f in files},
            "code_commit": _commit(),
            "code_version": __version__,
            "python": platform.python_version(),
            "scikit_learn": sklearn.__version__,
        }
        # The manifest goes last: a folder without one is an unfinished version and is ignored.
        (folder / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        return name

    def load(self, name: str) -> Version:
        folder = self.folder / name
        try:
            manifest = json.loads((folder / "manifest.json").read_text())
        except FileNotFoundError as error:
            raise RegistryError(f"no such version: {name}") from error
        for file, expected in manifest["files"].items():
            if file_hash(folder / file) != expected:
                raise RegistryError(f"{name}/{file} was changed after it was saved")
        model_file = next(f for f in manifest["files"] if f.startswith("model."))
        arrival = KINDS[manifest["kind"]].load(folder / model_file)
        return Version(name, arrival, TravelTime.load(folder / "travel.json"), manifest)

    def _history(self) -> list[dict[str, Any]]:
        if not self._pointer.exists():
            return []
        return json.loads(self._pointer.read_text())["history"]

    def live(self) -> str | None:
        history = self._history()
        return history[-1]["version"] if history else None

    def promote(self, name: str, reason: str) -> None:
        self.load(name)  # refuses missing or damaged versions
        entry = {
            "version": name,
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "reason": reason,
        }
        part = self._pointer.with_suffix(".part")
        part.write_text(json.dumps({"history": [*self._history(), entry]}, indent=2) + "\n")
        part.replace(self._pointer)

    def rollback(self) -> str:
        """Go back to the last version that was live before the current one."""
        history = self._history()
        current = self.live()
        earlier = [h["version"] for h in history if h["version"] != current]
        if not earlier:
            raise RegistryError("there is no earlier live version")
        self.promote(earlier[-1], f"rollback from {current}")
        return earlier[-1]
