import pandas as pd
import pytest

from earthfall.tables import NOT_MEASURED, Tables, as_of, from_donki, health


def look(**changes):
    base = {
        "isMostAccurate": True,
        "featureCode": "LE",
        "latitude": 5.0,
        "longitude": -10.0,
        "halfAngle": 40.0,
        "speed": 900.0,
        "submissionTime": "2026-01-01T06:00Z",
    }
    return base | changes


def cme(*looks, name="2026-01-01T00:00:00-CME-001"):
    return {"activityID": name, "startTime": "2026-01-01T00:00Z", "cmeAnalyses": list(looks)}


def shock(filed="2026-01-05T00:00Z", where="Earth", name="2026-01-01T00:00:00-CME-001"):
    return {
        "location": where,
        "eventTime": "2026-01-03T00:00Z",
        "submissionTime": filed,
        "linkedEvents": [{"activityID": name}],
    }


def at(text):
    return pd.Timestamp(text)


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"latitude": 120.0}, "lat"),
        ({"speed": -5.0}, "speed"),
        ({"speed": 99999.0}, "speed"),
        ({"halfAngle": 0.0}, "half_width"),
        ({"speed": "fast"}, "speed"),
    ],
)
def test_broken_rows_are_quarantined_with_a_reason(change, reason):
    tables = from_donki([cme(look(**change))], [])
    assert tables.measurements.empty
    assert tables.quarantine["reason"].iloc[0].startswith(reason)


def test_a_missing_direction_is_normal_and_not_broken():
    tables = from_donki([cme(look(longitude=None))], [])
    assert tables.quarantine["reason"].iloc[0] == f"{NOT_MEASURED}: lon"


def test_no_measurement_yet_is_fine():
    tables = from_donki([{"activityID": "x", "startTime": "2026-01-01T00:00Z"}], [])
    assert tables.measurements.empty
    assert tables.quarantine.empty


def test_shock_front_measurements_are_not_mixed_in():
    tables = from_donki([cme(look(featureCode="SH", speed=1500.0), look())], [])
    assert tables.measurements["speed"].tolist() == [900.0]


def test_only_shocks_at_earth_count():
    assert from_donki([cme(look())], [shock(where="STEREO A")]).arrivals.empty


def test_label_waits_until_the_arrival_is_filed():
    tables = from_donki([cme(look())], [shock(filed="2026-01-05T00:00Z")])
    assert pd.isna(as_of(tables, at("2026-01-04"))["arrived"].iloc[0])
    assert as_of(tables, at("2026-01-06"))["arrived"].iloc[0] == 1


def test_label_becomes_a_miss_only_after_the_waiting_time():
    tables = from_donki([cme(look())], [])
    assert pd.isna(as_of(tables, at("2026-01-10"))["arrived"].iloc[0])
    assert as_of(tables, at("2026-01-20"))["arrived"].iloc[0] == 0


def test_a_late_filing_corrects_the_label():
    tables = from_donki([cme(look())], [shock(filed="2026-02-20T00:00Z")])
    assert as_of(tables, at("2026-02-01"))["arrived"].iloc[0] == 0
    assert as_of(tables, at("2026-03-01"))["arrived"].iloc[0] == 1


def test_a_revised_speed_is_not_visible_before_it_was_filed():
    first, second = look(), look(speed=1200.0, submissionTime="2026-01-02T00:00Z")
    tables = from_donki([cme(first, second)], [])
    assert as_of(tables, at("2026-01-01T12:00"))["speed"].tolist() == [900.0]
    assert as_of(tables, at("2026-01-03"))["speed"].tolist() == [1200.0]


def test_a_cme_is_unknown_before_its_first_measurement():
    assert as_of(from_donki([cme(look())], []), at("2026-01-01T01:00")).empty


def test_saving_and_loading_changes_nothing(made_up, tmp_path):
    made_up.save(tmp_path)
    again = Tables.load(tmp_path)
    pd.testing.assert_frame_equal(made_up.measurements, again.measurements)
    pd.testing.assert_frame_equal(made_up.arrivals, again.arrivals)


def test_health_passes_good_data_and_names_problems(made_up):
    late = at("2021-01-01")
    assert health(made_up, late) == []
    few = Tables(made_up.measurements.head(100), made_up.arrivals, made_up.quarantine)
    assert "settled" in health(few, late)[0]
    bad = pd.DataFrame({"cme_id": ["x"] * 200, "reason": ["speed: no"] * 200, "row": [""] * 200})
    assert "broken" in health(Tables(made_up.measurements, made_up.arrivals, bad), late)[0]
    nothing = Tables(made_up.measurements, made_up.arrivals.head(0), made_up.quarantine)
    assert "arrival share" in health(nothing, late)[0]
