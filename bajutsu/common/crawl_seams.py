"""The callables a platform hands the crawl engine for one lane (BE-0038).

Here, below the engine, so a platform environment can build them without importing `bajutsu.crawl`.
"""

from __future__ import annotations

from collections.abc import Callable

from bajutsu.common.drivers import base

# Bring the app back to a clean start.
Reset = Callable[[base.Driver], None]
# Whether the app is still alive after an action — the crash signal. Default reads the iOS
# accessibility tree (`is_app_alive`); a backend with different crash signals (web: pageerror /
# HTTP status / blank DOM, BE-0066) injects its own. It receives the driver so a backend can read
# its own health state, plus the landed elements. It only observes; it never decides pass/fail.
AliveCheck = Callable[[base.Driver, list[base.Element]], bool]
# Heal a wedged worker lane in place so the crawl keeps going (BE-0077). A backend whose lane
# can be torn down and relaunched cheaply (web: a fresh browser process) injects this; the worker
# calls it on a device fault instead of retiring the lane. iOS leaves it unset (a wedged simulator
# isn't cheaply recoverable mid-crawl), so its workers retire as before. It only heals; it never
# decides pass/fail.
Recover = Callable[[base.Driver], None]
# Dismisses anything covering the app (an OS alert) and returns the button label(s) it tapped.
ClearBlocking = Callable[[base.Driver], list[str]]
