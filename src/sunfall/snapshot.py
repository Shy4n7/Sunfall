"""What the API and the page show. One shape for both, so they can never disagree."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import AwareDatetime, BaseModel, Field

from sunfall import config, nasa, pipeline
from sunfall.donki import load_raw
from sunfall.models import Formula, TravelTime
from sunfall.tables import Tables, as_of

SAID_EDGES = (0.0, 0.10, 0.25, 0.50, 0.75, 0.90, 1.0)


class NasaSays(BaseModel):
    """The first run of NASA's WSA-ENLIL+Cone model for one CME."""

    finished: AwareDatetime
    arrival: AwareDatetime | None = Field(description="missing when it says the CME misses Earth")
    glancing: bool = Field(False, description="only the edge of the CME is expected at Earth")


class Cloud(BaseModel):
    """One CME and its forecast. Angles are in degrees, seen from the Sun, with Earth at 0."""

    id: str
    launch: AwareDatetime
    lat: float
    lon: float = Field(description="positive is west, to the right when looking from Earth")
    half_width: float
    speed: float = Field(description="km/s")
    chance_at_launch: float = Field(ge=0, le=1)
    chance_now: float = Field(ge=0, le=1, description="lower once the CME is overdue")
    expected: AwareDatetime
    earliest: AwareDatetime = Field(description="80% of arrivals fall between these two")
    latest: AwareDatetime
    came: AwareDatetime | None = Field(None, description="replays only: when it reached Earth")
    nasa: NasaSays | None = Field(None, description="missing when NASA has not modelled it alone")


class Snapshot(BaseModel):
    """The state of the forecast at one moment."""

    as_of: AwareDatetime
    checked_at: AwareDatetime = Field(description="when NASA's records were last read")
    data_through: AwareDatetime = Field(description="filing time of the newest record used")
    stale_after_hours: float = config.STALE_AFTER_HOURS
    replay: bool = Field(description="true when this is a past moment, with the outcome added")
    model: str
    arrivals_learned_from: int
    clouds: list[Cloud]
    without_direction: int = Field(description="recent CMEs that could not be forecast")

    @property
    def stale(self) -> bool:
        return (self.as_of - self.checked_at).total_seconds() > self.stale_after_hours * 3600


def _utc(value: Any) -> datetime:
    return pd.Timestamp(value).tz_localize("UTC").to_pydatetime()


def nasa_says(paths: config.Paths, moment: pd.Timestamp) -> dict[str, NasaSays]:
    runs = nasa.first_runs(load_raw([paths.seed, paths.raw], nasa.ENDPOINT), moment)
    return {
        row["cme_id"]: NasaSays(
            finished=_utc(row["finished"]),
            arrival=None if pd.isna(row["arrival"]) else _utc(row["arrival"]),
            glancing=bool(row["glancing"]),
        )
        for row in runs.to_dict("records")
    }


def _clouds(
    table: pd.DataFrame, came: dict[str, pd.Timestamp], says: dict[str, NasaSays] | None = None
) -> list[Cloud]:
    return [
        Cloud(
            id=row["cme_id"],
            launch=_utc(row["launch"]),
            lat=row["lat"],
            lon=row["lon"],
            half_width=row["half_width"],
            speed=row["speed"],
            chance_at_launch=round(row["chance_at_launch"], 4),
            chance_now=round(row["chance_now"], 4),
            expected=_utc(row["expected"]),
            earliest=_utc(row["from"]),
            latest=_utc(row["to"]),
            came=_utc(came[row["cme_id"]]) if row["cme_id"] in came else None,
            nasa=(says or {}).get(row["cme_id"]),
        )
        for row in table.to_dict("records")
    ]


def _without_direction(tables: Tables, moment: pd.Timestamp, days: int) -> int:
    """Recent CMEs with no usable measurement. DONKI ids start with the launch time."""
    ids = set(tables.quarantine["cme_id"]) - set(tables.measurements["cme_id"])
    launched = pd.to_datetime(pd.Series(sorted(ids), dtype=str).str[:19], errors="coerce")
    return int(((launched >= moment - pd.Timedelta(days=days)) & (launched <= moment)).sum())


def _through(tables: Tables, moment: pd.Timestamp) -> datetime:
    filed = tables.measurements["measured_at"]
    return _utc(filed[filed <= moment].max())


def now(paths: config.Paths, moment: pd.Timestamp, days: int = config.FORECAST_DAYS) -> Snapshot:
    """The live model's forecast."""
    tables = Tables.load(paths.clean)
    model = pipeline.live_version(paths)
    table = pipeline.forecast(as_of(tables, moment), model.arrival, model.travel, moment, days)
    return Snapshot(
        as_of=_utc(moment),
        checked_at=_utc(pipeline.checked_at(paths)),
        data_through=_through(tables, moment),
        replay=False,
        model=model.name,
        arrivals_learned_from=model.manifest["arrivals"],
        clouds=_clouds(table, {}, nasa_says(paths, moment)),
        without_direction=_without_direction(tables, moment, days),
    )


