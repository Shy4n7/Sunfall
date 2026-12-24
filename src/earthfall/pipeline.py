"""The steps, each usable on its own: ingest, build, train, evaluate, predict."""

from __future__ import annotations

import json
import logging
from typing import Any

import numpy as np
import pandas as pd

from earthfall import config, evaluate, gate
from earthfall.donki import ENDPOINTS, DonkiClient, load_raw, save_raw
from earthfall.models import KINDS, ArrivalModel, TravelTime, update_for_waiting
from earthfall.registry import Registry, Version
from earthfall.tables import NOT_MEASURED, Tables, as_of, from_donki, from_history, health, join

log = logging.getLogger("earthfall")
BACKTEST_START = "2013-01-01"
GATE_YEARS = 3


class UnhealthyDataError(RuntimeError):
    """The data failed its checks, so nothing was trained."""


class NoLiveModelError(RuntimeError):
    """Nothing has passed the gate yet, so there is nothing to forecast with."""


def ingest(paths: config.Paths, client: DonkiClient, now: pd.Timestamp, days: int = 45) -> int:
    """Save every record of the last `days` that is new or was edited, and return how many.

    The window overlaps so that late edits are caught. Nothing is saved twice.
    """
    start, end = f"{now - pd.Timedelta(days=days):%Y-%m-%d}", f"{now:%Y-%m-%d}"
    # Read everything first: half a refresh could show a CME without its arrival.
    answers = {endpoint: client.fetch(endpoint, start, end) for endpoint in ENDPOINTS}
    saved = 0
    for endpoint, body in answers.items():
        seen = {_text(row) for row in load_raw([paths.seed, paths.raw], endpoint)}
        fresh = [row for row in body if _text(row) not in seen]
        if fresh:
            save_raw(paths.raw, endpoint, start, end, fresh)
        saved += len(fresh)
        log.info("%s: %d records, %d new or edited", endpoint, len(body), len(fresh))
    paths.last_read.parent.mkdir(parents=True, exist_ok=True)
    paths.last_read.write_text(json.dumps({"at": now.isoformat(timespec="seconds")}) + "\n")
    return saved


def ingest_extra(
    paths: config.Paths, client: DonkiClient, now: pd.Timestamp, endpoint: str, days: int = 45
) -> int:
    """Save new records the forecast does not need, so a failure here must not stop it."""
    start, end = f"{now - pd.Timedelta(days=days):%Y-%m-%d}", f"{now:%Y-%m-%d}"
    seen = {_text(row) for row in load_raw([paths.seed, paths.raw], endpoint)}
    fresh = [row for row in client.fetch(endpoint, start, end) if _text(row) not in seen]
    if fresh:
        save_raw(paths.raw, endpoint, start, end, fresh)
    log.info("%s: %d new or edited", endpoint, len(fresh))
    return len(fresh)


def _text(row: dict[str, Any]) -> str:
    return json.dumps(row, sort_keys=True)


def checked_at(paths: config.Paths) -> pd.Timestamp:
    """When the feed was last read with success. A fresh copy has only the seed."""
    if paths.last_read.exists():
        return pd.Timestamp(json.loads(paths.last_read.read_text())["at"])
    stamps = [path.name.split("__")[1][:15] for path in paths.seed.glob("CME_*.json.gz")]
    return pd.to_datetime(max(stamps), format="%Y%m%dT%H%M%S")


def build(paths: config.Paths) -> Tables:
    """Raw files to clean tables. Same raw files, same tables."""
    folders = [paths.seed, paths.raw]
    live = from_donki(*(load_raw(folders, endpoint) for endpoint in ENDPOINTS))
    tables = join(from_history(paths.history), live)
    tables.save(paths.clean)
    waiting = tables.quarantine["reason"].str.startswith(NOT_MEASURED).sum()
    log.info(
        "%d measurements, %d arrivals, %d without a direction, %d broken",
        len(tables.measurements),
        len(tables.arrivals),
        waiting,
        len(tables.quarantine) - waiting,
    )
    return tables


def last_known(tables: Tables) -> pd.Timestamp:
    return max(tables.measurements["measured_at"].max(), tables.arrivals["filed_at"].max())


def train(paths: config.Paths, kind: str, moment: pd.Timestamp) -> str:
    tables = Tables.load(paths.clean)
    if problems := health(tables, moment):
        raise UnhealthyDataError("; ".join(problems))
    known = as_of(tables, moment)
    name = Registry(paths.models).add(
        KINDS[kind]().fit(known), TravelTime().fit(known), known, str(moment)
    )
    log.info("trained %s (%s)", name, kind)
    return name


