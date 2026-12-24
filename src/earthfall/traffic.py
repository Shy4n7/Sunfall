"""Watches the API while it runs: speed, errors, and whether the model is asked strange things.

One row per request, kept for a week in a small SQLite file. No address, name or browser is kept.
"""

from __future__ import annotations

import sqlite3
import threading
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pandas as pd
from pydantic import AwareDatetime, BaseModel, Field

from earthfall import monitor
from earthfall.monitor import Gauge

KEEP_DAYS = 7
TRACE = 160
ERROR_LIMIT_PERCENT = 1.0
SLOW_LIMIT_MS = 300.0
REFUSED_LIMIT_PERCENT = 20.0
REQUESTS_NEEDED = 20
INPUTS = ("lat", "lon", "half_width", "speed")
LABELS = {"lat": "latitudes", "lon": "longitudes", "half_width": "widths", "speed": "speeds"}
CHANCE_EDGES = np.linspace(0, 1, 11)

# Test traffic is kept apart, one group per test, so it never colours the real numbers.
REAL = "real"
TEST_NAME = r"^[a-z0-9]{1,12}$"

SCHEMA = """
create table if not exists requests (
  at real not null, kind text not null, route text not null, status integer not null,
  ms real not null, model text, chance real, lat real, lon real, half_width real, speed real
);
create index if not exists requests_at on requests (kind, at);
"""


class Asked(BaseModel):
    """What the model was asked and what it said."""

    model: str
    chance: float
    lat: float
    lon: float
    half_width: float
    speed: float


class Traffic:
    """The store. Safe to use from many threads, and never allowed to break a request."""

    def __init__(self, path: Path, clock: Callable[[], float]) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        self._clock = clock
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
        self._db.execute("pragma journal_mode=wal")
        self._db.execute("pragma synchronous=normal")
        self._db.executescript(SCHEMA)
        self._written = 0

    def add(self, kind: str, route: str, status: int, ms: float, asked: Asked | None) -> None:
        extra = asked or Asked.model_construct()
        row = [getattr(extra, name, None) for name in ("model", "chance", *INPUTS)]
        now = self._clock()
        with self._lock:
            self._db.execute(
                "insert into requests values (?,?,?,?,?,?,?,?,?,?,?)",
                [now, kind, route, status, ms, *row],
            )
            self._written += 1
            if self._written % 1000 == 1:
                self._db.execute("delete from requests where at < ?", [now - KEEP_DAYS * 86400])

    def read(self, kind: str, minutes: int) -> pd.DataFrame:
        with self._lock:
            found = self._db.execute(
                "select * from requests where kind = ? and at >= ? order by at",
                [kind, self._clock() - minutes * 60],
            )
            names = [column[0] for column in found.description]
            return pd.DataFrame(found.fetchall(), columns=names)

    def close(self) -> None:
        with self._lock:
            self._db.close()


class Route(BaseModel):
    route: str
    requests: int
    failed: int = Field(description="our fault, status 500 and up")
    refused: int = Field(description="the caller's fault, status 400 to 499")
    median_ms: float
    slow_ms: float = Field(description="95 of 100 were faster than this")


class Minute(BaseModel):
    at: AwareDatetime
    requests: int
    failed: int
    slow_ms: float | None


class Beat(BaseModel):
    ms: float
    status: int


class Watch(BaseModel):
    """The API over the last `minutes`, seen from outside and from inside the model."""

    as_of: AwareDatetime
    kind: str
    minutes: int
    requests: int
    failed: int
    refused: int
    median_ms: float | None
    slow_ms: float | None
    routes: list[Route]
    per_minute: list[Minute]
    model: str
    asked: int = Field(description="times the model was asked about a CME")
    average_chance: float | None
    average_chance_in_training: float
    chances: list[float] = Field(description="share of answers per tenth, from 0-10% to 90-100%")
    chances_in_training: list[float]
    unlike_training: int = Field(description="inputs outside what the model has ever seen")
    trace: list[Beat] = Field(description="the newest requests, oldest first")
    gauges: list[Gauge]


def _shares(chances: pd.Series) -> list[float]:
    counts = np.histogram(chances.astype(float), bins=CHANCE_EDGES)[0]
    return [round(float(n) / max(1, len(chances)), 4) for n in counts]


def _slow(values: pd.Series) -> float:
    return round(float(values.quantile(0.95)), 1)