def replay(paths: config.Paths, moment: pd.Timestamp, days: int = config.FORECAST_DAYS) -> Snapshot:
    """A past moment. The formula is trained again on only what was known then."""
    tables = Tables.load(paths.clean)
    known = as_of(tables, moment)
    table = pipeline.forecast(known, Formula().fit(known), TravelTime().fit(known), moment, days)
    came = dict(zip(tables.arrivals["cme_id"], tables.arrivals["arrival"], strict=True))
    return Snapshot(
        as_of=_utc(moment),
        checked_at=_utc(moment),
        data_through=_through(tables, moment),
        replay=True,
        model="formula, trained up to this moment",
        arrivals_learned_from=int((known["arrived"] == 1).sum()),
        clouds=_clouds(table, came),
        without_direction=_without_direction(tables, moment, days),
    )


class SaidAndCame(BaseModel):
    """CMEs given a chance in one range, and the share that really came."""

    low: float
    high: float
    cmes: int
    said: float
    came: float


class Scores(BaseModel):
    """How the live kind of model did on the past, walking forward without peeking."""

    first: AwareDatetime
    last: AwareDatetime
    cmes: int
    arrivals: int
    right: float
    right_if_always_no: float
    close_calls: int
    close_calls_right: float
    hours_off: float
    window_holds: float | None
    said_and_came: list[SaidAndCame]
    on_nasas_list: Scores | None = Field(
        None, description="the same formula on every CME NASA lists, as in the live forecast"
    )


def said_and_came(chance: pd.Series, arrived: pd.Series) -> list[SaidAndCame]:
    group = pd.cut(chance, list(SAID_EDGES), labels=False, include_lowest=True)
    return [
        SaidAndCame(
            low=SAID_EDGES[i],
            high=SAID_EDGES[i + 1],
            cmes=len(part),
            said=round(float(part.mean()), 4),
            came=round(float(arrived.loc[part.index].mean()), 4),
        )
        for i, part in chance.groupby(group)
    ]


def read_nasa_list_test(paths: config.Paths) -> Scores | None:
    if not paths.nasa_list_test.exists():
        return None
    return Scores.model_validate_json(paths.nasa_list_test.read_text(encoding="utf-8"))


def scores(paths: config.Paths) -> Scores:
    result = json.loads((paths.reports / "evaluation.json").read_text())
    frame = pd.read_parquet(paths.reports / "backtest.parquet")
    kind = pipeline.live_version(paths).manifest["kind"]
    every, close = (result["models"][kind][part] for part in ("all", "close_calls"))
    return Scores(
        first=_utc(result["from"]),
        last=_utc(result["to"]),
        cmes=every["n"],
        arrivals=every["arrived"],
        right=round(every["right"], 4),
        right_if_always_no=round(1 - every["arrived"] / every["n"], 4),
        close_calls=close["n"],
        close_calls_right=round(close["right"], 4),
        hours_off=round(result["travel"]["mean_error"], 1),
        window_holds=round(result["travel"]["inside_80_percent_window"], 4),
        said_and_came=said_and_came(frame[kind], frame["arrived"]),
        on_nasas_list=read_nasa_list_test(paths),
    )


class Shape(BaseModel):
    lat: float
    lon: float
    half_width: float
    speed: float


def sample(known: pd.DataFrame, size: int = 200) -> list[Shape]:
    """Real past CMEs to test the API with, always the same ones."""
    rows = known.dropna(subset=["arrived"]).sample(size, random_state=0)
    columns = list(Shape.model_fields)
    return [Shape.model_validate(row) for row in rows[columns].to_dict("records")]


def export(paths: config.Paths, moment: pd.Timestamp) -> list[Path]:
    """Write the files the page reads, so it can be hosted anywhere without a server."""
    folder = paths.site / "data"
    folder.mkdir(parents=True, exist_ok=True)
    parts: dict[str, BaseModel] = {"now": now(paths, moment), "scores": scores(paths)}
    for name, past in config.REPLAYS.items():
        parts[name] = replay(paths, pd.Timestamp(past))
    written = []
    clouds = sample(as_of(Tables.load(paths.clean), moment))
    text = "[\n" + ",\n".join(c.model_dump_json() for c in clouds) + "\n]\n"
    (folder / "sample.json").write_text(text, encoding="utf-8")
    for name, part in parts.items():
        path = folder / f"{name}.json"
        temporary = path.with_suffix(".part")
        temporary.write_text(part.model_dump_json(indent=1) + "\n", encoding="utf-8")
        temporary.replace(path)
        written.append(path)
    return written