def backtest(paths: config.Paths, start: str = BACKTEST_START) -> pd.DataFrame:
    tables = Tables.load(paths.clean)
    # Launches still waiting for their label are left out by the scores, not guessed.
    settled_until = last_known(tables) - pd.Timedelta(days=config.LABEL_MATURITY_DAYS)
    end = (settled_until + pd.offsets.QuarterBegin(1, startingMonth=1)).normalize()
    frame = evaluate.walk_forward(tables, dict(KINDS), start, str(end))
    frame = frame[frame["launch"] <= settled_until].reset_index(drop=True)
    paths.reports.mkdir(parents=True, exist_ok=True)
    frame.to_parquet(paths.reports / "backtest.parquet", index=False)
    return frame


def write_report(paths: config.Paths, frame: pd.DataFrame) -> dict[str, Any]:
    result = evaluate.report(frame, list(KINDS), "formula")
    text = json.dumps(result, indent=2) + "\n"
    (paths.reports / "evaluation.json").write_text(text)
    return result


def judge(paths: config.Paths, name: str, frame: pd.DataFrame) -> gate.Decision:
    """Run the gate for one trained version and keep the answer beside it."""
    tables = Tables.load(paths.clean)
    registry = Registry(paths.models)
    candidate = registry.load(name)
    live = registry.load(current) if (current := registry.live()) else None
    recent = frame[frame["launch"] >= frame["launch"].max() - pd.DateOffset(years=GATE_YEARS)]
    jump = None
    if live is not None and live.manifest["kind"] == candidate.manifest["kind"]:
        change = candidate.arrival.predict(recent) - live.arrival.predict(recent)
        jump = float(np.abs(change).mean())
    decision = gate.decide(
        recent,
        candidate.manifest["kind"],
        live.manifest["kind"] if live else None,
        health(tables, pd.Timestamp(candidate.manifest["known_as_of"])),
        jump,
    )
    text = json.dumps(decision.as_dict(), indent=2) + "\n"
    (paths.models / name / "gate.json").write_text(text)
    return decision


def promote(paths: config.Paths, name: str, frame: pd.DataFrame) -> gate.Decision:
    decision = judge(paths, name, frame)
    if decision.ship:
        Registry(paths.models).promote(name, "passed the gate")
        log.info("%s is live", name)
    else:
        log.warning("%s was held back", name)
    return decision


FORECAST_COLUMNS = [
    *("cme_id", "launch", "lat", "lon", "half_width", "speed"),
    *("chance_at_launch", "chance_now", "expected", "from", "to"),
]


def forecast(
    known: pd.DataFrame, arrival: ArrivalModel, travel: TravelTime, moment: pd.Timestamp, days: int
) -> pd.DataFrame:
    """Chance and arrival window of every recent CME not yet linked to an arrival."""
    recent = known["launch"] >= moment - pd.Timedelta(days=days)
    out = known[recent & known["arrival"].isna()].reset_index(drop=True)
    if out.empty:
        return pd.DataFrame(columns=FORECAST_COLUMNS)
    chance = arrival.predict(out)
    hours = travel.predict(out)
    low, high = travel.interval(hours)
    flown = (moment - out["launch"]).dt.total_seconds().to_numpy() / 3600.0
    out["chance_at_launch"] = chance
    out["chance_now"] = update_for_waiting(chance, travel.still_coming(flown - hours))
    for name, value in (("expected", hours), ("from", low), ("to", high)):
        out[name] = (out["launch"] + pd.to_timedelta(value, unit="h")).dt.round("h")
    return out[FORECAST_COLUMNS].sort_values("chance_now", ascending=False, ignore_index=True)


def live_version(paths: config.Paths) -> Version:
    registry = Registry(paths.models)
    current = registry.live()
    if current is None:
        raise NoLiveModelError("no live model: train and promote one first")
    return registry.load(current)


def predict(
    paths: config.Paths, moment: pd.Timestamp, days: int = config.FORECAST_DAYS
) -> pd.DataFrame:
    """Forecast with the live model and what was known at `moment`."""
    model = live_version(paths)
    known = as_of(Tables.load(paths.clean), moment)
    return forecast(known, model.arrival, model.travel, moment, days).assign(model=model.name)
