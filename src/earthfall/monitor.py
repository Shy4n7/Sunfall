"""Alarms. Each one was first tried on the past, see docs/alarms.md."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from pathlib import Path

import numpy as np
import pandas as pd

from earthfall import config
from earthfall.features import build_features

# How far the count of arrivals may sit from what the chances added up to, in standard errors.
HONEST_LIMIT = 3.0
HONEST_DAYS = 180
HONEST_MINIMUM = 30

# Median hours between forecast and arrival, over this many of the newest arrivals.
TIMING_LIMIT_HOURS = 10.0
TIMING_ARRIVALS = 30

# Population stability index: 0 means the new clouds look like the old ones. Small groups
# differ by luck, so the limit is this plus SHAPE_LUCK / size for both groups.
SHAPE_LIMIT = 0.4
SHAPE_LUCK = 12.0
SHAPE_DAYS = 30
SHAPE_REFERENCE_DAYS = 3 * 365
SHAPE_MINIMUM = 15


@dataclass(frozen=True)
class Alarm:
    """`name` stays the same while the problem lasts, so one problem gives one message."""

    name: str
    text: str


def feed(checked_at: pd.Timestamp, newest: pd.Timestamp, now: pd.Timestamp) -> list[Alarm]:
    unread = (now - checked_at).total_seconds() / 3600
    if unread > config.STALE_AFTER_HOURS:
        return [Alarm("feed down", f"NASA's records were last read {unread:.0f} hours ago.")]
    silent = (now - newest).total_seconds() / 86400
    if silent > config.SILENT_AFTER_DAYS:
        text = f"The feed answers, but its newest measurement is {silent:.0f} days old."
        return [Alarm("feed silent", text)]
    return []


def honest(settled: pd.DataFrame) -> list[Alarm]:
    """`chance` and `arrived` of recent CMEs whose outcome is known."""
    if len(settled) < HONEST_MINIMUM:
        return []
    chance, came = settled["chance"].to_numpy(float), settled["arrived"].sum()
    off = (came - chance.sum()) / np.sqrt((chance * (1 - chance)).sum())
    if abs(off) <= HONEST_LIMIT:
        return []
    text = f"The chances added up to {chance.sum():.0f} arrivals, but {came:.0f} came."
    return [Alarm("chances are off", text)]


def timing(errors: pd.Series) -> list[Alarm]:
    """Hours from forecast to arrival, newest last."""
    newest = errors.dropna().tail(TIMING_ARRIVALS)
    if len(newest) < TIMING_ARRIVALS or abs(newest.median()) <= TIMING_LIMIT_HOURS:
        return []
    side = "earlier" if newest.median() < 0 else "later"
    text = f"The newest {len(newest)} arrivals came {abs(newest.median()):.0f} hours {side}"
    return [Alarm("arrival times are off", text + " than forecast (median).")]


def shift(new: np.ndarray, old: np.ndarray, bins: int = 5) -> float:
    """Population stability index over equal parts of the old values."""
    edges = np.quantile(old, np.linspace(0, 1, bins + 1)[1:-1])
    share = [
        (np.bincount(np.searchsorted(edges, values), minlength=bins) + 0.5)
        / (len(values) + bins / 2)
        for values in (new, old)
    ]
    return float(((share[0] - share[1]) * np.log(share[0] / share[1])).sum())


def shape(measurements: pd.DataFrame, now: pd.Timestamp) -> list[Alarm]:
    """Do new CMEs look like earlier ones from the same source?

    Sources are never mixed. The live feed lists many small CMEs that the history leaves out,
    so comparing the two would ring for a difference that is not a fault.
    """
    known = measurements[measurements["measured_at"] <= now]
    if known.empty:
        return []
    rows = known.sort_values("measured_at", kind="stable").drop_duplicates("cme_id", keep="last")
    rows = rows[rows["source"] == rows["source"].iloc[-1]]
    begin = now - pd.Timedelta(days=SHAPE_DAYS)
    new = rows[rows["launch"] >= begin]
    old = rows[
        (rows["launch"] < begin)
        & (rows["launch"] >= begin - pd.Timedelta(days=SHAPE_REFERENCE_DAYS))
    ]
    if min(len(new), len(old)) < SHAPE_MINIMUM:
        return []
    limit = SHAPE_LIMIT + SHAPE_LUCK * (1 / len(new) + 1 / len(old))
    pairs = {
        "distances from the Earth line": [
            build_features(part)["aim"].to_numpy() for part in (new, old)
        ],
        "longitudes": [part["lon"].to_numpy(float) for part in (new, old)],
        "widths": [part["half_width"].to_numpy(float) for part in (new, old)],
        "speeds": [part["speed"].to_numpy(float) for part in (new, old)],
    }
    return [
        Alarm(
            f"unusual {name}", f"The {name} of new CMEs do not look like earlier ones ({far:.2f})."
        )
        for name, (a, b) in pairs.items()
        if (far := shift(a, b)) > limit
    ]


def save(path: Path, alarms: list[Alarm]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps([asdict(a) for a in alarms], indent=2) + "\n", encoding="utf-8")
    part.replace(path)


def load(path: Path) -> list[Alarm]:
    return [Alarm(**row) for row in json.loads(path.read_text(encoding="utf-8"))]
