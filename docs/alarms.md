# Alarms

An alarm that rings for nothing gets ignored, and one that never rings is decoration. So each was tried on the past before it was switched on: first as things were, then with faults planted on purpose. `python scripts/try_alarms.py` prints these numbers.

## The alarms

| Alarm | Rings when |
|---|---|
| feed down | NASA's records could not be read for 24 hours |
| feed silent | The feed answers, but nothing new came for 7 days |
| bad data | The clean tables fail their health checks |
| unusual widths, speeds, longitudes, distances from the Earth line | The last 30 days look unlike the 3 years before, by more than luck explains |
| chances are off | Over 180 days, arrivals are more than 3 standard errors from what the chances added up to |
| arrival times are off | The newest 30 arrivals are more than 10 hours from the forecast (median) |
| model is old | The gate has let nothing through for 28 days |

One problem opens one GitHub issue. It is updated while the problem lasts, and closed when it is over.

## False rings, 2014 to July 2026, 656 weekly checks

| Alarm | Weeks ringing | Separate times |
|---|---|---|
| chances are off | 1 | 1 |
| unusual widths | 1 | 1 |
| unusual speeds | 0 | 0 |
| unusual longitudes | 4 | 3 |
| unusual distances from the Earth line | 2 | 2 |
| arrival times are off | 39 | 4 |

Timing rang most, and rightly: those were real spells when CMEs came much sooner or later than forecast.

## Planted faults, each at 24 dates from 2014 to 2025

| Fault | Noticed within 26 weeks | Middle wait |
|---|---|---|
| Every cloud aimed at Earth | 20 of 24 | 3 weeks |
| Full width sent instead of half | 19 of 24 | 4 weeks |
| Speed in miles instead of kilometres | 17 of 24 | 7 weeks |
| Longitudes shifted by 30 degrees | 6 of 24 | 15 weeks |

The misses are mostly in the quiet years, when too few CMEs were measured to tell a fault from luck. The live feed lists about six times as many, so it should notice sooner, but that is an expectation and not a result.

**Known blind spot:** a moderate shift of all directions is mostly missed.

The limits were chosen on this same past, so expect a few more false rings than the table shows.

## Why sources are never compared with each other

New CMEs from the live feed are narrower and slower than those in the history, and a simple drift alarm would have rung in autumn 2026 for no fault. For May to July 2026 both sources were compared cloud by cloud. The 59 clouds found in both have the same width and speed (median difference zero). The live feed also lists 298 more, mostly small ones.

## The honesty alarm knows one flaw

On NASA's full list from 2016 to 2026 the formula expected 558 arrivals and 411 came. The excess is all in chances under 25%: the history leaves out many small CMEs that miss. See [studies/full_list](../studies/full_list/README.md). Left alone, the honesty alarm would have rung in 58 of 526 weeks for this known flaw. It now expects small chances to come true as often as they did in that test, and rings in none. That factor was learned from the same years, so new years will be a little less quiet.
