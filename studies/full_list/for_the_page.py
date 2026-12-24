"""Writes data/nasa_list_test.json, the scores the page shows. Run after test.py."""

from pathlib import Path

import pandas as pd

from earthfall.config import Paths
from earthfall.evaluate import score
from earthfall.snapshot import Scores, said_and_came


def main() -> None:
    frame = pd.read_parquet(Paths().state / "full_list.parquet")
    chance, truth = frame["catalogue"], frame["arrived"]
    close = chance.between(0.25, 0.75)
    hits = frame.dropna(subset=["travel_hours"])
    result = Scores(
        first=frame["launch"].min().tz_localize("UTC"),
        last=frame["launch"].max().tz_localize("UTC"),
        cmes=len(frame),
        arrivals=int(truth.sum()),
        right=round(score(chance.to_numpy(), truth.to_numpy())["right"], 4),
        right_if_always_no=round(1 - truth.mean(), 4),
        close_calls=int(close.sum()),
        close_calls_right=round(((chance >= 0.5) == (truth == 1))[close].mean(), 4),
        hours_off=round((hits["travel_hours"] - hits["catalogue_hours"]).abs().mean(), 1),
        window_holds=None,
        said_and_came=said_and_came(chance, truth),
    )
    path = Path(Paths().nasa_list_test)
    path.write_text(result.model_dump_json(indent=1) + "\n")
    print(path.read_text())


if __name__ == "__main__":
    main()
