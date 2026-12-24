"""The tests that matter most: nothing filed later may change an earlier forecast."""

import numpy as np
import pandas as pd
import pytest

from earthfall.evaluate import walk_forward
from earthfall.models import KINDS
from earthfall.tables import Tables, as_of

CUT = pd.Timestamp("2018-01-01")


def poison(tables: Tables) -> Tables:
    """Wreck everything filed after the cut: swap labels and scramble measurements."""
    rng = np.random.default_rng(0)
    m, a = tables.measurements.copy(), tables.arrivals
    later = m["measured_at"] > CUT
    m.loc[later, "speed"] = rng.uniform(250, 1800, later.sum())
    m.loc[later, "lon"] = rng.uniform(-120, 120, later.sum())
    kept = a[a["filed_at"] <= CUT]
    # Every CME without an arrival gets a false one, also the old ones, filed after the cut.
    others = m[~m["cme_id"].isin(a["cme_id"])]
    arrival = others["launch"] + pd.Timedelta(days=3)
    fake = pd.DataFrame(
        {
            "cme_id": others["cme_id"],
            "arrival": arrival,
            "filed_at": arrival.clip(lower=CUT) + pd.Timedelta(days=1),
            "source": "poison",
        }
    )
    return Tables(m, pd.concat([kept, fake], ignore_index=True), tables.quarantine)


def test_what_was_known_does_not_change(made_up):
    pd.testing.assert_frame_equal(as_of(made_up, CUT), as_of(poison(made_up), CUT))


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_past_forecasts_do_not_change(made_up, kind):
    def run(tables):
        frame = walk_forward(tables, {kind: KINDS[kind]}, "2017-01-01", "2018-01-01")
        return frame.loc[
            frame["launch"] < CUT - pd.Timedelta(days=1), ["cme_id", kind, "travel"]
        ].reset_index(drop=True)

    pd.testing.assert_frame_equal(run(made_up), run(poison(made_up)))


def test_the_poison_really_is_poison(made_up):
    """Guards the two tests above: a model that did see the future would be changed by it."""
    later = pd.Timestamp("2020-06-01")
    clean, dirty = as_of(made_up, later), as_of(poison(made_up), later)
    assert abs(clean["arrived"].mean() - dirty["arrived"].mean()) > 0.05
