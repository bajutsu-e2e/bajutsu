"""Shared base for the Claude-backed agents and locators (BE-0246 Unit 3).

The seven `Claude*` classes (`ClaudeAgent`, the two triage agents, the enrichment agent, the
action proposer, and the tab/alert locators) each held the same backend/config plumbing: the
`_backend` / `_ai` / `_redactor` / `_model` attributes, a byte-identical lazy `_ensure_backend`, and
a `usage.record` call with the same provider/model arguments. This base holds that plumbing once so
each subclass keeps only what it genuinely adds (a language suffix, an effort, a token cap). It is
the shared home an earlier module-level client-caching wrapper (BE-0140) was meant to be before the
neutral `AiBackend` seam (BE-0104) changed the shape it wrapped and BE-0249 removed the wrapper.
"""

from __future__ import annotations

from dataclasses import replace

from bajutsu.common.agents.ai_config import AiConfig, resolve_model
from bajutsu.common.ai import (
    AiBackend,
    MessageRequest,
    MessageResponse,
    TextBlock,
    TextPart,
    ToolUseBlock,
    create_backend,
    resolved_provider,
)
from bajutsu.common.analytics import usage
from bajutsu.common.evidence.redaction import Redactor


class _PatternMaskingBackend:
    """Applies the `redact.patterns` rules at the model boundary (BE-0539).

    Every text sent goes out with the matches masked, and what the model returns gets the real
    values back before anything runs or writes a step built from it.
    """

    def __init__(self, backend: AiBackend, redactor: Redactor) -> None:
        self._inner = backend
        self._redactor = redactor

    def create_message(self, request: MessageRequest) -> MessageResponse:
        mask = self._redactor.mask_patterns
        restore = self._redactor.restore_placeholders
        messages = [
            replace(
                message,
                content=[
                    replace(part, text=mask(part.text)) if isinstance(part, TextPart) else part
                    for part in message.content
                ],
            )
            for message in request.messages
        ]
        response = self._inner.create_message(replace(request, messages=messages))
        return replace(
            response,
            content=[
                replace(block, input=restore(block.input))
                if isinstance(block, ToolUseBlock)
                else replace(block, text=restore(block.text))
                if isinstance(block, TextBlock)
                else block
                for block in response.content
            ],
        )


class ClaudeBackedAgent:
    """Backend/usage plumbing shared by the vendor-neutral Claude-backed classes (BE-0104).

    Args:
        backend: Injected backend to reuse, or `None` to lazily create one via `create_backend`.
        ai: Provider/model config used to resolve `create_backend` and `default_model`.
        default_model: The class's model constant, resolved against `ai` unless `model` pins one.
        model: An explicit model id that overrides `default_model` resolution when given.
        redactor: Present for the six classes that mask secrets before the model; the tab locator
            sends no free text and leaves it ``None``.
    """

    def __init__(
        self,
        *,
        backend: AiBackend | None,
        ai: AiConfig | None,
        default_model: str,
        model: str | None = None,
        redactor: Redactor | None = None,
    ) -> None:
        self._backend = backend
        self._ai = ai
        self._redactor = redactor
        self._model = resolve_model(default_model, ai) if model is None else model

    def _ensure_backend(self) -> AiBackend:
        if self._backend is None:
            self._backend = create_backend(ai=self._ai)
        if self._redactor is not None and self._redactor.has_patterns:
            return _PatternMaskingBackend(self._backend, self._redactor)
        return self._backend

    def _record_usage(
        self, response: MessageResponse, category: str = usage.CATEGORY_OTHER
    ) -> None:
        """Record one response's token usage under `category`, attributed to this class's provider/model."""
        usage.record(
            response.usage, category, provider=resolved_provider(self._ai), model=self._model
        )
