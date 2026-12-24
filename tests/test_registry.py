import pandas as pd
import pytest

from earthfall.models import BaseRate, Formula, TravelTime
from earthfall.registry import Registry, RegistryError
from earthfall.tables import as_of


@pytest.fixture
def store(made_up, tmp_path):
    known = as_of(made_up, pd.Timestamp("2021-01-01"))
    registry = Registry(tmp_path)
    for model in (Formula(), BaseRate()):
        registry.add(model.fit(known), TravelTime().fit(known), known, "2021-01-01")
    return registry


def test_versions_count_up_and_record_their_origin(store):
    assert store.versions() == ["v0001", "v0002"]
    manifest = store.load("v0001").manifest
    assert manifest["kind"] == "formula"
    assert len(manifest["data_sha256"]) == 64
    assert manifest["cmes"] == 1500


def test_nothing_is_live_until_promoted(store):
    assert store.live() is None
    store.promote("v0001", "test")
    assert store.live() == "v0001"


def test_rollback(store):
    store.promote("v0001", "test")
    store.promote("v0002", "test")
    assert store.rollback() == "v0001"
    assert store.live() == "v0001"


def test_rollback_needs_an_earlier_version(store):
    store.promote("v0001", "test")
    with pytest.raises(RegistryError, match="no earlier"):
        store.rollback()


def test_a_changed_file_is_refused(store):
    path = store.folder / "v0001" / "model.json"
    path.write_text(path.read_text().replace("-", "", 1))
    with pytest.raises(RegistryError, match="was changed"):
        store.promote("v0001", "test")


def test_an_unfinished_version_is_ignored(store):
    (store.folder / "v0003").mkdir()
    assert store.versions() == ["v0001", "v0002"]
    with pytest.raises(RegistryError, match="no such version"):
        store.load("v0003")
