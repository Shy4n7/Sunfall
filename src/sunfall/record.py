"""The live record: every forecast is written down before its outcome is known."""

from __future__ import annotations

from collections.abc import Hashable
from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd
from pydantic import AwareDatetime, BaseModel, Field

from sunfall import config, nasa
from sunfall.snapshot import Snapshot


class Line(BaseModel):
    """One forecast for one CME, as it was given."""

    made_at: AwareDatetime
    model: str
    id: str
    launch: AwareDatetime
    chance: float
    expected: AwareDatetime
    earliest: AwareDatetime
    latest: AwareDatetime


class LiveRecord(BaseModel):
    """How the forecasts given so far turned out. Only the first one for each CME counts."""

    since: AwareDatetime
    forecast: int = Field(description="CMEs launched since then and forecast")
    waiting: int = Field(description="outcome not known yet")
    settled: int
    came: int
    expected_to_come: float = Field(description="sum of the chances given to the settled ones")
    hours_off: float | None = Field(None, description="average error of the arrival times")
    too_late: int = Field(0, description="had already arrived when first forecast")
    unannounced: int = Field(0, description="arrived without ever being forecast")


class Answer(BaseModel):
    """One CME: what was said about it first, by both sides, and what happened."""

    id: str
    launch: AwareDatetime
    made_at: AwareDatetime
    chance: float
    expected: AwareDatetime
    nasa: str | None = Field(None, description="comes, grazes or misses; missing if not modelled")
    nasa_arrival: AwareDatetime | None = None
    settled: bool
    came: AwareDatetime | None = None
    too_late: bool = Field(False, description="it had already arrived when first forecast")


class Answers(BaseModel):
    """Every forecast of the live record beside its outcome, newest first."""

    as_of: AwareDatetime
    since: AwareDatetime
    miss_after_days: float = config.LABEL_MATURITY_DAYS
    clouds: list[Answer]


def _worth_writing(line: Line, last: dict[Hashable, Any] | None) -> bool:
    if last is None or line.model != last["model"]:
        return True
    if pd.Timestamp(line.expected).tz_localize(None) != last["expected"]:
        return True
    age = pd.Timestamp(line.made_at).tz_localize(None) - last["made_at"]
    return bool(age >= pd.Timedelta(hours=config.LOG_AGAIN_AFTER_HOURS))


def write(folder: Path, shown: Snapshot) -> Path:
    """Add the forecasts to this month's file. Earlier lines are never touched.

    A forecast is new when the CME, its measurement or the model is. An unchanged one, whose chance
    only sinks a little as time passes, is written again after `LOG_AGAIN_AFTER_HOURS`.
    """
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{shown.as_of:%Y-%m}.jsonl"
    last = {row["id"]: row for row in read(folder).to_dict("records")}
    lines = [
        Line(
            made_at=shown.as_of,
            model=shown.model,
            id=c.id,
            launch=c.launch,
            chance=c.chance_now,
            expected=c.expected,
            earliest=c.earliest,
            latest=c.latest,
        )
        for c in shown.clouds
    ]
    lines = [line for line in lines if _worth_writing(line, last.get(line.id))]
    with path.open("a", encoding="utf-8") as out:
        out.writelines(f"{line.model_dump_json()}\n" for line in lines)
    return path


