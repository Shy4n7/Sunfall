from datetime import UTC, datetime

import pandas as pd
import pytest

from sunfall import nasa, record
from sunfall.snapshot import Cloud, Snapshot


def at(day, hour=0):
    return datetime(2027, 1, day, hour, tzinfo=UTC)


def cloud(name, launch, chance, expected):
    return Cloud(
        id=name,
        launch=launch,
        lat=0,
        lon=0,
        half_width=30,
        speed=500,
        chance_at_launch=chance,
        chance_now=chance,
        expected=expected,
        earliest=expected,
        latest=expected,
    )


def shown(moment, *clouds):
    return Snapshot(
        as_of=moment,
        checked_at=moment,
        data_through=moment,
        replay=False,
        model="v0001",
        arrivals_learned_from=1,
        clouds=list(clouds),
        without_direction=0,
    )


@pytest.fixture
def log(tmp_path):
    early = cloud("already flying", datetime(2026, 12, 30, tzinfo=UTC), 0.9, at(3))
    record.write(tmp_path, shown(at(1), early))
    record.write(
        tmp_path, shown(at(3), cloud("hit", at(2), 0.6, at(5)), cloud("miss", at(2), 0.1, at(6)))
    )
    # A later, wiser forecast must not improve the record.
    record.write(
        tmp_path,
        shown(at(4), cloud("hit", at(2), 0.99, at(5, 12)), cloud("late", at(3), 0.3, at(6))),
    )
    return tmp_path


def truth(**arrivals):
    names = ["already flying", "hit", "miss", "late", "never forecast"]
    launch = [
        pd.Timestamp("2026-12-30"),
        *[pd.Timestamp("2027-01-02")] * 2,
        *[pd.Timestamp("2027-01-03")] * 2,
    ]
    known = pd.DataFrame({"cme_id": names, "launch": launch})
    known["arrival"] = [
        pd.Timestamp(arrivals[n.split()[0]]) if n.split()[0] in arrivals else pd.NaT for n in names
    ]
    known["arrived"] = known["arrival"].notna().astype(float)
    return known


def test_only_the_first_forecast_counts(log):
    known = truth(
        already="2027-01-03", hit="2027-01-05T10:00", late="2027-01-03T20:00", never="2027-01-06"
    )
    got = record.summary(record.read(log), known)
    assert (got.forecast, got.waiting, got.settled, got.came) == (3, 0, 3, 2)
    assert got.expected_to_come == pytest.approx(1.0)
    assert got.hours_off == 10.0  # only the one forecast made before its arrival
    assert got.too_late == 1
    assert got.unannounced == 1


def test_nothing_is_counted_before_it_settles(log):
    known = truth().assign(arrived=float("nan"))
    got = record.summary(record.read(log), known)
    assert (got.waiting, got.settled, got.hours_off) == (3, 0, None)


def theirs(*rows):
    table = pd.DataFrame(rows, columns=["id", "finished", "arrival", "glancing"])
    for name in ("finished", "arrival"):
        table[name] = pd.to_datetime(table[name]).astype("datetime64[ns]")
    return table


def test_each_answer_shows_both_forecasts_and_the_outcome(log):
    known = truth(already="2027-01-03", hit="2027-01-05T10:00", late="2027-01-03T20:00")
    said = theirs(
        ("hit", "2027-01-02T09:00", "2027-01-05T02:00", True),
        ("miss", "2027-01-02T09:00", None, False),
    )
    got = record.answers(record.read(log), said, known, pd.Timestamp("2027-01-20"))
    by = {c.id: c for c in got.clouds}
    assert got.clouds[0].id == "late", "newest first"
    assert "already flying" not in by, "it had a head start"
    assert (by["hit"].chance, by["hit"].nasa, by["hit"].came) == (0.6, "grazes", at(5, 10))
    assert (by["miss"].nasa, by["miss"].settled, by["miss"].came) == ("misses", True, None)
    assert (by["late"].nasa, by["late"].too_late) == (None, True)


def test_an_answer_waits_until_it_is_known(log):
    known = truth().assign(arrived=float("nan"))
    got = record.answers(record.read(log), theirs(), known, pd.Timestamp("2027-01-05"))
    assert not any(c.settled for c in got.clouds)


def test_an_empty_nasa_log_is_no_problem(log, tmp_path):
    got = record.answers(
        record.read(log), nasa.read(tmp_path / "none"), truth(), pd.Timestamp("2027-02-01")
    )
    assert {c.nasa for c in got.clouds} == {None}


def test_an_hourly_run_does_not_repeat_itself(tmp_path):
    def lines():
        return len(record.read(tmp_path))

    record.write(tmp_path, shown(at(1), cloud("a", at(1), 0.2, at(4))))
    record.write(tmp_path, shown(at(1, 1), cloud("a", at(1), 0.19, at(4))))
    assert lines() == 1
    record.write(tmp_path, shown(at(1, 2), cloud("a", at(1), 0.4, at(3))))
    assert lines() == 2, "a new measurement moves the arrival, so it is a new forecast"
    record.write(
        tmp_path, shown(at(1, 3), cloud("a", at(1), 0.4, at(3)), cloud("b", at(1), 0.1, at(5)))
    )
    assert lines() == 3, "only the new CME"
    record.write(tmp_path, shown(at(1, 8), cloud("a", at(1), 0.3, at(3))))
    assert lines() == 4, "six hours later it is written again"


def test_writing_only_ever_adds(log):
    path = log / "2027-01.jsonl"
    before = path.read_text()
    record.write(log, shown(at(5), cloud("new", at(5), 0.2, at(8))))
    assert path.read_text().startswith(before)
    record.write(log, shown(datetime(2027, 2, 1, tzinfo=UTC)))
    assert len(record.read(log)) == 6
