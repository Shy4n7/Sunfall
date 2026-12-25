# Sunfall

Will this solar storm cloud reach Earth, and when?

The Sun throws out clouds of plasma called coronal mass ejections (CMEs). Most miss us. This project reads NASA's records, gives each new CME a chance of reaching Earth and a time window, and lowers that chance when the CME is overdue.

**Experimental. For official forecasts, use [NOAA's Space Weather Prediction Center](https://www.swpc.noaa.gov/).**

## How well it does

Tested the way it would have been used: retrained every quarter on what was known that day, then scored on the CMEs that came next. January 2013 to December 2026, 4,085 CMEs, 513 arrivals.

| Model | Brier score (lower is better) | AUC | Calls right |
|---|---|---|---|
| Same chance for every CME | 0.110 | 0.455 | 87.4% |
| **Formula (live)** | **0.061** | **0.931** | **91.2%** |
| Boosted trees | 0.061 | 0.925 | 91.5% |

- Always saying "miss" is right 87.4% of the time, so calls right is a weak score. The Brier score is the one that decides.
- The trees are not clearly better than the formula: Brier change +0.0004 [-0.0012, +0.0022]. The simpler model stays live.
- On close calls (chance 25% to 75%) the formula is right 58% of the time. These are the CMEs that direction, width and speed cannot settle.
- Arrival times are off by 15.0 hours on average. The 80% window holds 79% of arrivals.

## Drift, and what was done about it

CMEs of the same launch speed have reached Earth sooner since 2020 than in the decade before. A timing model that treats all years alike runs 5.4 hours late on arrivals since 2020. This one is shifted by the median error of the last year's arrivals, which leaves 1.1 hours and lowers the average error from 14.7 to 14.2 hours (375 arrivals).

## How it works

```
NASA DONKI ──> raw files, never changed ──┐
                                          ├──> clean tables ──> train ──> gate ──> live model ──> forecast
published history (2010 to July 2026) ────┘         │                      ▲
                                                    └──> walk-forward test ┘
```

| Step | Command | What it does |
|---|---|---|
| Collect | `sunfall ingest` | Saves every new or edited record of the last 45 days as it came |
| Clean | `sunfall build` | Checks every row, quarantines broken ones with a reason |
| Test | `sunfall evaluate` | Walks forward through the past and scores each model |
| Train | `sunfall train` | Trains a version. It goes live only if it passes the gate |
| Forecast | `sunfall predict` | Lists the CMEs still on their way |
| Show | `sunfall serve` | Runs the API and the page |
| All of it | `sunfall run` | What the schedule does three times a day |
| Undo | `sunfall rollback` | Puts the previous live version back |

## The API and the page

`uv run sunfall serve`, then open http://127.0.0.1:8000. The API describes itself at `/docs`.

| Address | Answer |
|---|---|
| `GET /v1/forecast` | Every recent CME, its chance and its window |
| `GET /v1/replays/2024-05-10` | A past forecast made with only what was known then, and what happened |
| `GET /v1/scores` | How often forecasts like these were right |
| `GET /v1/record` | How the forecasts given so far turned out |
| `GET /v1/nasa` | Sunfall against NASA's own model on the same new CMEs |
| `GET /v1/control` | What the pipeline did, what it watches, and what a fault would look like |
| `GET /v1/model` | The live version and the hash of the data it learned from |
| `POST /v1/what-if` | The chance of an invented CME |
| `GET /v1/watch` | Speed, errors, and how strange the questions are, over the last hour |
| `GET /metrics` | The same requests for Prometheus |
| `GET /health/ready` | 503 when the records were not read for 24 hours, or no model is live |

The page shows a day it got right and its most confident mistake. `control.html` is the control room, written for people who know nothing about solar storms: a live map of the clouds, when each would arrive, lamps that say OK or Problem, a log, how fast it answers and how often it is right. Every screen has a "?" that explains the idea behind it, such as what a 23% chance means. Its switches plant faults and pass them through the real alarm code, including one that gets past it. It reads plain files, so `sunfall export` is enough to host it anywhere without a server.

## Watching the API

The control room's API screen refreshes every 5 seconds while the API runs. It watches two things:

- **The service:** share of failed and refused requests, and the time 19 in 20 requests stay under.
- **The model:** whether the clouds it is asked about look like those it learned from, how many lie outside anything it has seen, and how its answers spread against training.

`python scripts/load.py http://127.0.0.1:8000 mytest 200 widths` sends clouds that are twice too wide, and the widths alarm should ring. `units` sends speeds in the wrong unit. Test traffic is kept apart from real traffic. A row holds the time, address pattern, speed, outcome and the cloud asked about, nothing about the caller, for 7 days.

On two shared cores it answered 185 forecasts a second, 19 in 20 within 46 ms.

These alarms show on the page and in `/metrics`. They do not open GitHub issues, because the API is not hosted yet.

```bash
docker build -t sunfall . && docker run --rm -p 8000:8000 sunfall
```

## Running by itself

`.github/workflows/forecast.yml` runs three times a day (01:17, 09:17 and 17:17 UTC): collect, forecast, write down, check. GitHub starts it late when it is busy and sometimes skips one. An open control room looks for new numbers every three minutes. Once a week it also trains a new version, which goes live only if it passes the gate.

- **Everything it writes goes to the `state` branch**, one commit per run. So every forecast has a time on it, given before the outcome was known.
- **Only the first forecast of each CME counts** in the live record. Later, wiser ones do not improve it. CMEs already flying when the log began are left out.
- **NASA's own model is logged beside it**, and the two are scored on the same new CMEs. The rules were written first, and no winner is named before 30 arrivals: [docs/nasa.md](docs/nasa.md).
- **The page is published after every run.** When GitHub Pages is on for this repo (Settings, Pages, Source: GitHub Actions), each run puts the page and the control room at [shy4n7.github.io/Sunfall](https://shy4n7.github.io/Sunfall/). While Pages is off that step is skipped.
- **Alarms become GitHub issues**, and close by themselves. Each was tried on 12 years of past data and against planted faults: [docs/alarms.md](docs/alarms.md).

## The gate

A new version goes live only if all of these hold on the last three years:

1. The data passes its health checks.
2. It clearly beats giving every CME the same chance.
3. Its stated chances match what happened (gap of 0.05 at most).
4. It expects about the right number of arrivals.
5. Its arrival times are within 6 hours on average.
6. A different kind of model must be clearly better than the live kind. A retrain of the same kind must not make forecasts jump.

## No peeking at the future

Every fact carries the time it was filed. `as_of(moment)` returns only what was known then: the latest measurement so far, and a label only once it was settled. The tests scramble everything filed after a date and check that no earlier forecast changes.

## Run it

Needs Python 3.12 or newer and [uv](https://docs.astral.sh/uv/). No key is needed for this part: the history and a sample of recent NASA records are in the repo.

```bash
uv sync --locked --extra dev
uv run sunfall build
uv run sunfall evaluate
uv run sunfall train
uv run sunfall predict --as-of 2026-12-24T12:00
uv run pytest
```

To collect live records through api.nasa.gov, set `NASA_API_KEY` to your own [free key](https://api.nasa.gov/).

## Limits

- **Labels come from two places.** The history uses a catalogue built from several lists. Newer CMEs use NASA's own links, which can miss some arrivals.
- **The history has no filing times.** Cautious delays are assumed: 24 hours for measurements, 48 hours for arrivals.
- **The history holds final, revised measurements.** Live forecasts start from the first ones, so live scores may be a little lower.
- **About a quarter of new CMEs have no direction in NASA's records.** They cannot be forecast.
- **Chances under 25% run too high.** The history leaves out many small CMEs that NASA lists, and most of those miss. On NASA's full list, 2016 to 2026, clouds given 10% to 25% came 7% of the time. From 25% up the chances fit: 36% said and 35% came, 82% and 78%, 94% and 97%. Two repairs were tried and both failed rules set beforehand: [studies/full_list](studies/full_list/README.md).
- Because of those easy misses, live scores will look better than the backtest above.
- Two CMEs that meet on the way are treated as if they were alone.

## Data

- `data/history`: made by `scripts/make_history.py` from the CME arrival catalogue of M. Nedal, H. Shalaby, A. Mahrous, D. Long, C. Cuddy and P. Gallagher (2026), [doi.org/10.5281/zenodo.23785224](https://doi.org/10.5281/zenodo.23785224), released under the MIT licence, copied in [data/history/LICENSE-cmeicme.txt](data/history/LICENSE-cmeicme.txt). Columns were selected and renamed.
- `data/seed`: public records from [NASA's DONKI database](https://kauai.ccmc.gsfc.nasa.gov/DONKI/), May to December 2026.

More on the choices made: [docs/design.md](docs/design.md).

## Licence

The code is under the [MIT licence](LICENSE). The fonts in `site/fonts` keep their own licences, which sit beside them.
