"""The unattended run: collect, retrain when due, forecast, write it down, check, export."""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass

import pandas as pd

from sunfall import config, control, monitor, nasa, pipeline, record, share, snapshot
from sunfall.donki import DonkiClient, DonkiError, load_raw
from sunfall.monitor import Alarm, Gauge
from sunfall.registry import Registry
from sunfall.tables import MAX_BROKEN, Tables, as_of, broken_share, health

log = logging.getLogger("sunfall")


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


def gauges(
    paths: config.Paths, tables: Tables, now: pd.Timestamp, checked_at: pd.Timestamp
) -> list[Gauge]:
    """Everything that is watched, with its limit. The alarms are the ones above it."""
    known = as_of(tables, now)
    settled = _settled(paths, known, now).sort_values("launch")
    begin = now - pd.Timedelta(days=monitor.HONEST_DAYS)
    seen = tables.measurements["measured_at"]
    registry = Registry(paths.models)
    age = _age_days(registry, registry.live(), now)
    problems = health(tables, now)
    broken = broken_share(tables) * 100
    return [
        *monitor.read_feed(checked_at, seen[seen <= now].max(), now),
        Gauge(
            "bad data",
            "Broken rows, percent",
            # Any failed health check rings, also those that are not about broken rows.
            round(max(broken, 100.0 if problems else 0.0), 2),
            MAX_BROKEN * 100,
            problems[0] if problems else "The tables pass their health checks.",
        ),
        *monitor.read_shape(tables.measurements, now),
        monitor.read_honest(settled[settled["launch"] >= begin]),
        monitor.read_timing(settled["error"]),
        Gauge(
            "model is old",
            "Days since a version passed the gate",
            round(age, 1),
            config.MODEL_OLD_AFTER_DAYS,
            f"No new version has passed the gate for {age:.0f} days.",
        ),
    ]


def run(
    paths: config.Paths, client: DonkiClient, now: pd.Timestamp, trigger: str = "by hand"
) -> Done:
    began = time.monotonic()
    saved, feed_ok = 0, True
    try:
        saved = pipeline.ingest(paths, client, now)
    except DonkiError as error:
        feed_ok = False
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
    alarms = monitor.rings(gauges(paths, tables, now, pipeline.checked_at(paths)))
    monitor.save(paths.alarms, alarms)
    control.write_run(
        paths.runs,
        control.Run(
            at=shown.as_of,
            trigger=trigger,
            seconds=round(time.monotonic() - began, 1),
            feed_ok=feed_ok,
            new_records=saved,
            clouds=len(shown.clouds),
            best=max((c.chance_now for c in shown.clouds), default=0.0),
            alarms=[a.name for a in alarms],
            retrained=retrained,
            model=shown.model,
        ),
    )
    snapshot.export(paths, now)
    record.export(paths, as_of(tables, now), now)
    try:
        share.export(paths, shown)
    except OSError as error:
        # A missing font must not cost a forecast. The page keeps the picture of the last run.
        log.warning("could not draw the picture for shared links: %s", error)
    control.export(paths, tables, now, gauges)
    for alarm in alarms:
        log.warning("alarm: %s: %s", alarm.name, alarm.text)
    return Done(shown, alarms, retrained)
