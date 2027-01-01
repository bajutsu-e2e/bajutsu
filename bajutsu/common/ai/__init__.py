"""Vendor-neutral AI backend seam (BE-0104).

Bajutsu treats a platform as a backend behind one `Driver` interface; the same idea applies to
the AI paths — *an AI provider is a backend behind one interface*. The Tier-1 authoring /
investigation paths (`record`, `triage`, `crawl`, MCP enrich) talk to a model
only through the `AiBackend` protocol and the normalized request / response types defined in
`base`, so a Claude-using feature can be re-pointed at a different model family without touching its
call site. `anthropic` is the reference adapter; `registry` is the name → adapter extension point.

The seam's model call (`AiBackend.create_message`) never runs on the deterministic `run` / CI gate
(see docs/concepts.md) — it is reached only from Tier-1 authoring / investigation paths. `run` does
not reach it under any flag: BE-0402 removed its reactive alert guard's vision fallback, the last path
that could. The deterministic core does not import this seam at all: the layer-boundary gate
(BE-0112) forbids it, so `bajutsu.common.config` accepts an `ai.provider` name without validating it here.
An unknown provider fails closed only when a Tier-1 path first resolves it through the registry
(`create_backend` / `credential_gap`, via `registry._provider_name`), not at config load.
"""

from __future__ import annotations

from bajutsu.common.ai.banner import announce_ai
from bajutsu.common.ai.base import (
    AiBackend,
    AnyTool,
    ContentBlock,
    ContentPart,
    ImagePart,
    Message,
    MessageRequest,
    MessageResponse,
    NamedTool,
    TextBlock,
    TextPart,
    ToolChoice,
    ToolDef,
    ToolUseBlock,
)
from bajutsu.common.ai.registry import (
    create_backend,
    credential_gap,
    known_providers,
    register,
    resolved_provider,
    selectable_providers,
)

__all__ = [
    "AiBackend",
    "AnyTool",
    "ContentBlock",
    "ContentPart",
    "ImagePart",
    "Message",
    "MessageRequest",
    "MessageResponse",
    "NamedTool",
    "TextBlock",
    "TextPart",
    "ToolChoice",
    "ToolDef",
    "ToolUseBlock",
    "announce_ai",
    "create_backend",
    "credential_gap",
    "known_providers",
    "register",
    "resolved_provider",
    "selectable_providers",
]
