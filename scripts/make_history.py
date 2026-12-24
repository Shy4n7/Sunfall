"""Builds data/history from the published catalogue (Nedal et al. 2026, CC BY 4.0).

Usage: python scripts/make_history.py <folder with cmes_all.csv and cme_icme_pair_table.csv>
Source: https://doi.org/10.5281/zenodo.23785224
"""

import sys
from pathlib import Path

import pandas as pd

NEEDED = ["donki_lat", "donki_lon", "donki_half_width", "donki_speed_3d"]


def main(folder: Path, out: Path) -> None:
    cmes = pd.read_csv(folder / "cmes_all.csv", low_memory=False, parse_dates=["time"])
    links = pd.read_csv(folder / "cme_icme_pair_table.csv", low_memory=False)
    near_earth = links[(links["catalogue_tier"] == "main") & (links["spacecraft"] == "omni")]
    first = near_earth.drop_duplicates("cme_id").set_index("cme_id")
    cmes = cmes[(cmes["time"] >= "2010-06-01") & (cmes["time"] < "2026-08-01")]
    cmes = cmes.dropna(subset=NEEDED).sort_values("time")
    hours = cmes["cme_id"].map(first["transit_h"]).astype(float)
    table = pd.DataFrame(
        {
            "cme_id": cmes["cme_id"],
            "donki_id": cmes["donki_cme_id"],
            "launch": cmes["time"],
            "lat": cmes["donki_lat"],
            "lon": cmes["donki_lon"],
            "half_width": cmes["donki_half_width"],
            "speed": cmes["donki_speed_3d"],
            "arrival": (cmes["time"] + pd.to_timedelta(hours, unit="h")).dt.round("s"),
            "arrival_list": cmes["cme_id"].map(first["association_source"]),
        }
    )
    out.parent.mkdir(parents=True, exist_ok=True)
    table.to_csv(out, index=False, compression={"method": "gzip", "mtime": 0})
    print(f"{len(table)} CMEs, {table['arrival'].notna().sum()} arrivals -> {out}")


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path("data/history/cmes_2010_2026.csv.gz"))
