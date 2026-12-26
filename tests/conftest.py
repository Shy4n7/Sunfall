from __future__ import annotations

import shutil
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from sunfall.config import Paths
from sunfall.tables import ARRIVALS, Tables

ROOT = Path(__file__).parent.parent


@pytest.fixture
def made_up() -> Tables:
    """1,500 invented CMEs whose arrival depends on aim, width and speed."""
    rng = np.random.default_rng(3)
    n = 1500
    launch = pd.Timestamp("2015-01-01") + pd.to_timedelta(np.sort(rng.uniform(0, 1800, n)), "D")
    lat, lon = rng.normal(0, 25, n).clip(-80, 80), rng.uniform(-120, 120, n)
    width, speed = rng.uniform(10, 60, n), rng.uniform(250, 1800, n)
    off = np.hypot(lat, lon)
    arrived = rng.uniform(size=n) < 1 / (1 + np.exp(0.12 * (off - width - 5)))
    ids = [f"FAKE-{i:05d}" for i in range(n)]
    measurements = pd.DataFrame(
        {
            "cme_id": ids,
            "launch": launch,
            "lat": lat,
            "lon": lon,
            "half_width": width,
            "speed": speed,
            "measured_at": launch + pd.Timedelta(hours=12),
            "source": "test",
        }
    )
    hours = 20 + 33000 / speed.clip(500) + rng.normal(0, 8, n)
    arrival = launch + pd.to_timedelta(hours, unit="h")
    arrivals = pd.DataFrame(
        {
            "cme_id": ids,
            "arrival": arrival,
            "filed_at": arrival + pd.Timedelta(days=2),
            "source": "test",
        }
    )[arrived]
    empty = pd.DataFrame(columns=["cme_id", "reason", "row"], dtype=str)
    return Tables(measurements, arrivals[ARRIVALS].reset_index(drop=True), empty)


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Paths:
    """A private copy of the project's data, so tests never touch real state."""
    shutil.copytree(ROOT / "data", tmp_path / "data")
    shutil.copytree(ROOT / "site" / "fonts", tmp_path / "site" / "fonts")
    monkeypatch.setenv("SUNFALL_HOME", str(tmp_path))
    return Paths()
