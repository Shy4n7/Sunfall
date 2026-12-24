"""NASA's own model runs, logged and scored beside ours. The rules are in docs/nasa.md."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from pydantic import AwareDatetime, BaseModel, Field

from sunfall import config

ENDPOINT = "WSAEnlilSimulations"

# How often NASA's yes and no came true, 2020 to July 2026. Fixed before the comparison began.
YES_CAME = 0.49
NO_CAME = 0.01
ARRIVALS_NEEDED = 30

COLUMNS = ["cme_id", "finished", "arrival", "glancing"]


def _utc(text: str | None) -> Any:
    return pd.Timestamp(text.replace("Z", "")) if text else pd.NaT


def first_runs(runs: list[dict[str, Any]], moment: pd.Timestamp) -> pd.DataFrame:
    """The first run of each CME that was modelled alone, among those finished by `moment`.

    `arrival` is missing when the run says the CME misses Earth. `glancing` means that only its
    edge is expected here: since 2010 those came 37% of the time, against 70% for direct hits.
    """
    rows = []
    for run in runs:
        ids = [c.get("CMEID") or c.get("cmeid") for c in run.get("cmeInputs") or []]
        finished = _utc(run.get("modelCompletionTime"))
        if len(ids) == 1 and ids[0] and pd.notna(finished) and finished <= moment:
            arrival = _utc(run.get("estimatedShockArrivalTime"))
            glancing = pd.notna(arrival) and bool(run.get("isEarthGB"))
            rows.append((ids[0], finished, arrival, glancing))
    table = pd.DataFrame(rows, columns=COLUMNS)
    for name in ("finished", "arrival"):
        table[name] = pd.to_datetime(table[name]).astype("datetime64[ns]")
    first = table.sort_values("finished", kind="stable").drop_duplicates("cme_id", keep="first")
    return first.reset_index(drop=True)


class Line(BaseModel):
    """What NASA's model said about one CME, as it stood when we first saw it."""

    seen_at: AwareDatetime
    id: str
    finished: AwareDatetime
    arrival: AwareDatetime | None
    glancing: bool | None = Field(None, description="missing on the first lines of the log")


def _aware(value: Any) -> Any:
    return None if pd.isna(value) else pd.Timestamp(value).tz_localize("UTC").to_pydatetime()


