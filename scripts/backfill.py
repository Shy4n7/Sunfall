"""Fetch every DONKI record since 2010, one file per 59 days. Safe to stop and start again.

Usage: python scripts/backfill.py <folder>   (needs NASA_API_KEY)
"""

import logging
import sys
import time
from pathlib import Path

import pandas as pd

from earthfall.donki import DonkiClient, DonkiError, save_raw

KINDS = ("CME", "IPS", "WSAEnlilSimulations", "GST", "HSS")
DAYS = 59  # NASA refuses more than 60 at once
FIRST = "2010-04-01"


def main(folder: Path) -> int:
    logging.getLogger("httpx").setLevel(logging.WARNING)
    client = DonkiClient(attempts=6)
    today = pd.Timestamp.now("UTC").tz_localize(None).normalize()
    failed = 0
    for begin in pd.date_range(FIRST, today, freq=f"{DAYS}D"):
        end = min(begin + pd.Timedelta(days=DAYS - 1), today)
        start, stop = f"{begin:%Y-%m-%d}", f"{end:%Y-%m-%d}"
        counts = []
        for kind in KINDS:
            if any(folder.glob(f"{kind}_{start}_{stop}__*")):
                continue
            try:
                body = client.fetch(kind, start, stop)
            except DonkiError as error:
                print(f"{start} {error}", flush=True)
                failed += 1
                continue
            save_raw(folder, kind, start, stop, body)
            counts.append(f"{kind} {len(body)}")
            time.sleep(1)
        print(start, ", ".join(counts), flush=True)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1])))
