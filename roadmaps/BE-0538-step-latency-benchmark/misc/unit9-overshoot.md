# Unit 9 — overshoot onset by drag speed

Measured with a scratch build of the runner (not part of this change) in which `scroll()` reads
its speed from a file instead of the `scrollVelocity` constant, and logs for each drag the request
(the drag length) and the travel. The travel is the median vertical move of the `notice.row.*` rows
present in both element-tree reads that bracket the drag. One build served every speed. This departs
from the item's wording, which names a build per constant; the result is the same.

For each of seven speeds (100, 200, 300, 400, 500, 600, 800 points per second) the four unit 7
scenarios ran once each, and all 28 runs passed. A run stops once `notice.row.20` is on screen, so a
faster speed needs fewer drags: 16 per speed at 100 and 200 (one at 0.6, two at 0.3, four at 0.125,
and nine at 0.05), then 11 at 300, 9 at 400, 6 at 500, and 4 at 600 and at 800 (one per step size) —
66 drags in all. A cell drawn from one drag is weaker evidence than one drawn from nine.
`overshoot_onset.py` builds the table; the raw drags are in
`unit9/scroll-iphone17pro-ios26.5.log`.

## iPhone 17 Pro, iOS 26.5 Simulator

Each cell is the largest travel minus request over that cell's drags, in points. Negative is short of
the request. Above +10 counts as overshoot (BE-0400 found a drag at a safe speed comes back about
10 points short, never long).

| step size | 100 | 200 | 300 | 400 | 500 | 600 | 800 | first speed that overshoots |
|---|---|---|---|---|---|---|---|---|
| 0.05 | +8 | +8 | +148 | +183 | +248 | +291 | +390 | 300 |
| 0.125 | -10 | -10 | -10 | +30 | +159 | +264 | +315 | 400 |
| 0.3 | -11 | -11 | -14 | -11 | +147 | +175 | +175 | 500 |
| 0.6 | -87 | -87 | -87 | -87 | -87 | -87 | -87 | none up to 800 |

## Reading

- The onset speed rises with the step size: 300 for the smallest step, 400 for 0.125, 500 for 0.3.
  This matches BE-0400, where a short drag fails first, and it puts the shipped 200 points per second
  below the onset at every size measured, with a margin of one 100-point step at the smallest size.
- The 0.6 row is **not** evidence that a long drag tolerates any speed. It travelled the same 437 points
  at every speed, 87 short of its request. Unit 7 shows one `POST /scroll` reaches `notice.row.20`
  at this size, so the list ends within that travel and clamps the drag. BE-0400 saw a 0.6 step
  overshoot by 133 points at about 500 points per second on the same device and iOS version because
  it measured on the driver conformance scrollable screen (402 by 874 points), whose content runs far
  beyond one step, not on the 20-row Notices list. A follow-up should run the 0.6 drag on that screen
  instead of building a longer list.
- At 100 and 200 the first 0.05 drag of each run came back 8 points long, inside the tolerance but
  unlike the 10-point shortfall BE-0400 reports at these speeds. The other eight 0.05 drags of those
  runs did come back the 10 points short, and the cell holds the largest difference, so that one
  drag sets the `+8`. This unit does not explain it.
- **One device, one iOS version.** The item asks for more than one device or iOS version. The
  second lease did not come up: provisioning an iPhone 16 failed on iOS 18.6 (clone timed out),
  iOS 26.4, and iOS 26.5 (boot timed out) while the host load average sat between 131 and 200
  because of other sessions. So this table is a single-device measurement and a decision on speed
  scaling should not rest on it alone.