def read(folder: Path) -> pd.DataFrame:
    rows = [
        Line.model_validate_json(line).model_dump()
        for path in sorted(folder.glob("*.jsonl"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]
    table = pd.DataFrame(rows, columns=list(Line.model_fields))
    for name in ("seen_at", "finished", "arrival"):
        table[name] = pd.to_datetime(table[name], utc=True).dt.tz_localize(None)
    return table


def write(folder: Path, runs: pd.DataFrame, moment: pd.Timestamp) -> int:
    """Add the CMEs not written down before. Earlier lines are never touched."""
    folder.mkdir(parents=True, exist_ok=True)
    new = runs[~runs["cme_id"].isin(read(folder)["id"])]
    with (folder / f"{moment:%Y-%m}.jsonl").open("a", encoding="utf-8") as out:
        for row in new.to_dict("records"):
            line = Line(
                seen_at=_aware(moment),
                id=row["cme_id"],
                finished=_aware(row["finished"]),
                arrival=_aware(row["arrival"]),
                glancing=bool(row["glancing"]),
            )
            out.write(line.model_dump_json() + "\n")
    return len(new)


class Side(BaseModel):
    warned: int = Field(description="said it would come (Sunfall: a chance of 50% or more)")
    warned_and_came: int
    brier: float | None = Field(
        default=None, description="lower is better; only once enough arrived"
    )
    hours_off: float | None = None
    ready_after_hours: float | None = Field(default=None, description="median time from launch")


class Duel(BaseModel):
    """Both forecasts for the same new CMEs, each written down before the outcome."""

    since: AwareDatetime
    both: int = Field(description="CMEs with a forecast from each side")
    settled: int
    came: int
    arrivals_needed: int = ARRIVALS_NEEDED
    sunfall: Side
    nasa: Side
    brier_change: float | None = Field(
        default=None, description="Sunfall minus NASA; below zero is ours"
    )
    brier_low: float | None = None
    brier_high: float | None = None

    @property
    def decided(self) -> bool:
        return self.came >= self.arrivals_needed


def _error(expected: pd.Series, table: pd.DataFrame, made: pd.Series) -> pd.Series:
    """Absolute hours off, only where the forecast was made before the arrival."""
    hours = (table["came_at"] - expected).dt.total_seconds().abs() / 3600
    return hours.where(made < table["came_at"])


def _block_range(gain: np.ndarray, launch: pd.Series, rounds: int = 2000) -> tuple[float, float]:
    days = (launch - pd.Timestamp("2010-01-01")).dt.days
    _, block = np.unique(days // config.BLOCK_DAYS, return_inverse=True)
    totals, sizes = np.bincount(block, weights=gain), np.bincount(block)
    picks = np.random.default_rng(0).integers(0, len(sizes), (rounds, len(sizes)))
    draws = totals[picks].sum(axis=1) / sizes[picks].sum(axis=1)
    low, high = np.quantile(draws, [0.025, 0.975])
    return round(float(low), 4), round(float(high), 4)


def compare(ours: pd.DataFrame, theirs: pd.DataFrame, known: pd.DataFrame) -> Duel:
    """`ours` and `theirs` are the two logs, `known` the clean table with outcomes."""
    since = max(ours["made_at"].min(), theirs["seen_at"].min())
    first = ours.drop_duplicates("id", keep="first")
    table = first[first["launch"] >= since].merge(
        theirs[["id", "finished", "arrival"]].rename(columns={"arrival": "nasa_arrival"}), on="id"
    )
    truth = known[["cme_id", "arrived", "arrival"]].rename(
        columns={"cme_id": "id", "arrival": "came_at"}
    )
    table = table.merge(truth, on="id", how="left")
    done = table.dropna(subset=["arrived"]).reset_index(drop=True)
    came = done["arrived"].to_numpy(float)
    yes = {"ours": done["chance"] >= 0.5, "nasa": done["nasa_arrival"].notna()}

    def side(who: str, ready: pd.Series) -> Side:
        hours = (ready - table["launch"]).dt.total_seconds() / 3600
        return Side(
            warned=int(yes[who].sum()),
            warned_and_came=int((yes[who] & (came == 1)).sum()),
            ready_after_hours=round(float(hours.median()), 1) if len(table) else None,
        )

    duel = Duel(
        since=_aware(since),
        both=len(table),
        settled=len(done),
        came=int(came.sum()),
        sunfall=side("ours", table["made_at"]),
        nasa=side("nasa", table["finished"]),
    )
    if not duel.decided:
        return duel
    nasa_chance = np.where(yes["nasa"], YES_CAME, NO_CAME)
    ours_miss, nasa_miss = (done["chance"].to_numpy() - came) ** 2, (nasa_chance - came) ** 2
    duel.sunfall.brier = round(float(ours_miss.mean()), 4)
    duel.nasa.brier = round(float(nasa_miss.mean()), 4)
    duel.brier_change = round(float((ours_miss - nasa_miss).mean()), 4)
    duel.brier_low, duel.brier_high = _block_range(ours_miss - nasa_miss, done["launch"])
    errors = pd.DataFrame(
        {
            "ours": _error(done["expected"], done, done["made_at"]),
            "nasa": _error(done["nasa_arrival"], done, done["finished"]),
        }
    ).dropna()
    if len(errors):
        duel.sunfall.hours_off = round(float(errors["ours"].mean()), 1)
        duel.nasa.hours_off = round(float(errors["nasa"].mean()), 1)
    return duel
