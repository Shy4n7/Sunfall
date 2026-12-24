# NASA's full list since 2010

10,521 CMEs fetched from DONKI, 8,639 with a direction. Tested on the 6,571 launched from 2016 to December 2026, of which NASA linked 411 to an arrival.

| | Now | Trained on the full list | Now, with a correction |
|---|---|---|---|
| Brier score | 0.0329 | 0.0322 | 0.0329 |
| Change, 95% range | | -0.0018 to +0.0006 | -0.0012 to +0.0012 |
| Change on close calls | | -0.008 to +0.015 | +0.001 to +0.022 |
| Arrivals expected (411 came) | 558 | 368 | 374 |
| Arrival times off by | 12.1 h | 12.4 h | 12.1 h |

**Neither replaced the live version.** The rules were written first: [RULES.md](RULES.md), [RULES2.md](RULES2.md). Training on the full list missed two of its four, and with the other catalogue's arrivals as truth it was clearly worse. The correction fixed the totals but made the close calls worse.

**What was learned**
- From 25% up, the live chances fit what happened. Below that they are too high. The page and the honesty alarm now say and know this.
- NASA files a usable measurement a median of 13 hours after launch, and an arrival about 50 hours after it happens. The history assumes 24 and 48.
- NASA's list and the published catalogue disagree on 105 of the 393 arrivals that either has, among CMEs found in both. No forecast can score perfectly against both.

The records are in the `nasa-history` branch. To repeat: check it out as a folder, then run `test.py <folder>`, `correct.py <folder>` and `for_the_page.py`.
