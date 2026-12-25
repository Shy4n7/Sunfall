"""Every number a person may want to change, in one place."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class Paths:
    """Where things live. `state` holds everything the program writes."""

    root: Path = field(default_factory=lambda: Path(os.environ.get("SUNFALL_HOME", ".")))

    @property
    def history(self) -> Path:
        return self.root / "data" / "history" / "cmes_2010_2026.csv.gz"

    @property
    def seed(self) -> Path:
        return self.root / "data" / "seed"

    @property
    def nasa_list_test(self) -> Path:
        return self.root / "data" / "nasa_list_test.json"

    @property
    def state(self) -> Path:
        return self.root / "var"

    @property
    def raw(self) -> Path:
        return self.state / "raw"

    @property
    def clean(self) -> Path:
        return self.state / "clean"

    @property
    def models(self) -> Path:
        return self.state / "models"

    @property
    def reports(self) -> Path:
        return self.state / "reports"

    @property
    def log(self) -> Path:
        return self.state / "forecasts"

    @property
    def nasa_log(self) -> Path:
        return self.state / "nasa"

    @property
    def alarms(self) -> Path:
        return self.state / "alarms.json"

    @property
    def runs(self) -> Path:
        return self.state / "runs.jsonl"

    @property
    def traffic(self) -> Path:
        return self.state / "api" / "traffic.sqlite"

    @property
    def last_read(self) -> Path:
        return self.state / "last_read.json"

    @property
    def site(self) -> Path:
        return self.root / "site"


# A CME that has not been linked to an arrival after this many days counts as a miss.
# The slowest trip in the history took 6.8 days, and nine in ten arrivals are filed within
# about 9 days of launch. A later filing still corrects the label in the next build.
LABEL_MATURITY_DAYS = 14.0

# History rows carry no filing times, so these cautious delays are assumed.
HISTORY_MEASURED_AFTER_HOURS = 24.0
HISTORY_ARRIVAL_FILED_AFTER_HOURS = 48.0

# DONKI rows replace the history from this launch date on.
HISTORY_ENDS = "2026-07-31"

# Physical limits. Rows outside them are quarantined, never silently dropped.
SPEED_RANGE = (50.0, 4500.0)
HALF_WIDTH_RANGE = (1.0, 90.0)

# Close calls are where forecasts fail, so they are always scored on their own.
CLOSE_CALL = (0.25, 0.75)

# One solar rotation. Bootstraps resample whole blocks because CMEs come in clusters.
BLOCK_DAYS = 27

# CMEs older than this are left out of a forecast. The slowest known trip took 6.8 days.
FORECAST_DAYS = 7

# The schedule in .github/workflows/forecast.yml: minute 77 of the day (01:17 UTC), then every 8 h.
RUN_EVERY_HOURS = 8
RUN_MINUTE = 77

# A forecast that has not changed is written to the live record again only after this long.
LOG_AGAIN_AFTER_HOURS = 6.0

# The feed is read three times a day. After this long without success, the forecast counts as old.
STALE_AFTER_HOURS = 24.0

# The feed answers but holds nothing new. The longest such spell since July 2026 was 5 days.
SILENT_AFTER_DAYS = 7.0

# A new version is trained this often. If the gate keeps refusing, someone should look.
RETRAIN_AFTER_DAYS = 7.0
MODEL_OLD_AFTER_DAYS = 28.0

# Past moments shown on the page: one it got right and one it got wrong. Times are UTC.
REPLAYS = {
    "2024-05-10": "2024-05-10T12:00",  # hours before the strongest storm in 20 years
    "2022-05-27": "2022-05-27T00:00",  # the most confident false alarm of the backtest
}
