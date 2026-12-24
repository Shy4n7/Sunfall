"""Command line. Exit code 0 means done, 1 means something is wrong, 2 means held back."""

from __future__ import annotations

import argparse
import logging
import os
import sys
from datetime import UTC, datetime

import pandas as pd
import uvicorn

from earthfall import daily, monitor, pipeline, snapshot
from earthfall.api import create_app
from earthfall.config import Paths
from earthfall.donki import DonkiClient, DonkiError
from earthfall.models import KINDS
from earthfall.notify import Issues
from earthfall.registry import Registry, RegistryError

HELD_BACK = 2


def _now() -> pd.Timestamp:
    return pd.Timestamp(datetime.now(UTC).replace(tzinfo=None))


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="earthfall", description=__doc__)
    steps = parser.add_subparsers(dest="step", required=True)
    ingest = steps.add_parser("ingest", help="save the latest DONKI records")
    ingest.add_argument("--days", type=int, default=45, choices=range(1, 60), metavar="1-59")
    steps.add_parser("build", help="turn raw records into clean tables")
    steps.add_parser("evaluate", help="walk forward through the past and score every model")
    train = steps.add_parser("train", help="train a version, and make it live if it passes")
    train.add_argument("--kind", choices=sorted(KINDS), default="formula")
    predict = steps.add_parser("predict", help="forecast the CMEs still on their way")
    predict.add_argument(
        "--as-of", type=pd.Timestamp, default=None, help="replay the data known at this UTC time"
    )
    export = steps.add_parser("export", help="write the files the page reads")
    export.add_argument("--as-of", type=pd.Timestamp, default=None, help="as in predict")
    serve = steps.add_parser("serve", help="run the API and the page")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    steps.add_parser("run", help="everything the schedule does, once")
    steps.add_parser("notify", help="turn the alarms of the last run into GitHub issues")
    steps.add_parser("rollback", help="go back to the previous live version")
    steps.add_parser("status", help="show the versions and which one is live")
    return parser


def _run(args: argparse.Namespace, paths: Paths) -> int:
    if args.step == "ingest":
        pipeline.ingest(paths, DonkiClient(), _now(), args.days)
    elif args.step == "build":
        pipeline.build(paths)
    elif args.step == "evaluate":
        result = pipeline.write_report(paths, pipeline.backtest(paths))
        rows = {name: scores["all"] for name, scores in result["models"].items()}
        print(pd.DataFrame(rows).T.round(4).to_string())
        close = {name: scores["close_calls"] for name, scores in result["models"].items()}
        print("\nclose calls\n" + pd.DataFrame(close).T.round(4).to_string())
        print("\narrival times")
        for label, key in (("shifted", "travel"), ("not shifted", "travel_without_shift")):
            travel = result[key]
            print(f"{label:<12} error {travel['mean_error']:.1f} h, bias {travel['bias']:+.1f} h")
    elif args.step == "train":
        frame = pd.read_parquet(paths.reports / "backtest.parquet")
        name = pipeline.train(paths, args.kind, _now())
        decision = pipeline.promote(paths, name, frame)
        for check in decision.checks:
            print(f"{'pass' if check.passed else 'FAIL'}  {check.name}: {check.detail}")
        print(f"{name} is {'live' if decision.ship else 'held back'}")
        return 0 if decision.ship else HELD_BACK
    elif args.step == "predict":
        table = pipeline.predict(paths, args.as_of or _now())
        shown = table.drop(columns=["lat", "lon", "half_width", "speed"])
        print(shown.to_string(index=False, float_format="%.2f"))
    elif args.step == "export":
        for path in snapshot.export(paths, args.as_of or _now()):
            print(path)
    elif args.step == "serve":
        uvicorn.run(create_app(paths), host=args.host, port=args.port)
    elif args.step == "run":
        done = daily.run(
            paths, DonkiClient(), _now(), os.environ.get("GITHUB_EVENT_NAME", "by hand")
        )
        best = max((c.chance_now for c in done.shown.clouds), default=0.0)
        print(f"{len(done.shown.clouds)} CMEs forecast, best chance {best:.0%}")
        print("trained a new version" if done.retrained else "no training due")
        print("\n".join(f"alarm: {a.name}: {a.text}" for a in done.alarms) or "no alarms")
    elif args.step == "notify":
        Issues(os.environ["GITHUB_REPOSITORY"], os.environ["GITHUB_TOKEN"]).sync(
            monitor.load(paths.alarms)
        )
    elif args.step == "rollback":
        print(f"{Registry(paths.models).rollback()} is live again")
    elif args.step == "status":
        registry = Registry(paths.models)
        for name in registry.versions():
            manifest = registry.load(name).manifest
            mark = "live" if name == registry.live() else "    "
            print(f"{mark}  {name}  {manifest['kind']:<10} {manifest['made_at']}")
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    # httpx logs full addresses, and those can hold the API key.
    logging.getLogger("httpx").setLevel(logging.WARNING)
    args = _parser().parse_args(argv)
    try:
        return _run(args, Paths())
    except (DonkiError, RegistryError, RuntimeError, FileNotFoundError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
