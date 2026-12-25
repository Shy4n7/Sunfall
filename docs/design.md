# Design

## Goal
A forecast service that stays honest while it runs by itself. Anyone should be able to see what it said, what it knew, and how often it was right.

## Not goals
- Beating the models that agencies run.
- Showing off tools. No Kubernetes, no feature store, no streaming: about 4 new CMEs are recorded per day.

## Choices

| Question | Chosen | Also considered | Why |
|---|---|---|---|
| Live model | Logistic formula | Boosted trees | Same score within error, and its six numbers can be read by a person |
| Storage | Files: gzip JSON, Parquet | A database | One writer, a few thousand rows, easy to copy and compare |
| Model store | Folder with hashes and one pointer | MLflow | Nothing to host. Swapping it later touches one file |
| Testing the past | Walk-forward with filing times | Random split | CMEs come in clusters and labels arrive late, so a random split looks too good |
| Uncertainty | Bootstrap over 27-day blocks | Single CMEs | Neighbours share the same Sun |
| Timing drift | Shift by last year's median error | Train on recent years only | Keeps the shape learned from all arrivals |
| API and page | One snapshot shape for both | A separate page backend | They cannot disagree, and the page also works as plain files |
| Old data | Page and `/health/ready` say so | Keep showing the last forecast | An old "nothing is coming" is the most dangerous wrong answer |
| Schedule | GitHub Actions, three times a day | A server with cron | Free, logged, and a failed run sends an email. Fast CMEs take under a day, so once a day is too rare |
| State | A git branch | A database or bucket | The history of commits shows that no forecast was changed later |

## Labels arrive late
Half of the arrivals are filed within about 6 days of launch and nine in ten within about 9. A CME without an arrival counts as a miss after 14 days. If the arrival is filed later, the next build corrects it.

## Failure behaviour
- The feed is down: `ingest` stops with an error after four tries. It never reports "no CMEs". The scheduled run goes on with what it has, and an alarm rings after 24 hours.
- Data fails its checks: no version is trained, and the live one stays.
- A version fails the gate: it is stored with its reasons, exit code 2, and the live one stays.
- A saved model file is changed: it is refused, because its hash no longer fits.

## Next
The page is hosted as plain files on GitHub Pages. The API has no public host yet. The live record and the comparison with NASA fill up by themselves.
