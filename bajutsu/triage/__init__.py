"""The triage feature: `heuristic.py` is the M4 self-heal engine (`HeuristicTriageAgent` +
structured fixes); `claude/` is the Claude-backed diagnosis behind the same protocol; `cli.py` is
the `bajutsu triage` command wired onto them. No package-level re-export — every caller already
names a specific module (`bajutsu.triage.heuristic`, …).
"""

from __future__ import annotations
