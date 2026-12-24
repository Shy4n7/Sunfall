import json

import numpy as np
import pandas as pd
import pytest

from earthfall.config import Paths
from earthfall.features import build_features
from earthfall.models import KINDS, Formula, TravelTime, update_for_waiting
from earthfall.tables import as_of, from_history

LATE = pd.Timestamp("2021-01-01")


@pytest.fixture
def known(made_up):
    return as_of(made_up, LATE)


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_saved_models_give_the_same_forecasts(known, tmp_path, kind):
    model = KINDS[kind]().fit(known)
    again = KINDS[kind].load(model.save(tmp_path))
    np.testing.assert_allclose(model.predict(known), again.predict(known))


@pytest.mark.parametrize("kind", ["formula", "boosted"])
def test_better_aim_and_more_width_raise_the_chance(known, kind):
    model = KINDS[kind]().fit(known)
    base = {"launch": pd.Timestamp("2020-06-06"), "lat": 0.0, "speed": 800.0}
    aims = pd.DataFrame([base | {"lon": x, "half_width": 30.0} for x in (0.0, 30.0, 60.0, 90.0)])
    widths = pd.DataFrame([base | {"lon": 40.0, "half_width": x} for x in (15.0, 30.0, 50.0)])
    assert (np.diff(model.predict(aims)) <= 0).all()
    assert (np.diff(model.predict(widths)) >= 0).all()


def test_one_row_and_many_rows_agree(known):
    model = Formula().fit(known)
    together = model.predict(known.head(50))
    alone = [model.predict(known.iloc[[i]])[0] for i in range(50)]
    np.testing.assert_allclose(together, alone)


def test_training_needs_both_outcomes(known):
    with pytest.raises(ValueError, match="both arrivals and misses"):
        Formula().fit(known[known["arrived"] == 0])


def test_missing_input_is_an_error_not_a_guess(known):
    with pytest.raises(ValueError, match="speed"):
        build_features(known.drop(columns="speed"))


def test_formula_matches_the_paper():
    """Fitted on launches before 2020, the weights must be the ones printed in the paper."""
    tables = from_history(Paths().history)
    known = as_of(tables, pd.Timestamp("2026-12-01"))
    weights = Formula().fit(known[known["launch"] < "2020-01-01"]).weights
    paper = [0.706, -5.234, 0.648, 2.323, 0.814, -0.036]
    assert list(weights.values()) == pytest.approx(paper, abs=0.06)


def test_travel_time_follows_a_recent_change(known):
    changed = known.copy()
    recent = changed["launch"] > changed["launch"].max() - pd.Timedelta(days=300)
    changed.loc[recent, "travel_hours"] -= 10.0
    newest = changed[recent].dropna(subset=["travel_hours"])
    miss = {
        follow: (
            newest["travel_hours"] - TravelTime(follow_recent=follow).fit(changed).predict(newest)
        ).mean()
        for follow in (True, False)
    }
    assert abs(miss[True]) < 2.5 < abs(miss[False])


def test_travel_time_round_trip(known, tmp_path):
    model = TravelTime().fit(known)
    again = TravelTime.load(model.save(tmp_path))
    np.testing.assert_allclose(model.predict(known), again.predict(known))
    assert json.loads((tmp_path / "travel.json").read_text())["shift"] == model.shift


def test_the_chance_only_falls_while_waiting(known):
    travel = TravelTime().fit(known)
    waits = np.arange(-48.0, 73.0, 6.0)
    chance = update_for_waiting(np.full(len(waits), 0.7), travel.still_coming(waits))
    assert (np.diff(chance) <= 0).all()
    assert chance[0] == pytest.approx(0.7, abs=0.01)
    assert chance[-1] < 0.05