def _input_gauges(asked: pd.DataFrame, learned: pd.DataFrame) -> list[Gauge]:
    gauges = []
    for column in INPUTS:
        name, label = f"strange {LABELS[column]}", f"Change in {LABELS[column]} asked about"
        limit = monitor.SHAPE_LIMIT
        if len(asked) < REQUESTS_NEEDED:
            few = f"Needs {REQUESTS_NEEDED} questions, has {len(asked)}."
            gauges.append(Gauge(name, label, None, limit, few))
            continue
        limit += monitor.SHAPE_LUCK * (1 / len(asked) + 1 / len(learned))
        far = monitor.shift(asked[column].to_numpy(float), learned[column].to_numpy(float))
        text = f"The {LABELS[column]} it is asked about do not look like those it learned from."
        gauges.append(Gauge(name, label, round(far, 2), round(limit, 2), text))
    return gauges


def _speed_gauges(rows: pd.DataFrame) -> list[Gauge]:
    failed = Gauge(
        "failing",
        "Requests that failed, percent",
        None,
        ERROR_LIMIT_PERCENT,
        f"Needs {REQUESTS_NEEDED} requests, has {len(rows)}.",
    )
    slow = Gauge("slow", "Slowest 1 in 20, milliseconds", None, SLOW_LIMIT_MS, failed.text)
    refused = Gauge(
        "refusing", "Requests refused, percent", None, REFUSED_LIMIT_PERCENT, failed.text
    )
    if len(rows) < REQUESTS_NEEDED:
        return [failed, slow, refused]
    turned = float(rows["status"].between(400, 499).mean() * 100)
    share, wait = float((rows["status"] >= 500).mean() * 100), _slow(rows["ms"])
    return [
        Gauge(failed.name, failed.label, round(share, 1), failed.limit, f"{share:.1f}% failed."),
        Gauge(slow.name, slow.label, wait, slow.limit, f"1 in 20 took over {wait:.0f} ms."),
        Gauge(
            refused.name,
            refused.label,
            round(turned, 1),
            refused.limit,
            f"{turned:.0f}% held values no real CME can have. Check the units being sent.",
        ),
    ]


def watch(
    traffic: Traffic,
    kind: str,
    minutes: int,
    now: pd.Timestamp,
    model: str,
    learned: pd.DataFrame,
) -> Watch:
    """`learned` holds what the live model was trained on, with the `chance` it gives each."""
    rows = traffic.read(kind, minutes)
    asked = rows.dropna(subset=["chance"])
    failed, refused = rows["status"] >= 500, rows["status"].between(400, 499)
    outside = pd.Series(False, index=asked.index)
    for column in INPUTS:
        outside |= ~asked[column].astype(float).between(
            learned[column].min(), learned[column].max()
        )
    routes = [
        Route(
            route=str(name),
            requests=len(part),
            failed=int((part["status"] >= 500).sum()),
            refused=int(part["status"].between(400, 499).sum()),
            median_ms=round(float(part["ms"].median()), 1),
            slow_ms=_slow(part["ms"]),
        )
        for name, part in rows.groupby("route")
    ]
    this_minute = now.floor("min")
    at = pd.to_datetime(rows["at"], unit="s").dt.floor("min")
    grouped = dict(iter(rows.groupby(at)))
    span = min(minutes, 60)
    per_minute = []
    for back in reversed(range(span)):
        moment = this_minute - pd.Timedelta(minutes=back)
        part = grouped.get(moment)
        per_minute.append(
            Minute(
                at=moment.tz_localize("UTC").to_pydatetime(),
                requests=0 if part is None else len(part),
                failed=0 if part is None else int((part["status"] >= 500).sum()),
                slow_ms=None if part is None else _slow(part["ms"]),
            )
        )
    return Watch(
        as_of=now.tz_localize("UTC").to_pydatetime(),
        kind=kind,
        minutes=minutes,
        requests=len(rows),
        failed=int(failed.sum()),
        refused=int(refused.sum()),
        median_ms=round(float(rows["ms"].median()), 1) if len(rows) else None,
        slow_ms=_slow(rows["ms"]) if len(rows) else None,
        routes=sorted(routes, key=lambda r: -r.requests),
        per_minute=per_minute,
        model=model,
        asked=len(asked),
        average_chance=round(float(asked["chance"].mean()), 4) if len(asked) else None,
        average_chance_in_training=round(float(learned["chance"].mean()), 4),
        chances=_shares(asked["chance"]),
        chances_in_training=_shares(learned["chance"]),
        unlike_training=int(outside.sum()),
        trace=[
            Beat(ms=round(float(ms), 1), status=int(status))
            for ms, status in rows[["ms", "status"]].tail(TRACE).itertuples(index=False)
        ],
        gauges=[*_speed_gauges(rows), *_input_gauges(asked, learned)],
    )
