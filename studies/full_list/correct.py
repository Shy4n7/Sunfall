"""The test in RULES2.md.

Usage: python studies/full_list/correct.py <folder with the full DONKI files>
"""

import json
import sys
from itertools import pairwise
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from test import FOREVER, compare

from earthfall import monitor
from earthfall.config import LABEL_MATURITY_DAYS, Paths
from earthfall.donki import load_raw
from earthfall.models import Formula, TravelTime
from earthfall.tables import as_of, from_donki, from_history


def log_odds(chance: np.ndarray) -> np.ndarray:
    chance = np.clip(chance, 1e-6, 1 - 1e-6)
    return np.log(chance / (1 - chance)).reshape(-1, 1)


def ringing(frame: pd.DataFrame, name: str) -> int:
    weeks = 0
    for week in pd.date_range("2016-07-01", "2026-07-27", freq="7D"):
        done = frame["launch"] + pd.Timedelta(days=LABEL_MATURITY_DAYS) <= week
        recent = frame["launch"] >= week - pd.Timedelta(days=monitor.HONEST_DAYS)
        weeks += bool(monitor.honest(frame[done & recent].assign(chance=lambda t: t[name])))
    return weeks


def main(folder: Path) -> None:
    full = from_donki(load_raw([folder], "CME"), load_raw([folder], "IPS"))
    old = from_history(Paths().history)
    last = full.measurements["launch"].max() - pd.Timedelta(days=LABEL_MATURITY_DAYS)
    judged = as_of(full, FOREVER)
    judged = judged[judged["launch"] <= last]
    parts = []
    for begin, stop in pairwise(pd.date_range("2016-01-01", "2027-01-01", freq="QS")):
        ahead = judged[(judged["launch"] >= begin) & (judged["launch"] < stop)].copy()
        formula = Formula().fit(as_of(old, begin))
        seen = as_of(full, begin).dropna(subset=["arrived"])
        fix = LogisticRegression(C=np.inf).fit(log_odds(formula.predict(seen)), seen["arrived"])
        plain = formula.predict(ahead)
        ahead["now"] = plain
        ahead["corrected"] = fix.predict_proba(log_odds(plain))[:, 1]
        hours = TravelTime().fit(as_of(old, begin)).predict(ahead)
        ahead["now_hours"] = ahead["corrected_hours"] = hours
        ahead["offset"], ahead["slope"] = fix.intercept_[0], fix.coef_[0, 0]
        parts.append(ahead)
    frame = pd.concat(parts, ignore_index=True).sort_values("launch", ignore_index=True)
    result = compare(frame, "now", "corrected")
    result["alarm_weeks"] = {name: ringing(frame, name) for name in ("now", "corrected")}
    result["last_correction"] = frame[["offset", "slope"]].iloc[-1].to_dict()
    text = json.dumps(result, indent=1, default=float)
    (Path(__file__).parent / "result2.json").write_text(text + "\n")
    print(text)
    yearly = frame.groupby(frame["launch"].dt.year)[["now", "corrected", "arrived"]].sum()
    print(yearly.round(0).T.to_string())
    print(
        frame.groupby(frame["launch"].dt.year)[["offset", "slope"]].first().round(2).T.to_string()
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
