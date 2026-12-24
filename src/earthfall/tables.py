"""Clean tables with a filing time on every fact, so the past can be replayed honestly."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from earthfall import config

MEASUREMENTS = ["cme_id", "launch", "lat", "lon", "half_width", "speed", "measured_at", "source"]
NOT_MEASURED = "not measured"
MAX_BROKEN = 0.02
ARRIVALS = ["cme_id", "arrival", "filed_at", "source"]


class Measurement(BaseModel):
    """One measurement of one CME. Anything outside these limits is quarantined."""

    model_config = ConfigDict(extra="forbid")

    cme_id: str = Field(min_length=5)
    launch: datetime
    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    half_width: float = Field(ge=config.HALF_WIDTH_RANGE[0], le=config.HALF_WIDTH_RANGE[1])
    speed: float = Field(ge=config.SPEED_RANGE[0], le=config.SPEED_RANGE[1])
    measured_at: datetime
    source: str


@dataclass(frozen=True)
class Tables:
    measurements: pd.DataFrame
    arrivals: pd.DataFrame
    quarantine: pd.DataFrame

    def save(self, folder: Path) -> None:
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("measurements", "arrivals", "quarantine"):
            part = folder / f"{name}.part"
            getattr(self, name).to_parquet(part, index=False)
            part.replace(folder / f"{name}.parquet")

    @classmethod
    def load(cls, folder: Path) -> Tables:
        names = ("measurements", "arrivals", "quarantine")
        return cls(*(pd.read_parquet(folder / f"{name}.parquet") for name in names))


def _table(rows: list[dict[str, Any]], columns: list[str]) -> pd.DataFrame:
    """A table whose time columns are times even when it has no rows."""
    table = pd.DataFrame(rows, columns=columns)
    for name in table.columns.intersection(["launch", "measured_at", "arrival", "filed_at"]):
        table[name] = pd.to_datetime(table[name]).astype("datetime64[ns]")
    return table


def _utc(text: str | None) -> pd.Timestamp | None:
    """DONKI writes UTC as '2026-09-06T17:38Z'. Tables hold UTC without a zone."""
    if not text:
        return None
    return pd.Timestamp(text.replace("Z", ""))


def _check(rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    good, bad = [], []
    for row in rows:
        gaps = [k for k in ("lat", "lon", "half_width", "speed") if pd.isna(row.get(k))]
        if gaps:
            # Normal: many CMEs never get a direction. They cannot be forecast.
            reason = f"{NOT_MEASURED}: {', '.join(gaps)}"
            bad.append({"cme_id": str(row.get("cme_id")), "reason": reason, "row": repr(row)})
            continue
        try:
            Measurement.model_validate(row)
        except ValidationError as error:
            first = error.errors()[0]
            reason = f"{'.'.join(map(str, first['loc']))}: {first['msg']}"
            bad.append({"cme_id": str(row.get("cme_id")), "reason": reason, "row": repr(row)})
        else:
            good.append(row)
    return good, bad


def from_donki(cmes: list[dict[str, Any]], shocks: list[dict[str, Any]]) -> Tables:
    """Every version of every measurement, and every shock at Earth linked to a CME."""
    rows = []
    for cme in cmes:
        for look in cme.get("cmeAnalyses") or []:
            # "SH" is the shock ahead of the CME. The history mostly uses the CME itself ("LE").
            if look.get("isMostAccurate") is False or look.get("featureCode") == "SH":
                continue
            rows.append(
                {
                    "cme_id": cme.get("activityID"),
                    "launch": _utc(cme.get("startTime")),
                    "lat": look.get("latitude"),
                    "lon": look.get("longitude"),
                    "half_width": look.get("halfAngle"),
                    "speed": look.get("speed"),
                    "measured_at": _utc(look.get("submissionTime") or cme.get("submissionTime")),
                    "source": "donki",
                }
            )
    good, bad = _check(rows)
    links = []
    for shock in shocks:
        if shock.get("location") != "Earth":
            continue
        for event in shock.get("linkedEvents") or []:
            if "-CME-" in event.get("activityID", ""):
                links.append(
                    {
                        "cme_id": event["activityID"],
                        "arrival": _utc(shock.get("eventTime")),
                        "filed_at": _utc(shock.get("submissionTime") or shock.get("eventTime")),
                        "source": "donki",
                    }
                )
    measurements = _table(good, MEASUREMENTS).drop_duplicates(
        ["cme_id", "measured_at", "lat", "lon", "half_width", "speed"], keep="last"
    )
    # A shock record is filed again when it is edited. The first filing is when it was known.
    arrivals = (
        _table(links, ARRIVALS).sort_values("filed_at").drop_duplicates("cme_id", keep="first")
    )
    return Tables(measurements, arrivals, pd.DataFrame(bad, columns=["cme_id", "reason", "row"]))


def from_history(path: Path) -> Tables:
    """The published catalogue. It has no filing times, so cautious delays are assumed."""
    table = pd.read_csv(path, parse_dates=["launch", "arrival"])
    rows = table[["cme_id", "launch", "lat", "lon", "half_width", "speed"]].copy()
    rows["measured_at"] = rows["launch"] + pd.Timedelta(hours=config.HISTORY_MEASURED_AFTER_HOURS)
    rows["source"] = "catalogue"
    good, bad = _check(rows.to_dict("records"))  # type: ignore[arg-type]
    hits = table.dropna(subset=["arrival"])
    delay = pd.Timedelta(hours=config.HISTORY_ARRIVAL_FILED_AFTER_HOURS)
    arrivals = pd.DataFrame(
        {
            "cme_id": hits["cme_id"],
            "arrival": hits["arrival"],
            "filed_at": hits["arrival"] + delay,
            "source": "catalogue",
        }
    )
    return Tables(
        _table(good, MEASUREMENTS),
        arrivals[ARRIVALS],
        pd.DataFrame(bad, columns=["cme_id", "reason", "row"]),
    )


def join(history: Tables, live: Tables, history_ends: str = config.HISTORY_ENDS) -> Tables:
    """History up to a fixed launch date, live records after it. No CME is counted twice."""
    cut = pd.Timestamp(history_ends)
    old = history.measurements[history.measurements["launch"] < cut]
    new = live.measurements[live.measurements["launch"] >= cut]
    old_hits = history.arrivals[history.arrivals["cme_id"].isin(old["cme_id"])]
    new_hits = live.arrivals[live.arrivals["cme_id"].isin(new["cme_id"])]
    return Tables(
        pd.concat([old, new], ignore_index=True).sort_values("launch", ignore_index=True),
        pd.concat([old_hits, new_hits], ignore_index=True).sort_values(
            "arrival", ignore_index=True
        ),
        pd.concat([history.quarantine, live.quarantine], ignore_index=True),
    )


def as_of(tables: Tables, moment: pd.Timestamp) -> pd.DataFrame:
    """What was known at `moment`: latest measurement of each CME, and its label if settled.

    `arrived` is 1 once an arrival is filed, 0 once enough days passed without one,
    and missing while the CME may still be on its way.
    """
    seen = tables.measurements[tables.measurements["measured_at"] <= moment]
    latest = seen.sort_values("measured_at", kind="stable").drop_duplicates("cme_id", keep="last")
    filed = tables.arrivals[tables.arrivals["filed_at"] <= moment]
    known = latest.merge(filed[["cme_id", "arrival"]], on="cme_id", how="left")
    mature = known["launch"] + pd.Timedelta(days=config.LABEL_MATURITY_DAYS) <= moment
    label = np.where(known["arrival"].notna(), 1.0, np.where(mature, 0.0, np.nan))
    known["arrived"] = label
    known["travel_hours"] = (known["arrival"] - known["launch"]).dt.total_seconds() / 3600.0
    return known.sort_values(["launch", "cme_id"], ignore_index=True)


def broken_share(tables: Tables) -> float:
    broken = int((~tables.quarantine["reason"].str.startswith(NOT_MEASURED)).sum())
    return broken / max(1, len(tables.measurements) + broken)


def health(tables: Tables, moment: pd.Timestamp) -> list[str]:
    """Problems that should stop a training run. An empty list means healthy."""
    problems = []
    now = as_of(tables, moment)
    if (broken := broken_share(tables)) > MAX_BROKEN:
        problems.append(f"{broken:.1%} of the rows are broken (limit {MAX_BROKEN:.0%})")
    if now["cme_id"].duplicated().any():
        problems.append("a CME appears twice")
    settled = now.dropna(subset=["arrived"])
    if len(settled) < 500:
        problems.append(f"only {len(settled)} settled CMEs (need 500)")
    elif not 0.03 <= settled["arrived"].mean() <= 0.40:
        problems.append(f"arrival share {settled['arrived'].mean():.1%} is outside 3% to 40%")
    if (settled["travel_hours"].dropna() <= 0).any():
        problems.append("an arrival comes before its launch")
    return problems
