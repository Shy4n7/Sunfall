"""The API on the real history, in a private folder. No network."""

import json
import re
import shutil

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from earthfall import config, pipeline, snapshot
from earthfall.api import create_app
from earthfall.registry import Registry
from earthfall.traffic import Traffic

from .conftest import ROOT

MOMENT = pd.Timestamp("2026-12-24T12:00")


@pytest.fixture(scope="module")
def ready(tmp_path_factory):
    """One trained copy, shared because these tests only read."""
    root = tmp_path_factory.mktemp("ready")
    shutil.copytree(ROOT / "data", root / "data")
    shutil.copytree(ROOT / "site", root / "site", ignore=shutil.ignore_patterns("data"))
    paths = config.Paths(root)
    pipeline.build(paths)
    # A short backtest is enough here. The full one has its own test.
    pipeline.write_report(paths, pipeline.backtest(paths, start="2024-01-01"))
    Registry(paths.models).promote(pipeline.train(paths, "formula", MOMENT), "test")
    return paths


@pytest.fixture(scope="module")
def client(ready):
    return TestClient(create_app(ready, clock=lambda: MOMENT))


def test_forecast_says_the_same_as_the_pipeline(client, ready):
    answer = client.get("/v1/forecast")
    assert answer.status_code == 200
    body = answer.json()
    table = pipeline.predict(ready, MOMENT)
    assert [c["id"] for c in body["clouds"]] == list(table["cme_id"])
    assert body["clouds"][0]["chance_now"] == pytest.approx(table["chance_now"][0], abs=1e-4)
    assert body["clouds"][0]["launch"].endswith("Z")
    assert body["without_direction"] == 13
    assert body["replay"] is False


def test_a_replay_uses_nothing_filed_later(ready):
    """Changing the future must not change what a replay says, only its outcome."""
    before = snapshot.replay(ready, pd.Timestamp("2024-05-10T12:00"))
    assert any(c.came for c in before.clouds)
    clean = snapshot.Tables.load(ready.clean)
    moment = pd.Timestamp("2024-05-10T12:00")
    cut = snapshot.Tables(
        clean.measurements[clean.measurements["measured_at"] <= moment],
        clean.arrivals[clean.arrivals["filed_at"] <= moment],
        clean.quarantine,
    )
    shortened = config.Paths(ready.root / "shortened")
    cut.save(shortened.clean)
    after = snapshot.replay(shortened, moment)
    forget = {"came"}
    assert [c.model_dump(exclude=forget) for c in before.clouds] == [
        c.model_dump(exclude=forget) for c in after.clouds
    ]
    assert not any(c.came for c in after.clouds)


def test_unknown_replay_names_the_choices(client):
    assert client.get("/v1/replays").json() == list(config.REPLAYS)
    answer = client.get("/v1/replays/1999-01-01")
    assert answer.status_code == 404
    assert "2024-05-10" in answer.json()["detail"]


def test_what_if_prefers_a_cloud_aimed_at_earth(client):
    aimed = {"lat": 0, "lon": 0, "half_width": 45, "speed": 1200}
    hit = client.post("/v1/what-if", json=aimed).json()
    miss = client.post("/v1/what-if", json=aimed | {"lon": 120}).json()
    assert hit["chance"] > 0.8 > 0.1 > miss["chance"]
    assert hit["hours_low"] < hit["hours"] < hit["hours_high"]


@pytest.mark.parametrize(
    "wrong", [{"lat": 91}, {"speed": 0}, {"half_width": 400}, {"lon": None}, {"extra": 1}]
)
def test_what_if_refuses_impossible_clouds(client, wrong):
    aimed = {"lat": 0, "lon": 0, "half_width": 45, "speed": 1200}
    assert client.post("/v1/what-if", json=aimed | wrong).status_code == 422


def test_model_card_matches_the_live_version(client):
    card = client.get("/v1/model").json()
    assert card["version"] == "v0001"
    assert re.fullmatch(r"[0-9a-f]{64}", card["data_sha256"])


def test_no_record_before_the_first_run(client):
    assert client.get("/v1/record").status_code == 404
    assert client.get("/v1/nasa").status_code == 404


def test_ready_only_while_records_are_read(client, ready):
    assert client.get("/health/ready").json() == {"status": "ready", "reasons": []}
    later = TestClient(create_app(ready, clock=lambda: MOMENT + pd.Timedelta(days=4)))
    answer = later.get("/health/ready")
    assert answer.status_code == 503
    assert "not read" in answer.json()["reasons"][0]
    assert later.get("/health/live").status_code == 200


