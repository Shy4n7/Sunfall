"""The unattended run on the real history, with a made-up feed."""

import json

import httpx
import pandas as pd
import pytest

from sunfall import daily, pipeline, record
from sunfall.donki import DonkiClient
from sunfall.registry import Registry

NOW = pd.Timestamp("2026-12-24T18:00")
FAST = {
    "activityID": "2026-12-24T19:00:00-CME-001",
    "startTime": "2026-12-24T19:00Z",
    "cmeAnalyses": [
        {
            "isMostAccurate": True,
            "latitude": 0.0,
            "longitude": 0.0,
            "halfAngle": 50.0,
            "speed": 1500.0,
            "submissionTime": "2026-12-24T22:00Z",
        }
    ],
}
SHOCK = {
    "activityID": "2026-12-26T09:00:00-IPS-001",
    "location": "Earth",
    "eventTime": "2026-12-26T09:00Z",
    "submissionTime": "2026-12-26T12:00Z",
    "linkedEvents": [{"activityID": FAST["activityID"]}],
}


RUN = {
    "modelCompletionTime": "2026-12-24T23:00Z",
    "estimatedShockArrivalTime": "2026-12-26T12:00Z",
    "cmeInputs": [{"CMEID": FAST["activityID"]}],
}


OLD_RUN = {
    "modelCompletionTime": "2026-12-24T17:00Z",
    "estimatedShockArrivalTime": None,
    "cmeInputs": [{"CMEID": "2026-12-24T09:00:00-CME-001"}],
}


def feed(cmes=(), shocks=(), runs=(), status=200, runs_status=200):
    def answer(request):
        kind = request.url.path.rsplit("/", 1)[-1]
        if kind == "WSAEnlilSimulations":
            return httpx.Response(max(status, runs_status), json=list(runs))
        return httpx.Response(status, json=list(cmes if kind == "CME" else shocks))

    http = httpx.Client(transport=httpx.MockTransport(answer))
    return DonkiClient(http, api_key="", sleep=lambda _: None)


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    """A short backtest. The full one has its own test."""
    full = pipeline.backtest
    monkeypatch.setattr(pipeline, "backtest", lambda paths: full(paths, start="2024-01-01"))


def test_a_cloud_from_launch_to_outcome(home, monkeypatch):
    monkeypatch.setattr("sunfall.registry.datetime", FixedClock)

    first = daily.run(home, feed(runs=[OLD_RUN]), NOW)
    assert first.retrained
    assert Registry(home.models).live() == "v0001"

    second = daily.run(home, feed([FAST], runs=[RUN]), NOW + pd.Timedelta(hours=6))
    assert second.shown.clouds[0].nasa.arrival.hour == 12
    assert not second.retrained  # a week has not passed
    assert second.shown.clouds[0].id == FAST["activityID"]
    assert second.shown.clouds[0].chance_now > 0.9
    shown = json.loads((home.site / "data" / "record.json").read_text())
    assert (shown["forecast"], shown["waiting"]) == (1, 1)

    third = daily.run(home, feed([FAST], [SHOCK]), NOW + pd.Timedelta(days=2))
    assert FAST["activityID"] not in [c.id for c in third.shown.clouds]
    shown = json.loads((home.site / "data" / "record.json").read_text())
    assert (shown["settled"], shown["came"], shown["unannounced"]) == (1, 1, 0)
    answers = json.loads((home.site / "data" / "answers.json").read_text())
    assert [(c["nasa"], c["came"][:10]) for c in answers["clouds"]] == [("comes", "2026-12-26")]
    assert shown["hours_off"] < 24
    assert record.read(home.log)["made_at"].nunique() == 3
    duel = json.loads((home.site / "data" / "nasa.json").read_text())
    assert (duel["both"], duel["came"], duel["sunfall"]["warned"]) == (1, 1, 1)
    assert duel["nasa"]["warned_and_came"] == 1


def test_a_picture_that_fails_does_not_stop_the_forecast(home, monkeypatch, caplog):
    monkeypatch.setattr("sunfall.registry.datetime", FixedClock)
    for font in (home.site / "fonts").iterdir():
        font.unlink()
    assert daily.run(home, feed(), NOW).shown.clouds
    assert "could not draw the picture" in caplog.text


def test_nasa_runs_failing_does_not_stop_the_forecast(home, monkeypatch):
    monkeypatch.setattr("sunfall.registry.datetime", FixedClock)
    done = daily.run(home, feed(runs_status=503), NOW)
    assert done.shown.clouds
    assert done.alarms == []
    assert not (home.site / "data" / "nasa.json").exists()


def test_a_dead_feed_rings_after_a_day_and_keeps_the_forecast(home, monkeypatch):
    monkeypatch.setattr("sunfall.registry.datetime", FixedClock)
    daily.run(home, feed(), NOW)
    soon = daily.run(home, feed(status=503), NOW + pd.Timedelta(hours=6))
    assert soon.alarms == []
    late = daily.run(home, feed(status=503), NOW + pd.Timedelta(hours=30))
    assert [a.name for a in late.alarms] == ["feed down"]
    assert late.shown.stale
    assert late.shown.clouds


class FixedClock:
    """The version was made at the time of the first run, not at the time of the test."""

    @staticmethod
    def now(_zone):
        return NOW.tz_localize("UTC").to_pydatetime()


def test_small_chances_are_expected_to_run_high(home):
    """The known flaw must not ring the honesty alarm, and larger chances stay as they are."""
    chance = pd.Series([0.05, 0.20, 0.30, 0.90])
    got = daily._as_expected(home, chance)
    assert (got[:2] < chance[:2] / 2).all()
    assert (got[2:] == chance[2:]).all()
    home.nasa_list_test.unlink()
    assert daily._as_expected(home, chance).equals(chance)
