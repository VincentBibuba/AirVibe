"""Provider-neutral request/response types."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Protocol, Self


@dataclass
class ChatRequest:
    """``stable`` blocks form a cacheable prefix (instructions, then context, in that order).

    ``messages`` are OpenAI-style ``{"role": "user"|"assistant", "content": str}`` turns that follow it.
    Keep ``stable`` byte-identical between calls so every provider's prompt cache hits.
    """

    stable: list[str]
    messages: list[dict]
    max_tokens: int = 600
    effort: str | None = "low"  # providers that support reasoning effort map this; others ignore it
    thinking: bool = False  # ask for no extended reasoning where the model allows it (fast lane)
    timeout_s: float = 20.0
    images: list = field(default_factory=list)  # JPEG bytes (screenshots) attached to the last user message

    def last_user_blocks(self, fmt: str) -> list[dict]:
        """The last message's text plus ``images`` as content blocks: fmt "anthropic" or "openai"."""
        import base64

        text = self.messages[-1]["content"] if self.messages else ""
        blocks: list[dict] = []
        for img in self.images:
            b64 = base64.b64encode(img).decode()
            if fmt == "openai":
                blocks.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}"}})
            else:
                blocks.append({"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": b64}})
        blocks.append({"type": "text", "text": text})
        return blocks

    def messages_with_images(self, fmt: str) -> list[dict]:
        if not self.images or not self.messages:
            return self.messages
        return [*self.messages[:-1], {"role": self.messages[-1]["role"], "content": self.last_user_blocks(fmt)}]


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0
    cache_write_tokens: int = 0

    def __iadd__(self, other: Usage) -> Self:
        self.input_tokens += other.input_tokens
        self.output_tokens += other.output_tokens
        self.cache_read_tokens += other.cache_read_tokens
        self.cache_write_tokens += other.cache_write_tokens
        return self


@dataclass
class StreamResult:
    text: str = ""
    usage: Usage = field(default_factory=Usage)
    model: str = ""
    first_token_s: float | None = None
    total_s: float = 0.0


class Provider(Protocol):
    name: str

    def stream(self, model: str, req: ChatRequest, result: StreamResult) -> AsyncIterator[str]:
        """Yield text deltas; fill ``result`` (usage, timings) as the stream completes."""
        ...


@dataclass
class Price:
    """US$ per million tokens. ``None`` means unknown (cost shown as unknown, not as zero)."""

    input: float | None = None
    output: float | None = None
    cache_read: float | None = None
    cache_write: float | None = None

    def cost(self, u: Usage) -> float | None:
        if self.input is None or self.output is None:
            return None
        cr = self.cache_read if self.cache_read is not None else self.input
        cw = self.cache_write if self.cache_write is not None else self.input
        return (u.input_tokens * self.input + u.output_tokens * self.output
                + u.cache_read_tokens * cr + u.cache_write_tokens * cw) / 1e6


class ProviderLimited(RuntimeError):
    """The provider refused for quota or rate reasons; do not call it again before ``until`` (epoch s)."""

    def __init__(self, message: str, until: float) -> None:
        super().__init__(message)
        self.until = until


_LIMIT_HINTS = ("usage limit", "hit your limit", "limit reached", "rate limit", "rate_limit", "overloaded",
                "too many requests", "quota")


def api_error(text: str) -> bool:
    """Claude Code reports some failures (no network, an overloaded or refused request, no sign-in) as an
    ordinary result whose text starts with "API Error" or says to sign in; that is a failure, not an answer."""
    return str(text or "").lstrip().startswith("API Error") or sign_in_error(text)


def sign_in_error(text: str) -> bool:
    """Claude Code's whole reply says it is not signed in, or its sign-in expired: "Not logged in · Please run
    /login", "Failed to authenticate: OAuth session expired and could not be refreshed"."""
    t = str(text or "").strip()
    return len(t) < 400 and (t.startswith(("Not logged in", "Failed to authenticate"))
                             or ("/login" in t and t.startswith(("Invalid API key", "OAuth token"))))


def limit_until(message: str, now: float | None = None, default_s: float = 900) -> float | None:
    """If ``message`` says a quota or rate limit was hit, when to try again (epoch s); else None.

    Understands "resets 3pm", "resets at 15:30", "try again in 20 minutes", and a trailing "|<epoch>".
    """
    import re
    import time as _time

    low = message.lower()
    if not any(h in low for h in _LIMIT_HINTS):
        return None
    now = _time.time() if now is None else now
    m = re.search(r"\|(\d{10})\b", message)
    if m:
        return float(m.group(1))
    m = re.search(r"in (\d+)\s*(second|sec|minute|min|hour|hr)", low)
    if m:
        n = int(m.group(1))
        unit = m.group(2)
        return now + n * (3600 if unit.startswith("h") else 60 if unit.startswith("m") else 1)
    m = re.search(r"resets?(?: at)? (\d{1,2})(?::(\d{2}))?\s*(am|pm)?", low)
    if m:
        h, mi, ap = int(m.group(1)), int(m.group(2) or 0), m.group(3)
        if ap == "pm" and h < 12:
            h += 12
        if ap == "am" and h == 12:
            h = 0
        lt = _time.localtime(now)
        target = _time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, h, mi, 0, 0, 0, -1))
        if target <= now:
            target += 86400
        return target
    return now + default_s
