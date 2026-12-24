import numpy as np
import pandas as pd
import pytest

from earthfall.evaluate import calibration_gap, paired_change, score
from earthfall.gate import decide


@pytest.fixture
def frame():
    """Three years of forecasts where `formula` knows the true chance."""
    rng = np.random.default_rng(1)
    n = 1200
    true = rng.beta(0.4, 2.0, n)
    arrived = (rng.uniform(size=n) < true).astype(float)
    days = pd.to_timedelta(np.sort(rng.uniform(0, 1095, n)), "D")
    travel = rng.normal(70, 15, n)
    return pd.DataFrame(
        {
            "launch": pd.Timestamp("2023-01-01") + days,
            "arrived": arrived,
            "base_rate": arrived.mean(),
            "formula": true,
            "boosted": np.clip(true + rng.normal(0, 0.05, n), 0.001, 0.999),
            "travel": travel,
            "travel_hours": np.where(arrived == 1, travel + rng.normal(0, 12, n), np.nan),
        }
    )


def failed(decision):
    return [c.name for c in decision.checks if not c.passed]


def test_scores_of_a_perfect_forecast():
    truth = np.array([0.0, 1.0, 1.0, 0.0])
    result = score(truth, truth)
    assert result["brier"] == 0
    assert result["auc"] == 1
    assert result["right"] == 1


def test_calibration_gap_finds_overconfidence():
    truth = np.array([1.0, 0.0] * 50)
    assert calibration_gap(np.full(100, 0.5), truth) == pytest.approx(0)
    assert calibration_gap(np.full(100, 0.9), truth) == pytest.approx(0.4)


def test_paired_change_has_the_right_sign(frame):
    change = paired_change(frame, "formula", "base_rate")
    assert change["low"] < change["change"] < change["high"] < 0


def test_a_good_first_model_ships(frame):
    assert decide(frame, "formula", None, []).ship


def test_a_useless_model_is_held_back(frame):
    noise = frame.assign(formula=np.random.default_rng(2).permutation(frame["formula"]))
    assert "beats the same chance for everyone" in failed(decide(noise, "formula", None, []))


def test_overconfidence_is_held_back(frame):
    pushed = frame.assign(formula=np.where(frame["formula"] > 0.2, 0.99, 0.01))
    assert "chances are honest" in failed(decide(pushed, "formula", None, []))


def test_bad_data_blocks_a_good_model(frame):
    assert failed(decide(frame, "formula", None, ["too few rows"])) == ["data is healthy"]


def test_drifted_arrival_times_are_held_back(frame):
    drifted = frame.assign(travel_hours=frame["travel_hours"] - 9)
    assert failed(decide(drifted, "formula", None, [])) == ["arrival times have not drifted"]


def test_a_new_kind_must_be_clearly_better(frame):
    assert failed(decide(frame, "boosted", "formula", [])) == [
        "clearly better than the live kind (formula)"
    ]


def test_a_retrain_that_jumps_is_held_back(frame):
    assert decide(frame, "formula", "formula", [], jump=0.01).ship
    assert failed(decide(frame, "formula", "formula", [], jump=0.2)) == ["forecasts do not jump"]
