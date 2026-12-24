import numpy as np
import pandas as pd
import pytest

from sunfall import nasa

T = pd.Timestamp


def run(finished, arrival, *ids, glancing=False):
    return {
        "isEarthGB": glancing,
        "modelCompletionTime": finished,
        "estimatedShockArrivalTime": arrival,
        "cmeInputs": [{"CMEID": i} for i in ids],
    }


def test_takes_the_first_run_of_a_cloud_modelled_alone():
    runs = [
        run("2027-01-02T09:00Z", None, "a"),
        run("2027-01-02T05:00Z", "2027-01-05T00:00Z", "a"),
        run("2027-01-02T01:00Z", None, "a", "b"),  # does not say which one arrives
        run("2027-01-09T00:00Z", None, "c"),  # not finished yet
        {"modelCompletionTime": None, "cmeInputs": None},
    ]
    got = nasa.first_runs(runs, T("2027-01-03"))
    assert got["cme_id"].tolist() == ["a"]
    assert got["arrival"][0] == T("2027-01-05")
    assert nasa.first_runs([], T("2027-01-03")).empty


def test_a_graze_is_not_told_as_a_direct_hit():
    runs = [
        run("2027-01-02T05:00Z", "2027-01-05T00:00Z", "edge", glancing=True),
        run("2027-01-02T05:00Z", "2027-01-05T00:00Z", "direct"),
        run("2027-01-02T05:00Z", None, "miss", glancing=True),
    ]
    got = nasa.first_runs(runs, T("2027-01-03")).set_index("cme_id")["glancing"]
    assert got.to_dict() == {"edge": True, "direct": False, "miss": False}


def test_what_nasa_said_first_is_never_rewritten(tmp_path):
    early = nasa.first_runs([run("2027-01-02T05:00Z", None, "a")], T("2027-01-03"))
    assert nasa.write(tmp_path, early, T("2027-01-03")) == 1
    before = (tmp_path / "2027-01.jsonl").read_text()
    changed = early.assign(arrival=T("2027-01-06"))
    assert nasa.write(tmp_path, changed, T("2027-01-04")) == 0
    assert (tmp_path / "2027-01.jsonl").read_text() == before
    assert nasa.read(tmp_path)["arrival"].isna().all()


def logs(n, came, skill):
    """`skill` is how strongly our chances follow the truth. NASA's yes is right every time."""
    launch = T("2027-01-02") + pd.to_timedelta(np.arange(n), "D")
    truth = np.arange(n) % (n // came) == 0
    ours = pd.DataFrame(
        {
            "made_at": launch + pd.Timedelta(hours=12),
            "id": [f"c{i}" for i in range(n)],
            "launch": launch,
            "chance": np.where(truth, skill, 1 - skill),
            "expected": launch + pd.Timedelta(days=3),
        }
    )
    ours.loc[0, "made_at"] = T("2027-01-01")
    theirs = pd.DataFrame(
        {
            "seen_at": T("2027-01-01"),
            "id": ours["id"],
            "finished": launch + pd.Timedelta(hours=9),
            "arrival": (launch + pd.Timedelta(days=3, hours=6)).where(truth),
        }
    )
    arrival = (launch + pd.Timedelta(days=3, hours=10)).where(truth)
    known = pd.DataFrame({"cme_id": ours["id"], "arrived": truth * 1.0, "arrival": arrival})
    return ours, theirs, known


def test_no_winner_before_enough_arrivals():
    duel = nasa.compare(*logs(100, 10, 0.9))
    assert (duel.both, duel.settled, duel.came, duel.decided) == (100, 100, 10, False)
    assert duel.brier_change is None
    assert duel.sunfall.brier is None
    assert duel.nasa.ready_after_hours == 9.0


@pytest.mark.parametrize(("skill", "ours_wins"), [(0.95, True), (0.3, False)])
def test_names_the_better_side_once_there_are_enough(skill, ours_wins):
    duel = nasa.compare(*logs(300, 30, skill))
    assert duel.decided
    assert (duel.brier_high < 0) == ours_wins
    assert (duel.brier_low > 0) != ours_wins
    assert (duel.sunfall.hours_off, duel.nasa.hours_off) == (10.0, 4.0)


def test_clouds_already_flying_and_unmodelled_ones_are_left_out():
    ours, theirs, known = logs(100, 10, 0.9)
    ours.loc[5, "launch"] = T("2026-12-30")
    duel = nasa.compare(ours, theirs.drop(index=[7, 8]), known)
    assert duel.both == 97
