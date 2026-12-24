"""The web API. It reads what the pipeline wrote and never trains or changes anything."""

from __future__ import annotations

import re
import sqlite3
import threading
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Annotated, Literal, cast

import pandas as pd
from fastapi import FastAPI, HTTPException, Path, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    CollectorRegistry,
    Counter,
    Histogram,
    generate_latest,
)
from pydantic import BaseModel, ConfigDict, Field

from earthfall import __version__, config, control, daily, pipeline, record, snapshot
from earthfall.control import Control
from earthfall.nasa import Duel
from earthfall.record import LiveRecord
from earthfall.registry import RegistryError
from earthfall.snapshot import Scores, Shape, Snapshot
from earthfall.tables import Tables, as_of
from earthfall.traffic import KEEP_DAYS, REAL, TEST_NAME, Asked, Traffic, Watch, watch

KEEP_SECONDS = 60.0


class WhatIf(BaseModel):
    """An invented CME. The limits are the ones real records must meet."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    lat: float = Field(ge=-90, le=90)
    lon: float = Field(ge=-180, le=180)
    half_width: float = Field(ge=config.HALF_WIDTH_RANGE[0], le=config.HALF_WIDTH_RANGE[1])
    speed: float = Field(ge=config.SPEED_RANGE[0], le=config.SPEED_RANGE[1])


class WhatIfAnswer(BaseModel):
    model: str
    chance: float = Field(ge=0, le=1)
    hours: float = Field(description="most likely travel time, if it comes at all")
    hours_low: float
    hours_high: float


class ModelCard(BaseModel):
    version: str
    kind: str
    made_at: datetime
    cmes: int
    arrivals: int
    data_sha256: str
    code_commit: str


class Ready(BaseModel):
    status: Literal["ready", "not ready"]
    reasons: list[str]


def _now() -> pd.Timestamp:
    return pd.Timestamp(datetime.now(UTC).replace(tzinfo=None))


class _Kept[T]:
    """Holds one answer for a minute, so many visitors cost the same as one."""

    def __init__(self, make: Callable[[], T]) -> None:
        self._make = make
        self._lock = threading.Lock()
        self._until = 0.0
        self._value: T | None = None

    def get(self) -> T:
        with self._lock:
            if self._value is None or time.monotonic() >= self._until:
                self._value = self._make()
                self._until = time.monotonic() + KEEP_SECONDS
            return self._value


def create_app(
    paths: config.Paths | None = None, clock: Callable[[], pd.Timestamp] = _now
) -> FastAPI:
    paths = paths or config.Paths()
    app = FastAPI(
        title="Earthfall",
        version=__version__,
        summary="Will this solar storm cloud reach Earth, and when?",
        description="Experimental. For official forecasts, use https://www.swpc.noaa.gov/.",
    )
    app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["GET", "POST"])
    kept_now = _Kept(lambda: snapshot.now(paths, clock()))
    kept_scores = _Kept(lambda: snapshot.scores(paths))
    kept_record = _Kept(
        lambda: record.summary(record.read(paths.log), as_of(Tables.load(paths.clean), clock()))
    )
    kept_duel = _Kept(lambda: record.duel(paths, as_of(Tables.load(paths.clean), clock())))
    kept_control = _Kept(
        lambda: control.build(paths, Tables.load(paths.clean), clock(), daily.gauges)
    )
    kept_model = _Kept(lambda: pipeline.live_version(paths))

    def keep_replay(moment: str) -> _Kept[Snapshot]:
        return _Kept(lambda: snapshot.replay(paths, cast(pd.Timestamp, pd.Timestamp(moment))))

    def what_it_learned_from() -> pd.DataFrame:
        model = kept_model.get()
        moment = cast(pd.Timestamp, pd.Timestamp(model.manifest["known_as_of"]))
        rows = as_of(Tables.load(paths.clean), moment).dropna(subset=["arrived"])
        return rows.assign(chance=model.arrival.predict(rows))

    kept_sample = _Kept(lambda: snapshot.sample(as_of(Tables.load(paths.clean), clock())))
    kept_learned = _Kept(what_it_learned_from)
    kept_replays = {name: keep_replay(moment) for name, moment in config.REPLAYS.items()}

    # Prometheus scrapes these. The page reads the same requests from `traffic`.
    numbers = CollectorRegistry()
    counted = Counter(
        "earthfall_requests", "Requests answered", ["route", "status"], registry=numbers
    )
    timed = Histogram(
        "earthfall_request_seconds",
        "Time to answer",
        ["route"],
        buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5),
        registry=numbers,
    )
    said = Histogram(
        "earthfall_chance",
        "Chances given to CMEs people asked about",
        ["model"],
        buckets=[i / 10 for i in range(1, 11)],
        registry=numbers,
    )
    traffic = Traffic(paths.traffic, clock=lambda: clock().timestamp())

    @app.middleware("http")
    async def watch_requests(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        began, status = time.perf_counter(), 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            seconds = time.perf_counter() - began
            # The route's pattern, never the address asked for: those can be anything.
            route = getattr(request.scope.get("route"), "path", None)
            if route and route.startswith("/v1/") and route != "/v1/watch":
                test = request.headers.get("x-test", "")
                kind = f"test:{test}" if re.fullmatch(TEST_NAME, test) else REAL
                asked = getattr(request.state, "asked", None)
                if kind == REAL:
                    counted.labels(route, str(status)).inc()
                    timed.labels(route).observe(seconds)
                    if asked:
                        said.labels(asked.model).observe(asked.chance)
                try:
                    await run_in_threadpool(traffic.add, kind, route, status, seconds * 1e3, asked)
                except sqlite3.Error as error:
                    pipeline.log.error("could not write down a request: %s", error)

    @app.exception_handler(pipeline.NoLiveModelError)
    @app.exception_handler(RegistryError)
    @app.exception_handler(FileNotFoundError)
    def not_ready(_: Request, error: Exception) -> JSONResponse:
        # File paths stay out of the answer. The details are in the log.
        pipeline.log.error("%s: %s", type(error).__name__, error)
        return JSONResponse({"detail": "no usable model or data yet"}, status_code=503)

    @app.get("/v1/forecast")
    def get_forecast() -> Snapshot:
        """Every recent CME that has not reached Earth yet, most likely first."""
        return kept_now.get()

    @app.get("/v1/replays")
    def list_replays() -> list[str]:
        """Past days that can be looked at again."""
        return list(kept_replays)

    @app.get("/v1/replays/{day}")
    def get_replay(day: Annotated[str, Path(examples=["2024-05-10"])]) -> Snapshot:
        """A past forecast made with only what was known then, and what happened next."""
        if day not in kept_replays:
            raise HTTPException(404, f"choose one of: {', '.join(kept_replays)}")
        return kept_replays[day].get()

    @app.get("/v1/scores")
    def get_scores() -> Scores:
        """How often forecasts like these were right."""
        return kept_scores.get()

    @app.get("/v1/record")
    def get_record() -> LiveRecord:
        """How the forecasts given so far turned out."""
        if not any(paths.log.glob("*.jsonl")):
            raise HTTPException(404, "no forecast has been written down yet")
        return kept_record.get()

    @app.get("/v1/nasa")
    def get_duel() -> Duel:
        """Earthfall against NASA's own model on the same new CMEs."""
        duel = kept_duel.get()
        if duel is None:
            raise HTTPException(404, "nothing to compare yet")
        return duel

    @app.get("/v1/control")
    def get_control() -> Control:
        """What the pipeline did, what it watches, and what a fault would look like."""
        return kept_control.get()

    @app.get("/v1/model")
    def get_model() -> ModelCard:
        """The version that is live, and exactly what it was made from."""
        return ModelCard.model_validate(kept_model.get().manifest)

    @app.post("/v1/what-if")
    def what_if(cloud: WhatIf, request: Request) -> WhatIfAnswer:
        """Ask the live model about an invented CME."""
        model = kept_model.get()
        row = pd.DataFrame([cloud.model_dump() | {"launch": clock()}])
        hours = model.travel.predict(row)
        low, high = model.travel.interval(hours)
        chance = round(float(model.arrival.predict(row)[0]), 4)
        request.state.asked = Asked(model=model.name, chance=chance, **cloud.model_dump())
        return WhatIfAnswer(
            model=model.name,
            chance=chance,
            hours=round(float(hours[0]), 1),
            hours_low=round(float(low[0]), 1),
            hours_high=round(float(high[0]), 1),
        )

    @app.get("/v1/watch")
    def get_watch(
        test: Annotated[str | None, Query(pattern=TEST_NAME)] = None,
        minutes: Annotated[int, Query(ge=5, le=KEEP_DAYS * 1440)] = 60,
    ) -> Watch:
        """How fast this API answers, what fails, and how strange the questions are."""
        kind = f"test:{test}" if test else REAL
        name = kept_model.get().name
        return watch(traffic, kind, minutes, clock(), name, kept_learned.get())

    @app.get("/metrics", include_in_schema=False)
    def get_metrics() -> Response:
        return Response(generate_latest(numbers), media_type=CONTENT_TYPE_LATEST)

    @app.get("/health/live")
    def is_alive() -> dict[str, str]:
        """The program answers. A host should restart it if this fails."""
        return {"status": "alive"}

    @app.get("/health/ready")
    def is_ready(response: Response) -> Ready:
        """The forecast can be trusted to be current. Restarting would not fix it if not."""
        reasons = []
        try:
            if kept_now.get().stale:
                reasons.append(f"records not read for over {config.STALE_AFTER_HOURS:.0f} hours")
        except (pipeline.NoLiveModelError, RegistryError):
            reasons.append("no usable live model")
        except FileNotFoundError:
            reasons.append("no data yet")
        response.status_code = 503 if reasons else 200
        return Ready(status="not ready" if reasons else "ready", reasons=reasons)

    @app.get("/data/{name}.json", include_in_schema=False)
    def page_data(name: str) -> Snapshot | Scores | LiveRecord | Duel | Control | list[Shape]:
        """The page asks for the same files whether it is hosted here or as plain files."""
        if name == "now":
            return kept_now.get()
        if name == "scores":
            return kept_scores.get()
        if name == "record":
            return get_record()
        if name == "nasa":
            return get_duel()
        if name == "control":
            return get_control()
        if name == "sample":
            return kept_sample.get()
        return get_replay(name)

    if (paths.site / "index.html").exists():
        app.mount("/", StaticFiles(directory=paths.site, html=True), name="page")
    return app
