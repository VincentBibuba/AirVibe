"""Role-based routing with fallbacks and a cost meter.

Roles: ``fast`` (quick, short replies), ``smart`` (longer reasoning), ``vision`` (screen).
Each role maps to an ordered list of targets; the next one is tried when a call fails before its first
token. Presets cover the common providers; anything OpenAI-compatible works through ``base_url``.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass, field

from .providers import AnthropicProvider, ClaudeCodeProvider, OpenAICompatProvider
from .types import ChatRequest, Price, Provider, ProviderLimited, StreamResult, Usage, limit_until

log = logging.getLogger(__name__)

# name -> (adapter kind, base_url, env var holding the key)
PRESETS: dict[str, tuple[str, str | None, str | None]] = {
    "anthropic": ("anthropic", None, "ANTHROPIC_API_KEY"),
    "openai": ("openai", None, "OPENAI_API_KEY"),
    "deepseek": ("openai", "https://api.deepseek.com", "DEEPSEEK_API_KEY"),
    "gemini": ("openai", "https://generativelanguage.googleapis.com/v1beta/openai/", "GEMINI_API_KEY"),
    "openrouter": ("openai", "https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "groq": ("openai", "https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "ollama": ("openai", "http://localhost:11434/v1", None),
    # personal use: your own local Claude Code CLI and subscription (not an API key)
    "claude_code": ("claude_code", None, None),
}

# Known list prices (US$/MTok). Others stay unknown until the user configures them.
# Haiku cache rates assume the standard 0.1x read / 1.25x write multipliers; verify against the pricing page.
PRICES: dict[str, Price] = {
    "claude-haiku-5-5": Price(0.10, 0.50, 0.01, 0.125),
    "claude-sonnet-5-5": Price(2.00, 10.00, 0.10, 2.50),
    "claude-opus-5-5": Price(4.00, 20.00, 0.20, 5.00),
}


def make_provider(preset: str, api_key: str | None = None, base_url: str | None = None) -> Provider:
    kind, default_url, env = PRESETS.get(preset, ("openai", None, None))
    key = api_key or (os.environ.get(env) if env else None)
    url = base_url or default_url
    if kind == "claude_code":
        return ClaudeCodeProvider()
    if kind == "anthropic":
        return AnthropicProvider(api_key=key, base_url=url, name=preset)
    return OpenAICompatProvider(api_key=key, base_url=url, name=preset,
                                reasoning_effort_param=preset == "openai")


@dataclass
class Target:
    provider: Provider
    model: str
    price: Price = field(default_factory=Price)


@dataclass
class CostMeter:
    polish_cap_usd: float | None = None
    spent_usd: float = 0.0
    unknown_calls: int = 0
    usage: Usage = field(default_factory=Usage)

    def add(self, price: Price, u: Usage) -> None:
        self.usage += u
        c = price.cost(u)
        if c is None:
            self.unknown_calls += 1
        else:
            self.spent_usd += c

    @property
    def tokens(self) -> int:
        """Everything the models read and wrote this session (on a subscription the dollars stay 0)."""
        u = self.usage
        return u.input_tokens + u.cache_read_tokens + u.cache_write_tokens + u.output_tokens

    @property
    def over_cap(self) -> bool:
        return self.polish_cap_usd is not None and self.spent_usd >= self.polish_cap_usd


class AllTargetsFailed(RuntimeError):
    pass


class Router:
    def __init__(self, roles: dict[str, list[Target]], meter: CostMeter | None = None) -> None:
        self.roles = roles
        self.meter = meter or CostMeter()
        self.cooldown: dict[int, float] = {}  # id(target) -> epoch until which it is skipped
        self.on_status: Callable[[dict], None] | None = None  # callback(dict): {"type": "ai_limited", "role", "until", "message"}

    async def stream(self, role: str, req: ChatRequest, result: StreamResult) -> AsyncIterator[str]:
        """Stream from the first target that produces a token; fall back on errors before that."""
        if self.meter.over_cap:
            raise AllTargetsFailed("session cost cap reached")
        import time as _time

        errors = []
        for t in self.roles.get(role, []):
            until = self.cooldown.get(id(t), 0)
            if until > _time.time():
                errors.append(f"{t.provider.name}/{t.model}: limited until {_time.strftime('%H:%M', _time.localtime(until))}")
                continue
            started = False
            attempt = StreamResult()
            try:
                async for delta in t.provider.stream(t.model, req, attempt):
                    started = True
                    yield delta
                result.text, result.usage, result.model = attempt.text, attempt.usage, attempt.model or t.model
                result.first_token_s, result.total_s = attempt.first_token_s, attempt.total_s
                self.meter.add(t.price, attempt.usage)
                return
            except Exception as e:
                if started:
                    raise
                until = e.until if isinstance(e, ProviderLimited) else limit_until(f"{type(e).__name__} {e}")
                if until is not None:
                    self.cooldown[id(t)] = until
                    if self.on_status:
                        self.on_status({"type": "ai_limited", "role": role, "until": until,
                                        "target": f"{t.provider.name}/{t.model}", "message": str(e)[:200]})
                errors.append(f"{t.provider.name}/{t.model}: {type(e).__name__}: {e}")
                log.warning("role %s target failed: %s", role, errors[-1])
        raise AllTargetsFailed("; ".join(errors) or f"no targets for role {role!r}")

    async def close(self) -> None:
        """End the model processes the providers keep alive (a local CLI). The router stays usable: its next
        request starts them again, so whoever makes that request has to close once more."""
        for targets in self.roles.values():
            for t in targets:
                close = getattr(t.provider, "close", None)
                if close:
                    await close()


def target(preset: str, model: str, api_key: str | None = None, base_url: str | None = None) -> Target:
    return Target(make_provider(preset, api_key, base_url), model, PRICES.get(model, Price()))
