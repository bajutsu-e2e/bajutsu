# Unit 9: overshoot onset by drag speed

We measured with a scratch build of the iOS runner and did not commit it. In that build, `scroll()`
reads its speed from a file instead of the `scrollVelocity` constant. For each drag, the build logs
the request (the drag length) and the travel. Two element-tree reads bracket the drag. The travel is
the median vertical move of the rows present in both reads. One build served every speed. That
departs from the item, which names a build per constant, but the result is the same.

We tried these seven speeds, in points per second:

| 100 | 200 | 300 | 400 | 500 | 600 | 800 |
|---|---|---|---|---|---|---|

At each speed, one scenario per step size ran once. Every run passed. `overshoot_onset.py` builds each table from the raw drags in `unit9/`.
Its second argument is the viewport height:

| Device | Viewport height (points) |
|---|---|
| iPhone 17 Pro | 874 |
| iPhone 16 | 852 |

Each cell is the largest travel minus request over that cell's drags, in points. Negative is short of
the request. Above +10 counts as overshoot. [BE-0400](../../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) found that a drag at a safe speed comes back
about 10 points short and never long.

## Two screens

| Screen | Scenarios | What it shows |
|---|---|---|
| Notices list | `scroll-<size>.yaml` | A short list that clamps a long drag |
| Conformance | `conformance-scroll-<size>.yaml` | Long content that clamps nothing |

The conformance screen needs a scratch copy of `showcase.config.yaml`. Edit the `showcase-swiftui`
target there. Add `conformance` to `idNamespaces`, and add `conformance.ready` to the ids of
`startWhen`.

## Driver conformance screen

A run stops once the 1400-point tall row is on screen, so a faster speed needs fewer drags. The
iPhone 16 logged 351 drags and the iPhone 17 Pro logged 327 drags. Every cell holds at least three drags, with one
exception. The iPhone 16 cell for the 0.6 step at 800 points per second holds a single drag. The
overshoot recovery halved the step after that drag. The rest of that run lands in the 0.3
cell, and one of those drags sets the +310 there.

iPhone 16, iOS 18.6 Simulator:

| step size | 100 | 200 | 300 | 400 | 500 | 600 | 800 | first speed that overshoots |
|---|---|---|---|---|---|---|---|---|
| 0.05 | -10 | -10 | +148 | +190 | +253 | +312 | +393 | 300 |
| 0.125 | -10 | -10 | -10 | +174 | +232 | +276 | +410 | 400 |
| 0.3 | -10 | -10 | -10 | -10 | +159 | +196 | +310 | 500 |
| 0.6 | -10 | -10 | -10 | -10 | -10 | +170 | +254 | 600 |

iPhone 17 Pro, iOS 26.5 Simulator:

| step size | 100 | 200 | 300 | 400 | 500 | 600 | 800 | first speed that overshoots |
|---|---|---|---|---|---|---|---|---|
| 0.05 | -10 | -10 | +155 | +185 | +241 | +304 | +398 | 300 |
| 0.125 | -10 | -10 | -10 | +173 | +169 | +308 | +330 | 400 |
| 0.3 | -10 | -10 | -10 | -10 | +148 | +179 | +290 | 500 |
| 0.6 | -10 | -10 | -10 | -10 | +133 | +155 | +224 | 500 |

## Notices list

A run stops once `notice.row.20` is on screen. A faster cell often holds a single drag.

iPhone 16, iOS 18.6 Simulator:

| step size | 100 | 200 | 300 | 400 | 500 | 600 | 800 | first speed that overshoots |
|---|---|---|---|---|---|---|---|---|
| 0.05 | +9 | +9 | +9 | +174 | +215 | +238 | +238 | 400 |
| 0.125 | -10 | -10 | -10 | +153 | +174 | +174 | +174 | 400 |
| 0.3 | -11 | -11 | -15 | -11 | +25 | +25 | +25 | 500 |
| 0.6 | -231 | -231 | -231 | -231 | -231 | -231 | -231 | none up to 800 |

iPhone 17 Pro, iOS 26.5 Simulator:

| step size | 100 | 200 | 300 | 400 | 500 | 600 | 800 | first speed that overshoots |
|---|---|---|---|---|---|---|---|---|
| 0.05 | +8 | +8 | +148 | +183 | +248 | +291 | +390 | 300 |
| 0.125 | -10 | -10 | -10 | +30 | +159 | +264 | +315 | 400 |
| 0.3 | -11 | -11 | -14 | -11 | +147 | +175 | +175 | 500 |
| 0.6 | -87 | -87 | -87 | -87 | -87 | -87 | -87 | none up to 800 |

## Reading

- On the conformance screen, the onset speed rises with the step size.
- Both devices start to overshoot at 300 points per second for the 0.05 step.
- The 0.125 and 0.3 steps start at 400 and 500 on both devices.
- The 0.6 step is the one place where the devices differ.
  - The iPhone 17 Pro overshoots first at 500 points per second.
  - The iPhone 16 overshoots first at 600, on one drag of the four in that cell.
  - The other three drags came back the usual 10 points short, and that one travelled 681 points.
- The iPhone 17 Pro travels 133 points too far at 500. [BE-0400](../../BE-0400-scroll-step-amount/BE-0400-scroll-step-amount.md) reported the same figure.
- The shipped speed of 200 points per second stays below every onset.
- The margin at the smallest step is one 100-point increment.
- A later proposal could scale speed with drag length.
  - At 400 points per second, the 0.3 and 0.6 steps stayed 10 points short on both devices.
  - At that speed, the two smaller steps overshot.
- The Notices list is **not** evidence for the 0.6 step. The end of the list clamps that drag.
- On the Notices list, the first 0.05 drag at a safe speed came back 8 or 9 points long.
  - That difference sits inside the tolerance.
  - The conformance screen did not show it, and this unit does not explain it.
- All results come from Simulators. We did not measure a physical device.
