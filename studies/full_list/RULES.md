# Does training on NASA's full list help?

Written before the data was fetched.

**Now:** the formula learns from a published catalogue. It leaves out many small CMEs that NASA lists, and has no filing times, so delays are assumed.
**New:** the formula learns from every CME in NASA's DONKI since 2010, with NASA's own arrival links and real filing times.

## Test
- Walk forward by quarter, January 2016 to December 2026. At each step both versions learn only from what was filed by then.
- Both forecast the same CMEs: every one in NASA's list with a direction.
- Truth: a shock at Earth that NASA linked to the CME.
- Score: Brier, with 95% ranges from 27-day blocks, 2,000 rounds.

## Switch only if all hold
1. Brier change over all CMEs is below zero, range included.
2. On close calls (current version says 25% to 75%) the upper end of the change is at most +0.005.
3. Average arrival time error is not worse by more than 0.5 hours.
4. Stated chances add up to within 15% of the arrivals seen.

## Also reported, whatever it says
- The same score with the published catalogue's arrivals as truth, for the CMEs found in both. If the two truths disagree about the winner, the version stays as it is.
- How long after launch a usable measurement and an arrival were really filed, against the 24 and 48 hours assumed now.
