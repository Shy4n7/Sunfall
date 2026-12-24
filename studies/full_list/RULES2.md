# Second test: correct the chances for the live feed

Written after the first test failed its rules and showed why: the formula expects 36% too many arrivals on NASA's full list, mostly from small CMEs its history leaves out. This reuses the same data, so passing here is not proof. The live record is the real check.

**Candidate:** the same formula, then two numbers (an offset and a slope on the log odds) learned from how its chances turned out on NASA's full list. At each quarter, only outcomes filed by then are used. No other version of the correction will be tried.

## Use it only if all hold, 2016 to 2026, NASA's links as truth
1. Brier change is below zero, 95% range included.
2. On close calls (current version says 25% to 75%) the upper end is at most +0.005.
3. Chances add up to within 15% of the arrivals seen.
4. The honesty alarm, checked weekly, rings in fewer than half as many weeks as now (58 of 526).
