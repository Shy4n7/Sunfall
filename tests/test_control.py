import json
import re

import pandas as pd
import pytest

from sunfall import config, control, daily, monitor, pipeline
from sunfall.registry import Registry

from .conftest import ROOT

NOW = pd.Timestamp("2026-12-24T18:00")


@pytest.fixture
def ready(home):
    pipeline.build(home)
    pipeline.write_report(home, pipeline.backtest(home, start="2024-01-01"))
    Registry(home.models).promote(pipeline.train(home, "formula", NOW), "test")
    return home


def test_drills_show_what_is_caught_and_what_is_not(ready):
    room = control.build(ready, pipeline.build(ready), NOW, daily.gauges)
    assert not [g.name for g in room.gauges if g.ringing]
    rang = {d.id: [g.name for g in d.gauges if g.ringing] for d in room.drills}
    assert rang["feed"] == ["feed down"]
    assert "unusual widths" in rang["widths"]
    assert "unusual longitudes" in rang["aimed"]
    assert rang["turned"] == []  # the known blind spot, shown and not hidden
    assert room.versions[0].live


def test_a_drill_leaves_the_real_tables_alone(ready):
    tables = pipeline.build(ready)
    before = tables.measurements.copy()
    control.drills(ready, tables, NOW, daily.gauges)
    pd.testing.assert_frame_equal(tables.measurements, before)


def test_the_gauges_and_the_alarms_never_disagree(ready):
    tables = pipeline.build(ready)
    late = daily.gauges(ready, tables, NOW + pd.Timedelta(hours=40), NOW)
    assert [a.name for a in monitor.rings(late)] == ["feed down"]


def test_runs_are_read_back_newest_first(ready):
    def run(hour):
        at = pd.Timestamp(f"2026-12-24T{hour:02d}:00", tz="UTC").to_pydatetime()
        return control.Run(at=at, trigger="schedule", clouds=3, best=0.2, model="v0001")

    for hour in (7, 13):
        control.write_run(ready.runs, run(hour))
    assert [r.at.hour for r in control.read_runs(ready)] == [13, 7]


def test_the_page_knows_the_real_schedule():
    """The dial marks missed runs, so its hours must be the ones GitHub uses."""
    text = (ROOT / ".github" / "workflows" / "forecast.yml").read_text()
    minute, hours = re.search(r'cron: "(\d+) ([\d,]+) \* \* \*"', text).groups()
    first = config.RUN_MINUTE // 60
    assert int(minute) == config.RUN_MINUTE % 60
    assert [int(h) for h in hours.split(",")] == list(range(first, 24, config.RUN_EVERY_HOURS))
    assert "data/control.json" in (ROOT / "site" / "control.js").read_text()


def test_export_is_what_the_page_reads(ready):
    (ready.site / "data").mkdir(parents=True)
    path = control.export(ready, pipeline.build(ready), NOW, daily.gauges)
    assert json.loads(path.read_text())["every_hours"] == 8
