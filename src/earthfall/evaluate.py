"""Scores models the way they would have been used: always trained on the past alone."""

from __future__ import annotations

from collections.abc import Callable
from itertools import pairwise
from typing import Any

import numpy as np
import pandas as pd
from sklearn.metrics import roc_auc_score

from earthfall import config
from earthfall.models import ArrivalModel, TravelTime
from earthfall.tables import Tables, as_of


def walk_forward(
    tables: Tables,
    makers: dict[str, Callable[[], ArrivalModel]],
    start: str,
    end: str,
    every: str = "QS",
) -> pd.DataFrame:
    """Retrain at the start of each period on what was known then, and forecast that period.

    Truth is read at the very end, from the final tables. Models never see it.
    """
    final = as_of(tables, pd.Timestamp.max.floor("D"))
    edges = pd.date_range(start, end, freq=every)
    if len(edges) < 2:
        raise ValueError("walk_forward needs at least two dates")
    parts = []
    for begin, stop in pairwise(edges):
        ahead = final[(final["launch"] >= begin) & (final["launch"] < stop)]
        if ahead.empty:
            continue
        known = as_of(tables, begin)
        frame = ahead[
            ["cme_id", "launch", "lat", "lon", "half_width", "speed", "arrived", "travel_hours"]
        ].copy()
        for name, make in makers.items():
            frame[name] = make().fit(known).predict(ahead)
        travel = TravelTime().fit(known)
        frame["travel"] = travel.predict(ahead)
        frame["travel_low"], frame["travel_high"] = travel.interval(frame["travel"].to_numpy())
        frame["travel_fixed"] = TravelTime(follow_recent=False).fit(known).predict(ahead)
        frame["trained_until"] = begin
        parts.append(frame)
    return pd.concat(parts, ignore_index=True)


def calibration_gap(chance: np.ndarray, truth: np.ndarray, bins: int = 10) -> float:
    """Average gap between the stated chance and what happened (0 is perfect)."""
    group = np.minimum((chance * bins).astype(int), bins - 1)
    gap = 0.0
    for g in np.unique(group):
        inside = group == g
        gap += inside.mean() * abs(chance[inside].mean() - truth[inside].mean())
    return float(gap)


def score(chance: np.ndarray, truth: np.ndarray) -> dict[str, float]:
    clipped = np.clip(chance, 1e-6, 1 - 1e-6)
    both = len(np.unique(truth)) == 2
    return {
        "n": len(truth),
        "arrived": int(truth.sum()),
        "brier": float(np.mean((chance - truth) ** 2)),
        "log_loss": float(-np.mean(truth * np.log(clipped) + (1 - truth) * np.log(1 - clipped))),
        "auc": float(roc_auc_score(truth, chance)) if both else float("nan"),
        "right": float(np.mean((chance >= 0.5) == (truth == 1))),
        "calibration_gap": calibration_gap(chance, truth),
        "expected_over_seen": float(chance.sum() / max(truth.sum(), 1)),
    }


def paired_change(
    frame: pd.DataFrame, new: str, old: str, rounds: int = 2000, seed: int = 0
) -> dict[str, float]:
    """Brier score of `new` minus `old` with a 95% range. Below zero means `new` is better."""
    truth = frame["arrived"].to_numpy(float)
    gain = (frame[new].to_numpy() - truth) ** 2 - (frame[old].to_numpy() - truth) ** 2
    days = (frame["launch"] - pd.Timestamp("2010-01-01")).dt.days
    _, block = np.unique(days // config.BLOCK_DAYS, return_inverse=True)
    totals = np.bincount(block, weights=gain)
    sizes = np.bincount(block)
    picks = np.random.default_rng(seed).integers(0, len(sizes), (rounds, len(sizes)))
    draws = totals[picks].sum(axis=1) / sizes[picks].sum(axis=1)
    low, high = np.quantile(draws, [0.025, 0.975])
    return {"change": float(gain.mean()), "low": float(low), "high": float(high)}


def travel_scores(frame: pd.DataFrame, column: str = "travel") -> dict[str, Any]:
    hits = frame.dropna(subset=["travel_hours"])
    miss = hits["travel_hours"] - hits[column]
    yearly = miss.groupby(hits["launch"].dt.year).agg(["mean", "size"])
    return {
        "n": len(hits),
        "mean_error": float(miss.abs().mean()),
        "bias": float(miss.mean()),
        "bias_by_year": {
            int(str(y)): {"bias": round(float(r["mean"]), 1), "n": int(r["size"])}
            for y, r in yearly.iterrows()
        },
    }


def report(frame: pd.DataFrame, names: list[str], reference: str) -> dict[str, Any]:
    """All scores for a walk-forward table, overall and on the close calls."""
    settled = frame.dropna(subset=["arrived"])
    truth = settled["arrived"].to_numpy(float)
    low, high = config.CLOSE_CALL
    # Close calls are picked by the reference model, so every model faces the same ones.
    close = settled[reference].between(low, high).to_numpy()
    out: dict[str, Any] = {"from": str(settled["launch"].min()), "to": str(settled["launch"].max())}
    out["models"] = {
        name: {
            "all": score(settled[name].to_numpy(), truth),
            "close_calls": score(settled[name].to_numpy()[close], truth[close]),
        }
        for name in names
    }
    out["against_reference"] = {
        name: paired_change(settled, name, reference) for name in names if name != reference
    }
    out["travel"] = travel_scores(settled)
    hits = settled.dropna(subset=["travel_hours"])
    inside = hits["travel_hours"].between(hits["travel_low"], hits["travel_high"])
    out["travel"]["inside_80_percent_window"] = float(inside.mean())
    out["travel_without_shift"] = travel_scores(settled, "travel_fixed")
    return out