def test_without_a_model_it_says_so_and_hides_paths(home):
    pipeline.build(home)
    empty = TestClient(create_app(home, clock=lambda: MOMENT))
    answer = empty.get("/v1/forecast")
    assert answer.status_code == 503
    assert str(home.root) not in answer.text
    assert empty.get("/v1/scores").status_code == 503
    assert empty.get("/health/ready").status_code == 503


def test_page_and_plain_files_agree(client, ready):
    """The page works the same from the API and from exported files."""
    assert "<title>Earthfall</title>" in client.get("/").text
    exported = snapshot.export(ready, MOMENT)
    sample = ready.site / "data" / "sample.json"
    assert client.get("/data/sample.json").json() == json.loads(sample.read_text())
    for path in exported:
        assert client.get(f"/data/{path.name}").json() == json.loads(path.read_text())
    assert client.get("/data/nothing.json").status_code == 404


def test_the_page_offers_every_replay():
    page = (ROOT / "site" / "index.html").read_text()
    assert set(re.findall(r'data-day="([\d-]+)"', page)) == set(config.REPLAYS)


def ask(client, clouds, test):
    for cloud in clouds:
        client.post("/v1/what-if", json=cloud, headers={"X-Test": test})
    seen = client.get("/v1/watch", params={"test": test}).json()
    rang = [g["name"] for g in seen["gauges"] if g["value"] is not None and g["value"] > g["limit"]]
    return seen, rang


def test_watch_is_quiet_on_real_clouds_and_catches_broken_ones(client):
    clouds = client.get("/data/sample.json").json()[:80]
    seen, rang = ask(client, clouds, "fine")
    assert (seen["requests"], seen["asked"], seen["failed"], seen["refused"]) == (80, 80, 0, 0)
    assert not [name for name in rang if name != "slow"]
    assert sum(seen["chances"]) == pytest.approx(1, abs=0.01)
    assert seen["per_minute"][-1]["requests"] == 80

    wide = [c | {"half_width": min(90, c["half_width"] * 2)} for c in clouds]
    assert "strange widths" in ask(client, wide, "wide")[1]

    wrong_unit = [c | {"speed": c["speed"] * 1000} for c in clouds[:30]]
    seen, rang = ask(client, wrong_unit, "units")
    assert (seen["refused"], seen["asked"]) == (30, 0)
    assert "refusing" in rang


def test_tests_never_colour_the_real_numbers(client):
    before = client.get("/v1/watch").json()["requests"]
    ask(client, client.get("/data/sample.json").json()[:5], "apart")
    assert client.get("/v1/watch").json()["requests"] == before
    client.get("/v1/forecast")
    assert client.get("/v1/watch").json()["requests"] == before + 1


def test_a_crash_is_counted_as_our_fault(ready, monkeypatch):
    def crash(*_):
        raise ValueError("broken on purpose")

    broken = TestClient(create_app(ready, clock=lambda: MOMENT), raise_server_exceptions=False)
    monkeypatch.setattr(snapshot, "scores", crash)
    assert broken.get("/v1/scores", headers={"X-Test": "crash"}).status_code == 500
    assert broken.get("/v1/watch", params={"test": "crash"}).json()["failed"] == 1


def test_nothing_about_the_caller_is_kept(client, ready):
    browser = "very-private-browser"
    client.get("/v1/forecast?note=secret-query", headers={"User-Agent": browser, "X-Test": "a b"})
    stored = b"".join(p.read_bytes() for p in ready.traffic.parent.iterdir())
    assert browser.encode() not in stored
    assert b"secret-query" not in stored


def test_addresses_that_do_not_exist_leave_no_mark(client):
    before = client.get("/v1/watch").json()["requests"]
    for i in range(3):
        client.get(f"/v1/random-{i}")
    assert client.get("/v1/watch").json()["requests"] == before
    assert "random" not in client.get("/metrics").text


def test_metrics_can_be_scraped(client):
    client.get("/v1/forecast")
    text = client.get("/metrics").text
    assert 'earthfall_requests_total{route="/v1/forecast",status="200"}' in text
    assert "earthfall_request_seconds_bucket" in text


def test_old_requests_are_deleted(tmp_path):
    moment = [0.0]
    traffic = Traffic(tmp_path / "t.sqlite", clock=lambda: moment[0])
    traffic.add("real", "/v1/old", 200, 1.0, None)
    moment[0] = 8 * 86400.0
    for _ in range(1000):
        traffic.add("real", "/v1/new", 200, 1.0, None)
    assert set(traffic.read("real", 60 * 24 * 30)["route"]) == {"/v1/new"}
    traffic.close()
