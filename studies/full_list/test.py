"""The test in RULES.md.

Usage: python studies/full_list/test.py <folder with the full DONKI files>
"""

import json
import sys
from itertools import pairwise
from pathlib import Path

import pandas as pd

from earthfall.config import LABEL_MATURITY_DAYS, Paths
from earthfall.donki import load_raw
from earthfall.evaluate import paired_change, score
from earthfall.models import Formula, TravelTime
from earthfall.tables import Tables, as_of, from_donki, from_history

FOREVER = pd.Timestamp.max.floor("D")


def walk(judged: pd.DataFrame, sources: dict[str, Tables]) -> pd.DataFrame:
    parts = []
    for begin, stop in pairwise(pd.date_range("2016-01-01", "2027-01-01", freq="QS")):
        ahead = judged[(judged["launch"] >= begin) & (judged["launch"] < stop)].copy()
        for name, tables in sources.items():
            known = as_of(tables, begin)
            ahead[name] = Formula().fit(known).predict(ahead)
            ahead[f"{name}_hours"] = TravelTime().fit(known).predict(ahead)
        parts.append(ahead)
    return pd.concat(parts, ignore_index=True)


def compare(frame: pd.DataFrame, now: str, new: str) -> dict:
    close = frame[frame[now].between(0.25, 0.75)]
    truth = frame["arrived"].to_numpy(float)
    out = {name: score(frame[name].to_numpy(), truth) for name in (now, new)}
    out["all"] = paired_change(frame, new, now)
    out["close"] = paired_change(close, new, now) | {"n": len(close)}
    hits = frame.dropna(subset=["travel_hours"])
    for name in (now, new):
        miss = hits["travel_hours"] - hits[f"{name}_hours"]
        out[name] |= {"hours_off": miss.abs().mean(), "hours_bias": miss.mean()}
    return out


def main(folder: Path) -> None:
    full = from_donki(load_raw([folder], "CME"), load_raw([folder], "IPS"))
    old = from_history(Paths().history)
    last = full.measurements["launch"].max() - pd.Timedelta(days=LABEL_MATURITY_DAYS)
    judged = as_of(full, FOREVER)
    judged = judged[judged["launch"] <= last]
    frame = walk(judged, {"catalogue": old, "full_list": full})
    results = {"nasa_truth": compare(frame, "catalogue", "full_list")}

    # The same CMEs with the catalogue's arrivals as truth, matched by NASA's own id.
    raw = pd.read_csv(Paths().history).dropna(subset=["donki_id"])
    ids = raw.drop_duplicates("donki_id").set_index("donki_id")["cme_id"]
    other = as_of(old, FOREVER).set_index("cme_id")[["arrived", "travel_hours"]]
    both = frame[frame["cme_id"].isin(ids.index)].copy()
    keys = both["cme_id"].map(ids)
    both["nasa_arrived"] = both["arrived"]
    both["arrived"] = keys.map(other["arrived"])
    both["travel_hours"] = keys.map(other["travel_hours"])
    both = both.dropna(subset=["arrived"]).reset_index(drop=True)
    results["catalogue_truth"] = compare(both, "catalogue", "full_list")
    table = pd.crosstab(both["nasa_arrived"], both["arrived"])
    results["labels"] = {
        f"nasa {a:.0f}, catalogue {b:.0f}": int(table.loc[a, b]) for a in (0, 1) for b in (0, 1)
    }
    text = json.dumps(results, indent=1, default=float)
    (Path(__file__).parent / "result.json").write_text(text + "\n")
    print(text)
    frame.to_parquet(Paths().state / "full_list.parquet")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
