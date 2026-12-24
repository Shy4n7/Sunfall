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


@dataclass(frozen=True)
class Gauge:
    """One thing that is watched. `value` is missing while there is too little to go by."""

    name: str
    label: str
    value: float | None
    limit: float
    text: str

    @property
    def ringing(self) -> bool:
        return self.value is not None and self.value > self.limit


def rings(gauges: list[Gauge]) -> list[Alarm]:
    return [Alarm(g.name, g.text) for g in gauges if g.ringing]


def read_feed(checked_at: pd.Timestamp, newest: pd.Timestamp, now: pd.Timestamp) -> list[Gauge]:
    unread = (now - checked_at).total_seconds() / 3600
    # Counted up to the last reading, so a dead feed is not also called a silent one.
    silent = max(0.0, (checked_at - newest).total_seconds() / 86400)
    return [
        Gauge(
            "feed down",
            "Hours since NASA's records were read",
            round(unread, 1),
            config.STALE_AFTER_HOURS,
            f"NASA's records were last read {unread:.0f} hours ago.",
        ),
        Gauge(
            "feed silent",
            "Days without a new measurement",
            round(silent, 1),
            config.SILENT_AFTER_DAYS,
            f"The feed answers, but its newest measurement is {silent:.0f} days old.",
        ),
    ]


def feed(checked_at: pd.Timestamp, newest: pd.Timestamp, now: pd.Timestamp) -> list[Alarm]:
    return rings(read_feed(checked_at, newest, now))


def read_honest(settled: pd.DataFrame) -> Gauge:
    name, label = "chances are off", "Arrivals against what the chances promised"
    if len(settled) < HONEST_MINIMUM:
        few = f"Needs {HONEST_MINIMUM} settled CMEs, has {len(settled)}."
        return Gauge(name, label, None, HONEST_LIMIT, few)
    chance, came = settled["chance"].to_numpy(float), settled["arrived"].sum()
    off = abs(came - chance.sum()) / np.sqrt((chance * (1 - chance)).sum())
    text = f"The chances added up to {chance.sum():.0f} arrivals, but {came:.0f} came."
    return Gauge(name, label, round(float(off), 2), HONEST_LIMIT, text)


def honest(settled: pd.DataFrame) -> list[Alarm]:
    """`chance` and `arrived` of recent CMEs whose outcome is known."""
    return rings([read_honest(settled)])


def read_timing(errors: pd.Series) -> Gauge:
    name, label = "arrival times are off", "Hours between forecast and arrival"
    newest = errors.dropna().tail(TIMING_ARRIVALS)
    if len(newest) < TIMING_ARRIVALS:
        few = f"Needs {TIMING_ARRIVALS} arrivals, has {len(newest)}."
        return Gauge(name, label, None, TIMING_LIMIT_HOURS, few)
    middle = float(newest.median())
    side = "earlier" if middle < 0 else "later"
    text = f"The newest {len(newest)} arrivals came {abs(middle):.0f} hours {side}"
    return Gauge(
        name, label, round(abs(middle), 1), TIMING_LIMIT_HOURS, text + " than forecast (median)."
    )


def timing(errors: pd.Series) -> list[Alarm]:
    """Hours from forecast to arrival, newest last."""
    return rings([read_timing(errors)])


def shift(new: np.ndarray, old: np.ndarray, bins: int = 5) -> float:
    """Population stability index over equal parts of the old values."""
    edges = np.quantile(old, np.linspace(0, 1, bins + 1)[1:-1])
    share = [
        (np.bincount(np.searchsorted(edges, values), minlength=bins) + 0.5)
        / (len(values) + bins / 2)
        for values in (new, old)
    ]
    return float(((share[0] - share[1]) * np.log(share[0] / share[1])).sum())


def read_shape(measurements: pd.DataFrame, now: pd.Timestamp) -> list[Gauge]:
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
    pairs = {
        "distances from the Earth line": lambda part: build_features(part)["aim"],
        "longitudes": lambda part: part["lon"],
        "widths": lambda part: part["half_width"],
        "speeds": lambda part: part["speed"],
    }
    gauges = []
    for name, column in pairs.items():
        names = (f"unusual {name}", f"Change in {name}")
        if min(len(new), len(old)) < SHAPE_MINIMUM:
            few = f"Needs {SHAPE_MINIMUM} new and {SHAPE_MINIMUM} earlier CMEs."
            gauges.append(Gauge(*names, None, SHAPE_LIMIT, few))
            continue
        limit = SHAPE_LIMIT + SHAPE_LUCK * (1 / len(new) + 1 / len(old))
        far = shift(column(new).to_numpy(float), column(old).to_numpy(float))
        text = f"The {name} of new CMEs do not look like earlier ones ({far:.2f})."
        gauges.append(Gauge(*names, round(far, 2), round(limit, 2), text))
    return gauges


def shape(measurements: pd.DataFrame, now: pd.Timestamp) -> list[Alarm]:
    return rings(read_shape(measurements, now))


def save(path: Path, alarms: list[Alarm]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps([asdict(a) for a in alarms], indent=2) + "\n", encoding="utf-8")
    part.replace(path)


def load(path: Path) -> list[Alarm]:
    return [Alarm(**row) for row in json.loads(path.read_text(encoding="utf-8"))]
