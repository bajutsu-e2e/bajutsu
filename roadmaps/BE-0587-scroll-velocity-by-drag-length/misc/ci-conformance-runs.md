# Conformance runs on the CI Simulator

Each run of the `conformance (xcuitest)` job from the merge of [#3147](https://github.com/bajutsu-e2e/bajutsu/pull/3147) to 2026-12-21. Pull requests started every run. The Simulator was an iPhone 17 Pro on the `macos-26-arm64` image. The image had two releases, both with Xcode 26.6 as the toolchain.

## Counting

One row is one run of the job. A re-run of the conformance job itself is a new run and keeps its own row. Thus rows 9 and 10 share one workflow run. A re-run of another job lists the same run under a new attempt, and we count it once. The count skips cancelled and skipped jobs. One cancelled job had reached the realized-travel case, and the case passed there.

## Result

The job completed 46 times. The ninth run did not pass. All 37 later runs passed in a row. The first of those was a retry of the ninth, so the streak holds 36 fresh runs and one retry.

In the ninth run, one 0.6 step travelled 244.0 points of the 524.4 asked. That step fell short, so the drag did not fling. [#3272](https://github.com/bajutsu-e2e/bajutsu/issues/3272) tracks it.

Each run drags five times at 157.5 points and five times at 524.4 points. Both lengths use speed 300. No drag among those 460 flung.

## Runs

| # | Started (UTC) | Job | Result |
|---|---|---|---|
| 1 | 2026-12-17T07:48:25Z | [154126496504](https://github.com/bajutsu-e2e/bajutsu/actions/runs/49998844479/job/154126496504) | passed |
| 2 | 2026-12-17T08:38:35Z | [154135219590](https://github.com/bajutsu-e2e/bajutsu/actions/runs/49996510873/job/154135219590) | passed |
| 3 | 2026-12-17T08:56:46Z | [154143992337](https://github.com/bajutsu-e2e/bajutsu/actions/runs/49999014662/job/154143992337) | passed |
| 4 | 2026-12-17T08:59:25Z | [154162789066](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50001850793/job/154162789066) | passed |
| 5 | 2026-12-17T10:25:01Z | [154199662483](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50002102452/job/154199662483) | passed |
| 6 | 2026-12-17T10:41:57Z | [154199714665](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50007318127/job/154199714665) | passed |
| 7 | 2026-12-17T10:58:13Z | [154199547301](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50004444427/job/154199547301) | passed |
| 8 | 2026-12-17T11:26:31Z | [154239686517](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50003009450/job/154239686517) | passed |
| 9 | 2026-12-17T11:51:50Z | [154279518486](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50017755741/job/154279518486) | short step |
| 10 | 2026-12-17T13:05:15Z | [154326596485](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50017755741/job/154326596485) | passed |
| 11 | 2026-12-17T13:15:54Z | [154327009677](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50021618202/job/154327009677) | passed |
| 12 | 2026-12-17T15:09:55Z | [154407500571](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50078736372/job/154407500571) | passed |
| 13 | 2026-12-17T15:24:54Z | [154415455450](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50072733766/job/154415455450) | passed |
| 14 | 2026-12-17T16:46:33Z | [154487018689](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50089996055/job/154487018689) | passed |
| 15 | 2026-12-17T17:56:09Z | [154518326822](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50112288779/job/154518326822) | passed |
| 16 | 2026-12-17T18:51:45Z | [154556987456](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50116544606/job/154556987456) | passed |
| 17 | 2026-12-17T19:13:46Z | [154562869453](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50121003114/job/154562869453) | passed |
| 18 | 2026-12-17T19:13:55Z | [154578406234](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50115166261/job/154578406234) | passed |
| 19 | 2026-12-17T19:37:19Z | [154609086051](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50136526028/job/154609086051) | passed |
| 20 | 2026-12-17T20:13:38Z | [154635705725](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50145627044/job/154635705725) | passed |
| 21 | 2026-12-17T21:16:07Z | [154674910696](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50154579138/job/154674910696) | passed |
| 22 | 2026-12-17T22:29:47Z | [154726854167](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50164678667/job/154726854167) | passed |
| 23 | 2026-12-18T01:39:33Z | [154827489419](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50201723269/job/154827489419) | passed |
| 24 | 2026-12-18T23:23:52Z | [155533253861](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50300335006/job/155533253861) | passed |
| 25 | 2026-12-19T05:16:26Z | [155659133853](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50447299217/job/155659133853) | passed |
| 26 | 2026-12-19T14:52:26Z | [155825079114](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50500599092/job/155825079114) | passed |
| 27 | 2026-12-21T03:41:26Z | [156518295980](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50721977842/job/156518295980) | passed |
| 28 | 2026-12-21T04:09:10Z | [156526302035](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50724167685/job/156526302035) | passed |
| 29 | 2026-12-21T04:25:04Z | [156534483344](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50724769187/job/156534483344) | passed |
| 30 | 2026-12-21T04:52:14Z | [156540466384](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50727868501/job/156540466384) | passed |
| 31 | 2026-12-21T05:03:01Z | [156547815191](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50729839296/job/156547815191) | passed |
| 32 | 2026-12-21T05:36:49Z | [156558389486](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50734032667/job/156558389486) | passed |
| 33 | 2026-12-21T06:18:15Z | [156572665431](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50734714696/job/156572665431) | passed |
| 34 | 2026-12-21T06:22:54Z | [156572806036](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50735603271/job/156572806036) | passed |
| 35 | 2026-12-21T06:55:48Z | [156586546756](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50742410647/job/156586546756) | passed |
| 36 | 2026-12-21T07:07:36Z | [156592840394](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50741387867/job/156592840394) | passed |
| 37 | 2026-12-21T07:19:21Z | [156590157862](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50743240426/job/156590157862) | passed |
| 38 | 2026-12-21T07:26:41Z | [156594707193](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50741944062/job/156594707193) | passed |
| 39 | 2026-12-21T09:23:51Z | [156662237789](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50765392002/job/156662237789) | passed |
| 40 | 2026-12-21T09:34:11Z | [156652991574](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50761963063/job/156652991574) | passed |
| 41 | 2026-12-21T09:42:29Z | [156666815919](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50767577865/job/156666815919) | passed |
| 42 | 2026-12-21T10:19:51Z | [156694492167](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50771019811/job/156694492167) | passed |
| 43 | 2026-12-21T11:19:36Z | [156728733439](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50781667296/job/156728733439) | passed |
| 44 | 2026-12-21T12:13:39Z | [156764572887](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50796588037/job/156764572887) | passed |
| 45 | 2026-12-21T12:35:46Z | [156774692999](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50798991197/job/156774692999) | passed |
| 46 | 2026-12-21T20:52:12Z | [157098073549](https://github.com/bajutsu-e2e/bajutsu/actions/runs/50888021647/job/157098073549) | passed |
