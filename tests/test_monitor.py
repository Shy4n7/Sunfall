import numpy as np
import pandas as pd
import pytest

from sunfall import config, monitor

NOW = pd.Timestamp("2026-12-24T12:00")


def hours(n):
    return pd.Timedelta(hours=n)


def clouds(n=400, seed=1, source="donki"):
    rng = np.random.default_rng(seed)
    launch = NOW - pd.to_timedelta(np.sort(rng.uniform(0, 200, n))[::-1], "D")
    return pd.DataFrame(
        {
            "cme_id": [f"{source}-{i}" for i in range(n)],
            "launch": launch,
            "lat": rng.normal(0, 25, n),
            "lon": rng.uniform(-150, 150, n),
            "half_width": rng.uniform(10, 45, n),
            "speed": rng.uniform(250, 1500, n),
            "measured_at": launch,
            "source": source,
        }
    )


def names(alarms):
    return [a.name for a in alarms]


def test_feed_tells_a_dead_feed_from_a_quiet_sun():
    assert monitor.feed(NOW - hours(6), NOW - hours(60), NOW) == []
    assert names(monitor.feed(NOW - hours(30), NOW - hours(30), NOW)) == ["feed down"]
    assert names(monitor.feed(NOW, NOW - pd.Timedelta(days=8), NOW)) == ["feed silent"]


def test_honest_rings_only_when_the_count_is_far_off():
    chance = np.full(200, 0.2)
    fair = pd.DataFrame({"chance": chance, "arrived": np.arange(200) < 45})
    assert monitor.honest(fair) == []
    assert (
        "40 arrivals, but 80 came"
        in monitor.honest(fair.assign(arrived=np.arange(200) < 80))[0].text
    )
    assert monitor.honest(fair.head(10).assign(arrived=0)) == []


def test_timing_needs_enough_arrivals():
    assert monitor.timing(pd.Series([-20.0] * 29)) == []
    alarm = monitor.timing(pd.Series([0.0] * 50 + [-20.0] * 30))
    assert "20 hours earlier" in alarm[0].text


def test_shape_is_quiet_on_normal_clouds():
    assert monitor.shape(clouds(), NOW) == []


@pytest.mark.parametrize(
    ("column", "break_", "name"),
    [
        ("half_width", lambda x: x * 2, "unusual widths"),
        ("speed", lambda x: x * 0.4, "unusual speeds"),
        ("lon", lambda x: x * 0, "unusual longitudes"),
    ],
)
def test_shape_catches_a_broken_column(column, break_, name):
    table = clouds()
    late = table["launch"] > NOW - pd.Timedelta(days=30)
    table.loc[late, column] = break_(table.loc[late, column])
    assert name in names(monitor.shape(table, NOW))


def test_shape_never_mixes_sources():
    """The live feed lists more small clouds than the history. That is not a fault."""
    small = clouds(seed=2).assign(half_width=12.0)
    big = clouds(seed=3, source="catalogue").assign(half_width=lambda t: t["half_width"] + 30)
    big["launch"] -= pd.Timedelta(days=300)
    big["measured_at"] = big["launch"]
    assert monitor.shape(pd.concat([big, small]), NOW) == []


def test_alarms_survive_saving(tmp_path):
    alarms = [monitor.Alarm("a", "text")]
    monitor.save(tmp_path / "x" / "alarms.json", alarms)
    assert monitor.load(tmp_path / "x" / "alarms.json") == alarms


def test_limits_leave_room_for_missed_runs():
    assert config.STALE_AFTER_HOURS >= 3 * config.RUN_EVERY_HOURS
