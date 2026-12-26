"""The picture under a shared link."""

from datetime import UTC, datetime, timedelta

import pytest
from PIL import Image

from sunfall import share
from sunfall.snapshot import Cloud, Snapshot

NOW = datetime(2027, 1, 5, 12, tzinfo=UTC)


def cloud(chance, flown=0.5, lon=0.0):
    launch = NOW - timedelta(hours=80 * flown)
    arrival = launch + timedelta(hours=80)
    return Cloud(
        id=f"{chance}",
        launch=launch,
        lat=0,
        lon=lon,
        half_width=30,
        speed=500,
        chance_at_launch=chance,
        chance_now=chance,
        expected=arrival,
        earliest=arrival,
        latest=arrival,
    )


def shown(*clouds):
    return Snapshot(
        as_of=NOW,
        checked_at=NOW,
        data_through=NOW,
        replay=False,
        model="v0001",
        arrivals_learned_from=1,
        clouds=list(clouds),
        without_direction=0,
    )


@pytest.mark.parametrize(
    ("clouds", "number"),
    [
        ((), "0%"),
        ((cloud(0.004),), "<1%"),
        ((cloud(0.1), cloud(0.62)), "62%"),
        ((cloud(1),), ">99%"),
    ],
)
def test_it_says_the_best_chance(clouds, number):
    assert share.words(shown(*clouds))[0] == number


def test_the_best_cloud_is_orange_and_on_its_way_to_earth(home):
    path = share.export(home, shown(cloud(0.1, 0.3, 90), cloud(0.6, 0.5)))
    picture = Image.open(path).convert("RGB")
    assert picture.size == share.SIZE
    halfway = (share.SUN_AT[0] + share.EARTH_AT[0]) // 2
    red, _, blue = max(picture.getpixel((x, 315)) for x in range(halfway - 8, halfway + 9))
    assert red > 200 and blue < 120
