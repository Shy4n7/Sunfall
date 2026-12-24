"""Decides whether a trained model may go live. Written down once, applied to every model."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import pandas as pd

from earthfall.evaluate import paired_change, score, travel_scores

# A retrain of the live kind may move the average chance by this much and no more.
MAX_JUMP = 0.05
MAX_CALIBRATION_GAP = 0.05
EXPECTED_OVER_SEEN = (0.75, 1.33)
MAX_TRAVEL_BIAS_HOURS = 6.0


@dataclass(frozen=True)
class Check:
    name: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class Decision:
    ship: bool
    checks: list[Check]

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def decide(
    frame: pd.DataFrame,
    candidate: str,
    live: str | None,
    problems: list[str],
    jump: float | None = None,
) -> Decision:
    """`frame` is a recent walk-forward table with one column of chances per model kind.

    `jump` is the average change in chance between the live model and a retrain of the same kind.
    """
    settled = frame.dropna(subset=["arrived"])
    result = score(settled[candidate].to_numpy(), settled["arrived"].to_numpy(float))
    checks = [Check("data is healthy", not problems, "; ".join(problems) or "no problems")]

    simple = paired_change(settled, candidate, "base_rate")
    checks.append(
        Check(
            "beats the same chance for everyone",
            simple["high"] < 0,
            f"Brier change {simple['change']:+.4f} [{simple['low']:+.4f}, {simple['high']:+.4f}]",
        )
    )
    gap = result["calibration_gap"]
    checks.append(
        Check("chances are honest", gap <= MAX_CALIBRATION_GAP, f"calibration gap {gap:.3f}")
    )
    ratio = result["expected_over_seen"]
    checks.append(
        Check(
            "expects about the right number of arrivals",
            EXPECTED_OVER_SEEN[0] <= ratio <= EXPECTED_OVER_SEEN[1],
            f"expected over seen {ratio:.2f}",
        )
    )
    bias = travel_scores(settled)["bias"]
    checks.append(
        Check(
            "arrival times have not drifted",
            abs(bias) <= MAX_TRAVEL_BIAS_HOURS,
            f"arrivals come {bias:+.1f} h from the forecast on average",
        )
    )
    if live is not None and live != candidate:
        change = paired_change(settled, candidate, live)
        checks.append(
            Check(
                f"clearly better than the live kind ({live})",
                change["high"] < 0,
                f"Brier change {change['change']:+.4f} "
                f"[{change['low']:+.4f}, {change['high']:+.4f}]",
            )
        )
    if jump is not None:
        checks.append(
            Check("forecasts do not jump", jump <= MAX_JUMP, f"average change {jump:.3f}")
        )
    return Decision(all(c.passed for c in checks), checks)
