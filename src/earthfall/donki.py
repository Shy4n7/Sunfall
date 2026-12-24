"""Reads NASA's DONKI database and keeps an untouched copy of every answer."""

from __future__ import annotations

import gzip
import json
import os
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

ENDPOINTS = ("CME", "IPS")
# Not used by the forecast, only fetched for studies.
OTHERS = ("WSAEnlilSimulations", "GST", "FLR", "HSS")
WITH_KEY = "https://api.nasa.gov/DONKI"
WITHOUT_KEY = "https://kauai.ccmc.gsfc.nasa.gov/DONKI/WS/get"
RETRY_STATUS = frozenset({429, 500, 502, 503, 504})


class DonkiError(RuntimeError):
    """The feed could not be read. The caller must not treat this as 'no CMEs'."""


class DonkiClient:
    """Small client with retries. Uses api.nasa.gov when NASA_API_KEY is set."""

    def __init__(
        self,
        http: httpx.Client | None = None,
        api_key: str | None = None,
        attempts: int = 4,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._key = api_key if api_key is not None else os.environ.get("NASA_API_KEY", "")
        self._base = WITH_KEY if self._key else WITHOUT_KEY
        self._http = http or httpx.Client(timeout=60.0, follow_redirects=True)
        self._attempts = attempts
        self._sleep = sleep

    def fetch(self, endpoint: str, start: str, end: str) -> list[dict[str, Any]]:
        if endpoint not in ENDPOINTS + OTHERS:
            raise ValueError(f"unknown endpoint: {endpoint}")
        params = {"startDate": start, "endDate": end}
        if self._key:
            params["api_key"] = self._key
        reason = ""
        for attempt in range(self._attempts):
            if attempt:
                self._sleep(2.0**attempt)
            try:
                answer = self._http.get(f"{self._base}/{endpoint}", params=params)
            except httpx.TransportError as error:
                reason = type(error).__name__
                continue
            if answer.status_code in RETRY_STATUS:
                reason = f"status {answer.status_code}"
                continue
            if answer.status_code != 200:
                # The address is left out because it can hold the key.
                raise DonkiError(f"{endpoint}: status {answer.status_code}")
            if not answer.content.strip():
                return []
            try:
                body = answer.json()
            except json.JSONDecodeError as error:
                raise DonkiError(f"{endpoint}: answer is not JSON") from error
            if not isinstance(body, list):
                raise DonkiError(f"{endpoint}: expected a list, got {type(body).__name__}")
            return body
        raise DonkiError(f"{endpoint}: gave up after {self._attempts} tries ({reason})")


def save_raw(folder: Path, endpoint: str, start: str, end: str, body: list[dict[str, Any]]) -> Path:
    """Write one answer as it came. Files are never changed afterwards."""
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S%fZ")
    path = folder / f"{endpoint}_{start}_{end}__{stamp}.json.gz"
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    with gzip.open(part, "wt", encoding="utf-8") as out:
        json.dump(body, out)
    part.replace(path)
    return path


def load_raw(folders: list[Path], endpoint: str) -> list[dict[str, Any]]:
    """All saved records of one endpoint, oldest file first."""
    records: list[dict[str, Any]] = []
    files = [f for folder in folders for f in folder.glob(f"{endpoint}_*.json.gz")]
    for path in sorted(files, key=lambda f: f.name.split("__")[-1]):
        with gzip.open(path, "rt", encoding="utf-8") as src:
            records.extend(json.load(src))
    return records
