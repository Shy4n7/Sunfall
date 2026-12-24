"""The steps, each usable on its own: ingest, build, train, evaluate, predict."""

from __future__ import annotations

import json
import logging
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from earthfall import config, evaluate, gate
from earthfall.donki import ENDPOINTS, DonkiClient, load_raw, save_raw
from earthfall.models import KINDS, TravelTime, update_for_waiting
from earthfall.registry import Registry
from earthfall.tables import NOT_MEASURED, Tables, as_of, from_donki, from_history, health, join

log = logging.getLogger("earthfall")
BACKTEST_START = "2013-01-01"
GATE_YEARS = 3


class UnhealthyDataError(RuntimeError):
    """The data failed its checks, so nothing was trained."""


def ingest(paths: config.Paths, client: DonkiClient, today: date, days: int = 45) -> list[Path]:
    """Save the last `days` of records. The window overlaps so that late edits are caught."""
    start, end = (today - timedelta(days=days)).isoformat(), today.isoformat()
    saved = []
    for endpoint in ENDPOINTS:
        body = client.fetch(endpoint, start, end)
        saved.append(save_raw(paths.raw, endpoint, start, end, body))
        log.info("%s: %d records", endpoint, len(body))
    return saved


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


def predict(paths: config.Paths, moment: pd.Timestamp, days: int = 7) -> pd.DataFrame:
    """Forecast every CME of the last `days` that has not been linked to an arrival yet."""
    registry = Registry(paths.models)
    current = registry.live()
    if current is None:
        raise RuntimeError("no live model: train and promote one first")
    model = registry.load(current)
    known = as_of(Tables.load(paths.clean), moment)
    recent = known["launch"] >= moment - pd.Timedelta(days=days)
    open_ = known[recent & known["arrival"].isna()].reset_index(drop=True)
    columns = ["cme_id", "launch", "chance_at_launch", "chance_now", "expected", "from", "to"]
    if open_.empty:
        return pd.DataFrame(columns=[*columns, "model"])
    chance = model.arrival.predict(open_)
    hours = model.travel.predict(open_)
    low, high = model.travel.interval(hours)
    flown = (moment - open_["launch"]).dt.total_seconds().to_numpy() / 3600.0
    out = open_[["cme_id", "launch"]].copy()
    out["chance_at_launch"] = chance
    out["chance_now"] = update_for_waiting(chance, model.travel.still_coming(flown - hours))
    for name, value in (("expected", hours), ("from", low), ("to", high)):
        out[name] = (open_["launch"] + pd.to_timedelta(value, unit="h")).dt.round("h")
    out["model"] = current
    return out.sort_values("chance_now", ascending=False, ignore_index=True)