def read(folder: Path) -> pd.DataFrame:
    """Every forecast ever given, oldest first. Times are UTC without a zone, as in the tables."""
    rows = [
        Line.model_validate_json(line).model_dump()
        for path in sorted(folder.glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    table = pd.DataFrame(rows, columns=list(Line.model_fields))
    for name in ("made_at", "launch", "expected", "earliest", "latest"):
        table[name] = pd.to_datetime(table[name], utc=True).dt.tz_localize(None)
    return table.sort_values("made_at", kind="stable", ignore_index=True)


def outcomes(log: pd.DataFrame, known: pd.DataFrame) -> pd.DataFrame:
    """The first forecast of each CME launched since the log began, with its outcome if known.

    CMEs already on their way when the log began are left out: they had a head start.
    """
    first = log.drop_duplicates("id", keep="first")
    first = first[first["launch"] >= log["made_at"].min()]
    truth = known[["cme_id", "arrived", "arrival"]].rename(columns={"cme_id": "id"})
    joined = first.merge(truth, on="id", how="left")
    joined["error"] = (joined["arrival"] - joined["expected"]).dt.total_seconds() / 3600
    # A forecast given after the arrival says nothing about timing.
    joined.loc[joined["arrival"] <= joined["made_at"], "error"] = float("nan")
    return joined


def duel(paths: config.Paths, known: pd.DataFrame) -> nasa.Duel | None:
    ours, theirs = read(paths.log), nasa.read(paths.nasa_log)
    return None if ours.empty or theirs.empty else nasa.compare(ours, theirs, known)


def _utc(value: Any) -> datetime:
    return pd.Timestamp(value).tz_localize("UTC").to_pydatetime()


def _utc_or_none(value: Any) -> datetime | None:
    return None if pd.isna(value) else _utc(value)


def _nasa_said(row: dict[Hashable, Any]) -> str | None:
    if pd.isna(row["finished"]):
        return None
    if pd.isna(row["nasa_arrival"]):
        return "misses"
    return "grazes" if row["glancing"] is True else "comes"


def answers(
    log: pd.DataFrame, theirs: pd.DataFrame, known: pd.DataFrame, moment: pd.Timestamp
) -> Answers:
    said = theirs[["id", "finished", "arrival", "glancing"]].rename(
        columns={"arrival": "nasa_arrival"}
    )
    table = outcomes(log, known).merge(said, on="id", how="left")
    clouds = [
        Answer(
            id=row["id"],
            launch=_utc(row["launch"]),
            made_at=_utc(row["made_at"]),
            chance=round(row["chance"], 4),
            expected=_utc(row["expected"]),
            nasa=_nasa_said(row),
            nasa_arrival=_utc_or_none(row["nasa_arrival"]),
            settled=pd.notna(row["arrived"]),
            came=_utc_or_none(row["arrival"]),
            too_late=bool(row["arrival"] <= row["made_at"]),
        )
        for row in table.sort_values("launch", ascending=False).to_dict("records")
    ]
    return Answers(as_of=_utc(moment), since=_utc(log["made_at"].min()), clouds=clouds)


def export(paths: config.Paths, known: pd.DataFrame, moment: pd.Timestamp) -> Path:
    path = paths.site / "data" / "record.json"
    path.write_text(summary(read(paths.log), known).model_dump_json(indent=1) + "\n")
    every = answers(read(paths.log), nasa.read(paths.nasa_log), known, moment)
    (path.parent / "answers.json").write_text(every.model_dump_json(indent=1) + "\n")
    if against := duel(paths, known):
        (path.parent / "nasa.json").write_text(against.model_dump_json(indent=1) + "\n")
    return path


def summary(log: pd.DataFrame, known: pd.DataFrame) -> LiveRecord:
    since = log["made_at"].min()
    joined = outcomes(log, known)
    settled = joined.dropna(subset=["arrived"])
    arrived = known[known["arrival"].notna() & (known["launch"] >= since)]
    errors = settled["error"].dropna().abs()
    return LiveRecord(
        since=since.tz_localize("UTC").to_pydatetime(),
        forecast=len(joined),
        waiting=int(joined["arrived"].isna().sum()),
        settled=len(settled),
        came=int(settled["arrived"].sum()),
        expected_to_come=round(float(settled["chance"].sum()), 1),
        hours_off=round(float(errors.mean()), 1) if len(errors) else None,
        too_late=int((joined["arrival"] <= joined["made_at"]).sum()),
        unannounced=int((~arrived["cme_id"].isin(log["id"])).sum()),
    )
