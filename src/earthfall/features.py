"""The only place where measurements become model inputs.

Training and live forecasts both call these functions, so they cannot drift apart.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from earthfall.geometry import aim_angle, earth_latitude

INPUTS = ["launch", "lat", "lon", "half_width", "speed"]
ARRIVAL_FEATURES = ["aim", "aim_sq", "half_width_40", "log_speed", "log_speed_aim"]
TRAVEL_FEATURES = ["inverse_speed", "speed_1000", "aim", "aim_sq", "half_width_40"]


def build_features(cmes: pd.DataFrame) -> pd.DataFrame:
    """Turn direction, width and speed into the numbers the models use."""
    missing = [c for c in INPUTS if c not in cmes.columns]
    if missing:
        raise ValueError(f"missing input columns: {missing}")
    aim = (
        aim_angle(
            cmes["lat"].to_numpy(float),
            cmes["lon"].to_numpy(float),
            earth_latitude(cmes["launch"]),
        )
        / 60.0
    )
    speed = cmes["speed"].to_numpy(float)
    log_speed = np.log2(speed / 600.0)
    return pd.DataFrame(
        {
            "aim": aim,
            "aim_sq": aim**2,
            "half_width_40": cmes["half_width"].to_numpy(float) / 40.0,
            "log_speed": log_speed,
            "log_speed_aim": log_speed * aim,
            "inverse_speed": 1000.0 / speed,
            "speed_1000": speed / 1000.0,
        },
        index=cmes.index,
    )
