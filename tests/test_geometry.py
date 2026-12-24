import numpy as np
import pandas as pd
import pytest

from earthfall.geometry import aim_angle, earth_latitude


def test_straight_at_earth_is_zero():
    assert aim_angle(np.array([5.0]), np.array([0.0]), np.array([5.0]))[0] == pytest.approx(0)


def test_far_side_is_180():
    assert aim_angle(np.array([0.0]), np.array([180.0]), np.array([0.0]))[0] == pytest.approx(180)


def test_east_and_west_are_equal():
    east, west = aim_angle(np.array([10.0] * 2), np.array([-40.0, 40.0]), np.array([3.0] * 2))
    assert east == pytest.approx(west)


def test_earth_latitude_matches_the_almanac():
    # B0 is zero near 6 June and 7 December, about -7.2 in early March and +7.2 in early September.
    days = pd.DatetimeIndex(["2024-06-06", "2024-12-07", "2024-03-06", "2024-09-08"])
    assert earth_latitude(days) == pytest.approx([0, 0, -7.25, 7.25], abs=0.15)
