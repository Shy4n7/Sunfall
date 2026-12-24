"""The real commands on the real history, in a private folder. No network."""

import json

import httpx
import pandas as pd
import pytest

from earthfall import pipeline
from earthfall.cli import HELD_BACK, main
from earthfall.donki import DonkiClient
from earthfall.registry import Registry


def test_predict_without_a_model_fails_clearly(home, capsys):
    assert main(["build"]) == 0
    assert main(["predict"]) == 1
    assert "no live model" in capsys.readouterr().err


def test_building_twice_gives_the_same_tables(home):
    first, second = pipeline.build(home), pipeline.build(home)
    pd.testing.assert_frame_equal(first.measurements, second.measurements)
    pd.testing.assert_frame_equal(first.arrivals, second.arrivals)


def test_ingest_adds_a_new_cme(home):
    new = {
        "activityID": "2026-12-24T01:00:00-CME-001",
        "startTime": "2026-12-24T01:00Z",
        "cmeAnalyses": [
            {
                "isMostAccurate": True,
                "latitude": 2.0,
                "longitude": 3.0,
                "halfAngle": 45.0,
                "speed": 1500.0,
                "submissionTime": "2026-12-24T06:00Z",
            }
        ],
    }
    http = httpx.Client(
        transport=httpx.MockTransport(
            lambda r: httpx.Response(200, json=[new] if r.url.path.endswith("CME") else [])
        )
    )
    now = pd.Timestamp("2026-12-24T12:00")
    assert pipeline.ingest(home, DonkiClient(http, api_key=""), now) == 1
    assert pipeline.ingest(home, DonkiClient(http, api_key=""), now) == 0  # nothing saved twice
    assert len(list(home.raw.glob("*"))) == 1
    assert pipeline.checked_at(home) == now
    assert new["activityID"] in set(pipeline.build(home).measurements["cme_id"])


@pytest.mark.slow
def test_the_whole_road(home, capsys):
    assert main(["build"]) == 0
    assert main(["evaluate"]) == 0
    result = json.loads((home.reports / "evaluation.json").read_text())
    formula = result["models"]["formula"]["all"]
    # Floors, a little under today's scores. Falling below them means something broke.
    assert formula["auc"] > 0.92
    assert formula["right"] > 0.90
    assert formula["brier"] < 0.065
    assert abs(result["travel"]["bias"]) < 3
    assert 0.70 < result["travel"]["inside_80_percent_window"] < 0.90

    assert main(["train"]) == 0
    assert main(["train", "--kind", "base_rate"]) == HELD_BACK
    assert Registry(home.models).live() == "v0001"

    capsys.readouterr()
    assert main(["predict", "--as-of", "2026-12-24T12:00"]) == 0
    assert "2026-12-22T18:00:00-CME-001" in capsys.readouterr().out

    table = pipeline.predict(home, pd.Timestamp("2026-12-24T12:00"))
    assert table["chance_now"].between(0, 1).all()
    assert (table["chance_now"] <= table["chance_at_launch"] + 1e-9).all()
    assert (table["from"] <= table["expected"]).all()
    assert (table["expected"] <= table["to"]).all()
