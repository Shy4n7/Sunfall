"""The control room: what the pipeline did, what it watches, and what a fault would look like."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import AwareDatetime, BaseModel, Field

from earthfall import config, monitor, nasa, pipeline, record
from earthfall.registry import Registry
from earthfall.tables import NOT_MEASURED, Tables

Reader = Callable[[config.Paths, Tables, pd.Timestamp, pd.Timestamp], list[monitor.Gauge]]
KEEP_RUNS = 120


class Run(BaseModel):
    """One run. Fields are missing for the first few, made before runs were written down."""

    at: AwareDatetime
    trigger: str | None = Field(default=None, description="schedule, push or by hand")
    seconds: float | None = None
    feed_ok: bool | None = None
    new_records: int | None = None
    clouds: int
    best: float
    alarms: list[str] = []
    retrained: bool = False
    model: str


class Reading(BaseModel):
    name: str
    label: str
    value: float | None
    limit: float
    ringing: bool
    text: str


class GateCheck(BaseModel):
    name: str
    passed: bool
    detail: str


class ModelVersion(BaseModel):
    version: str
    kind: str
    made_at: AwareDatetime
    cmes: int
    arrivals: int
    live: bool
    shipped: bool
    checks: list[GateCheck]


class Drill(BaseModel):
    """The same alarms, read again on data that was broken on purpose."""

    id: str
    label: str
    fault: str
    gauges: list[Reading]


class Control(BaseModel):
    as_of: AwareDatetime
    every_hours: int = config.RUN_EVERY_HOURS
    first_run_minute: int = config.RUN_MINUTE
    measurements: int
    without_direction: int
    broken: int
    arrivals: int
    forecasts_logged: int
    nasa_logged: int
    gauges: list[Reading]
    drills: list[Drill]
    versions: list[ModelVersion]
    runs: list[Run] = Field(description="newest first")


def write_run(path: Path, run: Run) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as out:
        out.write(run.model_dump_json() + "\n")


def read_runs(paths: config.Paths) -> list[Run]:
    """Newest first. Runs made before `runs.jsonl` existed are told from the forecasts they left."""
    lines = paths.runs.read_text(encoding="utf-8").splitlines() if paths.runs.exists() else []
    runs = {run.at: run for run in map(Run.model_validate_json, lines)}
    for moment, rows in record.read(paths.log).groupby("made_at"):
        at = pd.Timestamp(str(moment)).tz_localize("UTC").to_pydatetime()
        if at not in runs:
            runs[at] = Run(
                at=at, clouds=len(rows), best=rows["chance"].max(), model=rows["model"].iloc[0]
            )
    return [runs[at] for at in sorted(runs, reverse=True)]


def _versions(paths: config.Paths) -> list[ModelVersion]:
    registry = Registry(paths.models)
    out = []
    for name in reversed(registry.versions()):
        gate = paths.models / name / "gate.json"
        decision: dict[str, Any] = {"ship": False, "checks": []}
        if gate.exists():
            decision = json.loads(gate.read_text())
        manifest = registry.load(name).manifest
        out.append(
            ModelVersion(
                version=name,
                kind=manifest["kind"],
                made_at=manifest["made_at"],
                cmes=manifest["cmes"],
                arrivals=manifest["arrivals"],
                live=name == registry.live(),
                shipped=decision["ship"],
                checks=decision["checks"],
            )
        )
    return out


def _readings(gauges: list[monitor.Gauge]) -> list[Reading]:
    return [
        Reading(
            name=g.name,
            label=g.label,
            value=g.value,
            limit=g.limit,
            ringing=g.ringing,
            text=g.text,
        )
        for g in gauges
    ]


def _broken_since(
    tables: Tables, now: pd.Timestamp, fault: Callable[[pd.DataFrame], pd.DataFrame]
) -> Tables:
    """The fault as it would look a month after it began."""
    rows = tables.measurements.copy()
    late = rows["launch"] >= now - pd.Timedelta(days=monitor.SHAPE_DAYS)
    rows.loc[late] = fault(rows[late])
    return Tables(rows, tables.arrivals, tables.quarantine)


FAULTS: dict[str, tuple[str, str, Callable[[pd.DataFrame], pd.DataFrame]]] = {
    "widths": (
        "Double the widths",
        "For a month, NASA's feed sends the full width of each cloud where it used to send half.",
        lambda t: t.assign(half_width=(t["half_width"] * 2).clip(upper=90)),
    ),
    "aimed": (
        "Aim every cloud at Earth",
        "For a month, every direction arrives as zero, which means straight at us.",
        lambda t: t.assign(lat=0.0, lon=0.0),
    ),
    "turned": (
        "Turn every direction by 30 degrees",
        "For a month, every longitude is 30 degrees off.",
        lambda t: t.assign(lon=(t["lon"] + 210) % 360 - 180),
    ),
}


def drills(paths: config.Paths, tables: Tables, now: pd.Timestamp, read: Reader) -> list[Drill]:
    checked_at = pipeline.checked_at(paths)
    dead = Drill(
        id="feed",
        label="Cut the line to NASA",
        fault="NASA's feed stops answering, and 30 hours go by.",
        gauges=_readings(read(paths, tables, now + pd.Timedelta(hours=30), checked_at)),
    )
    return [dead] + [
        Drill(
            id=name,
            label=label,
            fault=text,
            gauges=_readings(read(paths, _broken_since(tables, now, fault), now, checked_at)),
        )
        for name, (label, text, fault) in FAULTS.items()
    ]


def build(paths: config.Paths, tables: Tables, now: pd.Timestamp, read: Reader) -> Control:
    unmeasured = int(tables.quarantine["reason"].str.startswith(NOT_MEASURED).sum())
    return Control(
        as_of=now.tz_localize("UTC").to_pydatetime(),
        measurements=len(tables.measurements),
        without_direction=unmeasured,
        broken=len(tables.quarantine) - unmeasured,
        arrivals=len(tables.arrivals),
        forecasts_logged=len(record.read(paths.log)),
        nasa_logged=len(nasa.read(paths.nasa_log)),
        gauges=_readings(read(paths, tables, now, pipeline.checked_at(paths))),
        drills=drills(paths, tables, now, read),
        versions=_versions(paths),
        runs=read_runs(paths)[:KEEP_RUNS],
    )


def export(paths: config.Paths, tables: Tables, now: pd.Timestamp, read: Reader) -> Path:
    path = paths.site / "data" / "control.json"
    path.write_text(build(paths, tables, now, read).model_dump_json(indent=1) + "\n")
    return path
