"""Where Earth sits as seen from the Sun, and how far off a CME is aimed."""

from __future__ import annotations

import numpy as np
import pandas as pd

_J2000 = pd.Timestamp("2000-01-01 12:00")


def earth_latitude(times: pd.Series | pd.DatetimeIndex) -> np.ndarray:
    """Heliographic latitude of Earth (B0) in degrees. Low precision, good to about 0.1 degree."""
    days = (pd.DatetimeIndex(times) - _J2000).total_seconds().to_numpy() / 86400.0
    anomaly = np.radians(357.528 + 0.9856003 * days)
    longitude = 280.460 + 0.9856474 * days + 1.915 * np.sin(anomaly) + 0.020 * np.sin(2 * anomaly)
    node = 75.76 + 1.397 * days / 36525.0
    sine = np.sin(np.radians(longitude - node)) * np.sin(np.radians(7.25))
    return np.degrees(np.arcsin(sine))


def aim_angle(lat: np.ndarray, lon: np.ndarray, earth_lat: np.ndarray) -> np.ndarray:
    """Angle in degrees between a CME's direction and the direction of Earth (longitude 0)."""
    a, b, c = np.radians(lat), np.radians(lon), np.radians(earth_lat)
    cosine = np.sin(a) * np.sin(c) + np.cos(a) * np.cos(c) * np.cos(b)
    return np.degrees(np.arccos(np.clip(cosine, -1.0, 1.0)))
