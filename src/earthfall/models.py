"""The arrival models and the travel time model, all with the same small interface."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, ClassVar, Protocol, Self

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.linear_model import LogisticRegression

from earthfall.features import ARRIVAL_FEATURES, TRAVEL_FEATURES, build_features


class ArrivalModel(Protocol):
    kind: ClassVar[str]

    def fit(self, cmes: pd.DataFrame) -> Self: ...
    def predict(self, cmes: pd.DataFrame) -> np.ndarray: ...
    def save(self, folder: Path) -> Path: ...
    @classmethod
    def load(cls, path: Path) -> Self: ...


def _labelled(cmes: pd.DataFrame) -> pd.DataFrame:
    rows = cmes.dropna(subset=["arrived"])
    if rows["arrived"].nunique() < 2:
        raise ValueError("training needs both arrivals and misses")
    return rows


def _write(path: Path, content: dict[str, Any]) -> Path:
    path.write_text(json.dumps(content, indent=2) + "\n", encoding="utf-8")
    return path


class BaseRate:
    """Gives every CME the same chance. Any model worth running must beat it."""

    kind: ClassVar[str] = "base_rate"

    def __init__(self, rate: float = 0.0) -> None:
        self.rate = rate

    def fit(self, cmes: pd.DataFrame) -> Self:
        self.rate = float(_labelled(cmes)["arrived"].mean())
        return self

    def predict(self, cmes: pd.DataFrame) -> np.ndarray:
        return np.full(len(cmes), self.rate)

    def save(self, folder: Path) -> Path:
        return _write(folder / "model.json", {"rate": self.rate})

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls(**json.loads(path.read_text(encoding="utf-8")))


class Formula:
    """The logistic formula of the paper. Stored as plain numbers anyone can read."""

    kind: ClassVar[str] = "formula"

    def __init__(self, weights: dict[str, float] | None = None) -> None:
        self.weights = weights or {}

    def fit(self, cmes: pd.DataFrame) -> Self:
        rows = _labelled(cmes)
        x = build_features(rows)[ARRIVAL_FEATURES].to_numpy()
        fitted = LogisticRegression(alpha=1e-3, max_iter=5000).fit(x, rows["arrived"])
        self.weights = {"intercept": float(fitted.intercept_[0])} | {
            name: float(w) for name, w in zip(ARRIVAL_FEATURES, fitted.coef_[0], strict=True)
        }
        return self

    def predict(self, cmes: pd.DataFrame) -> np.ndarray:
        x = build_features(cmes)[ARRIVAL_FEATURES].to_numpy()
        z = self.weights["intercept"] + x @ np.array([self.weights[n] for n in ARRIVAL_FEATURES])
        return 1.0 / (1.0 + np.exp(-z))

    def save(self, folder: Path) -> Path:
        return _write(folder / "model.json", self.weights)

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls(json.loads(path.read_text(encoding="utf-8")))


class Boosted:
    """Gradient boosted trees on the same numbers. The machine learning challenger."""

    kind: ClassVar[str] = "boosted"
    columns: ClassVar[list[str]] = ["aim", "half_width_40", "log_speed"]

    def __init__(self, fitted: HistGradientBoostingClassifier | None = None) -> None:
        self.fitted = fitted

    def fit(self, cmes: pd.DataFrame) -> Self:
        rows = _labelled(cmes)
        # Physics sets the directions: a worse aim cannot raise the chance, width cannot lower it.
        self.fitted = HistGradientBoostingClassifier(
            max_iter=120,
            learning_rate=0.05,
            max_leaf_nodes=8,
            min_samples_leaf=25,
            l2_regularization=1.0,
            monotonic_cst=[-1, 1, 0],
            early_stopping=False,
            random_state=0,
        ).fit(build_features(rows)[self.columns].to_numpy(), rows["arrived"])
        return self

    def predict(self, cmes: pd.DataFrame) -> np.ndarray:
        if self.fitted is None:
            raise RuntimeError("model is not fitted")
        return self.fitted.predict_proba(build_features(cmes)[self.columns].to_numpy())[:, 1]

    def save(self, folder: Path) -> Path:
        path = folder / "model.joblib"
        joblib.dump(self.fitted, path)
        return path

    @classmethod
    def load(cls, path: Path) -> Self:
        # Safe only because the registry checks the file's hash before calling this.
        return cls(joblib.load(path))


KINDS: dict[str, type[ArrivalModel]] = {m.kind: m for m in (BaseRate, Formula, Boosted)}


class TravelTime:
    """Hours from launch to Earth, with the spread of past errors around it.

    CMEs of the same launch speed came about 7 hours sooner after 2020 than before. So the
    formula learns from every arrival, and is then shifted by the median error of the last year.
    """

    RECENT_DAYS: ClassVar[int] = 365
    RECENT_MINIMUM: ClassVar[int] = 10

    def __init__(
        self,
        weights: dict[str, float] | None = None,
        errors: list[float] | None = None,
        shift: float = 0.0,
        follow_recent: bool = True,
    ) -> None:
        self.weights = weights or {}
        self.errors = np.sort(np.asarray(errors or [], dtype=float))
        self.shift = shift
        self.follow_recent = follow_recent

    def fit(self, cmes: pd.DataFrame) -> Self:
        rows = cmes.dropna(subset=["travel_hours"])
        if len(rows) < 30:
            raise ValueError(f"travel time needs 30 arrivals, got {len(rows)}")
        x = np.c_[np.ones(len(rows)), build_features(rows)[TRAVEL_FEATURES].to_numpy()]
        solved = np.linalg.lstsq(x, rows["travel_hours"].to_numpy(), rcond=None)[0]
        self.weights = dict(zip(["intercept", *TRAVEL_FEATURES], map(float, solved), strict=True))
        errors = rows["travel_hours"].to_numpy() - x @ solved
        newest = rows["launch"].max() - pd.Timedelta(days=self.RECENT_DAYS)
        recent = errors[(rows["launch"] >= newest).to_numpy()]
        enough = self.follow_recent and len(recent) >= self.RECENT_MINIMUM
        self.shift = float(np.median(recent)) if enough else 0.0
        self.errors = np.sort(errors)
        return self

    def predict(self, cmes: pd.DataFrame) -> np.ndarray:
        x = build_features(cmes)[TRAVEL_FEATURES].to_numpy()
        raw = self.weights["intercept"] + x @ np.array([self.weights[n] for n in TRAVEL_FEATURES])
        return np.clip(raw + self.shift, 12.0, 160.0)

    def still_coming(self, hours_late: np.ndarray) -> np.ndarray:
        """Share of past arrivals that came later than this many hours after their prediction."""
        later = len(self.errors) - np.searchsorted(self.errors, hours_late, side="right")
        return (later + 0.5) / (len(self.errors) + 1.0)

    def interval(self, hours: np.ndarray, share: float = 0.8) -> tuple[np.ndarray, np.ndarray]:
        low, high = np.quantile(self.errors, [(1 - share) / 2, (1 + share) / 2])
        return np.clip(hours + low, 0.0, None), hours + high

    def save(self, folder: Path) -> Path:
        return _write(
            folder / "travel.json",
            {
                "weights": self.weights,
                "shift": self.shift,
                "errors": [round(float(e), 4) for e in self.errors],
            },
        )

    @classmethod
    def load(cls, path: Path) -> Self:
        return cls(**json.loads(path.read_text(encoding="utf-8")))


def update_for_waiting(chance: np.ndarray, still_coming: np.ndarray) -> np.ndarray:
    """Bayes: a CME that has not come yet is less likely to come at all."""
    waiting = chance * still_coming
    return waiting / (waiting + 1.0 - chance)
