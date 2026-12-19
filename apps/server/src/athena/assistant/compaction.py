"""Keeping long chats inside the model's context window (docs/design/assistant.md, part D
stage 1).

Before each model request, once the history passes `TRIGGER` of the window:

1. old tool results are blanked (the newest `KEEP_TOOL_PAIRS` stay), which costs nothing;
2. if that isn't enough, older messages are summarized by the chat's own model, keeping
   the newest `KEEP_RECENT` of the window as they are;
3. if summarizing fails (the model errors or writes nothing), the oldest messages are
   dropped instead, so the turn still goes out.

Each pass stops once the history is under `TARGET` of the window. Compaction runs in
`prepare_model_request` so the history sent to the model is rewritten in place, with or
without a `CompactionPart`. The admin should still see the whole chat, so
`TranscriptRecorder` notes every message the turn added before compaction touched it, and
`chat.py` keeps that full transcript next to the history once a chat has been compacted.
"""

from dataclasses import dataclass, field
from typing import Any

from pydantic_ai import RunContext
from pydantic_ai._token_estimate import estimate_context_tokens
from pydantic_ai.capabilities import (
    AbstractCapability,
    CompactionModelRequest,
    CompactionRequest,
    CompactionThreshold,
)
from pydantic_ai.exceptions import (
    FallbackExceptionGroup,
    ModelAPIError,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models import ModelRequestContext, ModelResponse
from pydantic_ai_harness import (
    ClearToolResults,
    SummarizingCompaction,
    TieredCompaction,
)
from pydantic_ai_harness.compaction._shared import find_safe_cutoff

TRIGGER = 0.75
"""Of the window. The rest is room for the reply and for the token estimate being off."""
TARGET = 0.5
KEEP_RECENT = 0.2
KEEP_TOOL_PAIRS = 4

SUMMARY_FAILURES = (
    ModelAPIError,
    FallbackExceptionGroup,
    UnexpectedModelBehavior,
    UsageLimitExceeded,
)
"""When summarizing raises one of these, the oldest messages are dropped instead. A summary
that hits the turn's limits falls back too; the turn's own request then reports the limit."""


@dataclass
class TranscriptRecorder:
    """What one turn added to the chat, as it was before any compaction.

    `before` must run ahead of the compaction capability and `after` behind it. At each
    request, `before` takes the messages appended since the last request (the newest are
    always at the end, after whatever compaction left), and `after` remembers where the
    history ends once compaction is done.

    The turn's first message is found by its `run_id`, like pydantic-ai's own
    `new_messages()`: the stored count can't be used, because loading a compacted history
    merges the summary's request with the requests next to it.
    """

    start: int
    """Messages the run started with. Only used when no request was made (stopped first)."""
    added: list[ModelMessage] = field(default_factory=list)
    compacted: bool = False
    _mark: int | None = None
    _seen: list[ModelMessage] = field(default_factory=list)
    _pre_compact_len: int | None = None
    """Length of `ctx.messages` before compaction, captured by `_Before` so `_After` can
    restore it after `_AutoCompact` rewrites history."""
    _captured_len: int | None = None
    """How far into `ctx.messages` `before()` has already captured, so repeated calls
    (e.g. during compaction's internal model requests) don't re-capture the same
    messages."""

    def before(self, messages: list[ModelMessage], run_id: str | None) -> None:
        if self._captured_len is None:
            start = next(
                (i for i, m in enumerate(messages) if run_id and m.run_id == run_id),
                min(self.start, len(messages)),
            )
        else:
            start = self._captured_len
        existing = {id(m) for m in self.added}
        self.added.extend(m for m in messages[start:] if id(m) not in existing)
        self._seen = list(messages)
        self._pre_compact_len = len(messages)
        self._captured_len = len(messages)

    def after(
        self,
        messages: list[ModelMessage],
        run_id: str | None,
        response: ModelResponse | None = None,
    ) -> None:
        # `after_model_request` fires before the reply is appended to history, so add it
        # from the `response` argument. We don't re-scan `messages` here because
        # compaction may have replaced messages with rewritten copies (e.g. summaries
        # or `[memory is empty]` notes) that have different ids from the originals
        # `before()` already recorded.
        if response is not None and id(response) not in {id(m) for m in self.added}:
            self.added.append(response)
        self._mark = len(messages)

    def finish(self, final: list[ModelMessage]) -> list[ModelMessage]:
        """Every message the turn added, as it was before any compaction touched it.

        `self.added` is built by `before()` (pre-compaction messages seen at each
        request) and `after()` (the reply and anything after the last request), so it
        holds the full un-compacted set of messages this turn added.
        """
        return self.added


@dataclass
class _Before(AbstractCapability[Any]):
    recorder: TranscriptRecorder

    async def before_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        self.recorder.before(ctx.messages, ctx.run_id)
        return request_context


@dataclass
class _After(AbstractCapability[Any]):
    recorder: TranscriptRecorder

    async def after_model_request(
        self,
        ctx: RunContext[Any],
        *,
        request_context: ModelRequestContext,
        response: ModelResponse,
    ) -> ModelResponse:
        self.recorder.after(ctx.messages, ctx.run_id, response)
        return response


@dataclass
class _AutoCompact(AbstractCapability[Any]):
    """Compacts history in `prepare_model_request`: summarizes or drops oldest messages.

    Runs before `CompactionThreshold`, so by the time the threshold checks, the history is
    already compacted and the threshold won't fire. Rewrites both `request_context.messages`
    (what the model receives) and `ctx.messages[:]` (the persistent history) so compaction
    takes effect on the current request.
    """

    window: int
    recorder: TranscriptRecorder
    tiered: TieredCompaction[Any] = field(init=False)

    def __post_init__(self) -> None:
        keep = max(int(self.window * KEEP_RECENT), 512)
        self.tiered = TieredCompaction(
            tiers=[
                ClearToolResults(keep_pairs=KEEP_TOOL_PAIRS),
                SummarizingCompaction(keep_messages=1, keep_tokens=keep),
            ],
            target_fraction=TARGET,
            context_window=self.window,
        )

    async def prepare_model_request(
        self, ctx: RunContext[Any], request_context: ModelRequestContext
    ) -> ModelRequestContext:
        limit = int(self.window * TRIGGER)

        tokens = estimate_context_tokens(
            request_context.messages,
            model_request_parameters=request_context.model_request_parameters,
        )
        if tokens <= limit:
            return request_context

        # Compaction needed: try summarization through TieredCompaction.
        request = CompactionRequest(
            reason="threshold",
            messages=list(request_context.messages),
            conversation_request=CompactionModelRequest(
                model=request_context.model,
                settings=request_context.model_settings,
                parameters=request_context.model_request_parameters,
            ),
        )

        try:
            result = await self.tiered.compact_history(ctx, request)
        except SUMMARY_FAILURES:
            # Summarization failed: drop oldest messages without a CompactionPart, so
            # the model sees no summary marker and the turn still goes out.
            messages = list(request_context.messages)
            cutoff = find_safe_cutoff(messages, 1)
            if cutoff > 0:
                dropped = messages[cutoff:]
                request_context.messages = dropped
                ctx.messages[:] = dropped
                self.recorder.compacted = True
            return request_context

        if result is not None:
            # ClearToolResults or SummarizingCompaction succeeded: use the compacted
            # messages, which may carry a CompactionPart (summary or cleared-note).
            request_context.messages = list(result.messages)
            ctx.messages[:] = list(result.messages)
            self.recorder.compacted = True
        else:
            # TieredCompaction declined (nothing to clear, history fits target): drop
            # oldest messages to get under the trigger.
            messages = list(request_context.messages)
            cutoff = find_safe_cutoff(messages, 1)
            if cutoff > 0:
                dropped = messages[cutoff:]
                request_context.messages = dropped
                ctx.messages[:] = dropped
                self.recorder.compacted = True

        return request_context


def compaction_capabilities(
    window: int, recorder: TranscriptRecorder
) -> list[AbstractCapability[Any]]:
    """The recorder around the compaction, in the order they must run.

    `_Before` records the pre-compaction state in `before_model_request`, `_AutoCompact`
    compacts in `prepare_model_request` and sets `recorder.compacted`, `_After` captures
    the reply in `after_model_request`, and `CompactionThreshold` is kept for compatibility
    but won't fire once `_AutoCompact` has already reduced the history below `TRIGGER`.
    """
    return [
        _Before(recorder),
        _AutoCompact(window, recorder),
        _After(recorder),
        CompactionThreshold(fraction=TRIGGER, context_window=window),
    ]
