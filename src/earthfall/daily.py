"""The unattended run: collect, retrain when due, forecast, write it down, check, export."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd

from earthfall import config, monitor, nasa, pipeline, record, snapshot
from earthfall.donki import DonkiClient, DonkiError, load_raw
from earthfall.monitor import Alarm
from earthfall.registry import Registry
from earthfall.tables import Tables, as_of, health

log = logging.getLogger("earthfall")


@dataclass(frozen=True)
class Done:
    shown: snapshot.Snapshot
    alarms: list[Alarm]
    retrained: bool


def _made_at(registry: Registry, name: str) -> pd.Timestamp:
    made = pd.Timestamp(registry.load(name).manifest["made_at"])
    return made.tz_convert("UTC").tz_localize(None)


def _age_days(registry: Registry, name: str | None, now: pd.Timestamp) -> float:
    if name is None:
        return float("inf")
    return (now - _made_at(registry, name)).total_seconds() / 86400


def retrain(paths: config.Paths, now: pd.Timestamp) -> bool:
    """Once a week, train a new version and let the gate decide. A refused one also counts."""
    registry = Registry(paths.models)
    newest = registry.versions()[-1:]
    if newest and _age_days(registry, newest[0], now) < config.RETRAIN_AFTER_DAYS:
        return False
    frame = pipeline.backtest(paths)
    pipeline.write_report(paths, frame)
    kind = registry.load(live).manifest["kind"] if (live := registry.live()) else "formula"
    pipeline.promote(paths, pipeline.train(paths, kind, now), frame)
    return True


def _as_expected(paths: config.Paths, chance: pd.Series) -> pd.Series:
    """Small chances are known to run too high on NASA's full list (studies/full_list).

    The honesty alarm must ring when something changes, not for what is already known.
    """
    test = snapshot.read_nasa_list_test(paths)
    if test is None:
        return chance
    low = [b for b in test.said_and_came if b.high <= config.CLOSE_CALL[0]]
    said, came = (sum(b.cmes * getattr(b, part) for b in low) for part in ("said", "came"))
    return chance.where(chance > config.CLOSE_CALL[0], chance * came / said)


def _settled(paths: config.Paths, known: pd.DataFrame, now: pd.Timestamp) -> pd.DataFrame:
    """What the honesty and timing checks look at: the live record once it is long enough,
    and the walk-forward test until then."""
    live = record.outcomes(record.read(paths.log), known).dropna(subset=["arrived"])
    begin = now - pd.Timedelta(days=monitor.HONEST_DAYS)
    if (
        len(live[live["launch"] >= begin]) >= monitor.HONEST_MINIMUM
        and live["error"].notna().sum() >= monitor.TIMING_ARRIVALS
    ):
        return live.assign(chance=_as_expected(paths, live["chance"]))
    test = pd.read_parquet(paths.reports / "backtest.parquet")
    kind = pipeline.live_version(paths).manifest["kind"]
    fed_live = test["launch"] >= pd.Timestamp(config.HISTORY_ENDS)
    chance = test[kind].where(~fed_live, _as_expected(paths, test[kind]))
    return test.assign(chance=chance, error=test["travel_hours"] - test["travel"])


def check(paths: config.Paths, tables: Tables, now: pd.Timestamp) -> list[Alarm]:
    known = as_of(tables, now)
    settled = _settled(paths, known, now).sort_values("launch")
    begin = now - pd.Timedelta(days=monitor.HONEST_DAYS)
    seen = tables.measurements["measured_at"]
    registry = Registry(paths.models)
    age = _age_days(registry, registry.live(), now)
    old = [Alarm("model is old", f"No new version has passed the gate for {age:.0f} days.")]
    return [
        *monitor.feed(pipeline.checked_at(paths), seen[seen <= now].max(), now),
        *(Alarm("bad data", problem) for problem in health(tables, now)[:1]),
        *monitor.shape(tables.measurements, now),
        *monitor.honest(settled[settled["launch"] >= begin]),
        *monitor.timing(settled["error"]),
        *(old if age > config.MODEL_OLD_AFTER_DAYS else []),
    ]


def run(paths: config.Paths, client: DonkiClient, now: pd.Timestamp) -> Done:
    try:
        pipeline.ingest(paths, client, now)
    except DonkiError as error:
        # One bad hour at NASA is normal. The feed alarm rings if it lasts.
        log.warning("could not read the feed: %s", error)
    try:
        pipeline.ingest_extra(paths, client, now, nasa.ENDPOINT)
    except DonkiError as error:
        log.warning("could not read NASA's model runs: %s", error)
    tables = pipeline.build(paths)
    try:
        retrained = retrain(paths, now)
    except pipeline.UnhealthyDataError as error:
        log.warning("not training on bad data: %s", error)
        retrained = False
    shown = snapshot.now(paths, now)
    record.write(paths.log, shown)
    runs = nasa.first_runs(load_raw([paths.seed, paths.raw], nasa.ENDPOINT), now)
    nasa.write(paths.nasa_log, runs, now)
    alarms = check(paths, tables, now)
    monitor.save(paths.alarms, alarms)
    snapshot.export(paths, now)
    record.export(paths, as_of(tables, now))
    for alarm in alarms:
        log.warning("alarm: %s: %s", alarm.name, alarm.text)
    return Done(shown, alarms, retrained)
