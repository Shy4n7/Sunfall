"""Tries every alarm on the past, first as it was, then with faults planted on purpose.

Usage: python scripts/try_alarms.py   (after `earthfall build` and `earthfall evaluate`)
Prints the numbers in docs/alarms.md.
"""

from collections.abc import Callable

import pandas as pd

from earthfall import monitor
from earthfall.config import LABEL_MATURITY_DAYS, Paths
from earthfall.evaluate import walk_forward
from earthfall.models import Formula
from earthfall.tables import Tables

FAULT_BEGINS = [f"{year}-{month:02d}-01" for year in range(2014, 2026) for month in (1, 7)]
WEEKS_WATCHED = 26

FAULTS: dict[str, Callable[[pd.DataFrame], pd.DataFrame]] = {
    "full width sent instead of half": lambda t: t.assign(half_width=t["half_width"] * 2),
    "speed in miles per second": lambda t: t.assign(speed=t["speed"] * 0.621),
    "every cloud aimed at Earth": lambda t: t.assign(lat=0.0, lon=0.0),
    "longitudes shifted by 30 degrees": lambda t: t.assign(lon=(t["lon"] + 210) % 360 - 180),
}


def ring(frame: pd.DataFrame, measurements: pd.DataFrame, now: pd.Timestamp) -> set[str]:
    settled = frame[frame["launch"] + pd.Timedelta(days=LABEL_MATURITY_DAYS) <= now]
    recent = settled[settled["launch"] >= now - pd.Timedelta(days=monitor.HONEST_DAYS)]
    found = [
        *monitor.honest(recent),
        *monitor.timing(settled["error"]),
        *monitor.shape(measurements, now),
    ]
    return {alarm.name for alarm in found}


def with_chances(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.assign(chance=frame["formula"], error=frame["travel_hours"] - frame["travel"])
    return frame.sort_values("launch")


def main() -> None:
    tables = Tables.load(Paths().clean)
    history = tables.measurements[tables.measurements["source"] == "catalogue"]
    frame = with_chances(walk_forward(tables, {"formula": Formula}, "2013-01-01", "2026-10-01"))

    weeks = pd.date_range("2014-01-06", "2026-07-27", freq="7D")
    rang = [ring(frame, history, week) for week in weeks]
    print(f"As it was, {len(weeks)} weekly checks")
    for name in sorted(set().union(*rang)):
        on = pd.Series([name in names for names in rang], index=weeks)
        starts = on & ~on.shift(fill_value=False)
        when = ", ".join(f"{week:%Y-%m}" for week in weeks[starts.to_numpy()])
        print(f"  {name}: {on.sum()} weeks, {starts.sum()} times ({when})")

    print(f"\nWith a fault planted at {len(FAULT_BEGINS)} dates, rang within {WEEKS_WATCHED} weeks")
    for fault, break_ in FAULTS.items():
        waits, by = [], []
        for text in FAULT_BEGINS:
            begin = pd.Timestamp(text)
            broken = history.copy()
            after = broken["launch"] >= begin
            broken.loc[after] = break_(broken[after])
            end = begin + pd.Timedelta(weeks=WEEKS_WATCHED + 1)
            both = Tables(broken, tables.arrivals, tables.quarantine)
            seen = walk_forward(both, {"formula": Formula}, text, str(end), every="26W")
            joined = pd.concat([frame[frame["launch"] < begin], with_chances(seen)])
            for week in range(1, WEEKS_WATCHED + 1):
                now = begin + pd.Timedelta(weeks=week)
                new = ring(joined, broken, now) - ring(frame, history, now)
                if new:
                    waits.append(week)
                    by.extend(new)
                    break
        middle = f"{pd.Series(waits).median():.0f} weeks" if waits else "never"
        counts = pd.Series(by, dtype=str).value_counts().to_dict()
        print(f"  {fault}: {len(waits)} of {len(FAULT_BEGINS)}, middle wait {middle}, {counts}")


if __name__ == "__main__":
    main()
