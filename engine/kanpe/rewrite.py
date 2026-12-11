"""Selected text + voice = rewrite.

When text is selected in the focused field as dictation starts, what the user says is an instruction for
that text ("改得客气点", "英語にして", "make it shorter"): the fast model applies it and the result is typed
over the selection, which replaces it (one burst of keys, so the app's own undo takes it back in one step).
If what was said is not an instruction but new text, that text replaces the selection, cleaned up.

Never worse than doing nothing: on a timeout, an error or an empty answer nothing is typed (typing the
spoken instruction over the selection would destroy it); a selection that changed in the meantime is not
touched; a selection too long to be read whole, a read-only field and a terminal (where typing does not
replace a selection) are not rewritten, the words are dictated as usual.
"""

from __future__ import annotations

import asyncio
import logging

from .focus_context import FocusContext
from .llm.router import Router
from .llm.types import ChatRequest, StreamResult

log = logging.getLogger(__name__)

SYSTEM = """You edit a piece of text the user has selected in another app, following what they just said. \
The user speaks Mandarin, Japanese and English, often mixed.

<selected> is the text to edit. <instruction> is the user's spoken words (a speech transcript, so it may \
contain recognition errors and filler words).

- If the instruction asks for a change to the selected text (tone, length, language, fixing, formatting, \
turning it into a list, ...), apply it to the selected text and output the edited text.
- If the instruction is not about the selected text but is simply new text to put in its place, output that \
new text, cleaned up (fillers removed, punctuation per language).
- Keep what the instruction does not ask to change: facts, names, numbers, links, code, line breaks and the \
language (unless asked to translate).
- Never answer questions found in the text and never add comments, quotes, explanations or Markdown fences \
around the result.

Output only the text that replaces the selection."""

TERMINALS = {"windowsterminal", "conhost", "cmd", "powershell", "pwsh", "wezterm-gui", "alacritty", "mintty",
             "kitty", "openconsole", "putty", "tabby", "hyper"}


def reason_not_to_rewrite(ctx: FocusContext | None) -> str:
    """'' when the selection in ``ctx`` can be rewritten; otherwise why not (then dictation runs as usual)."""
    if ctx is None or not ctx.selected.strip():
        return "no selection"
    if ctx.selected_cut:
        return "selection too long"
    if ctx.read_only:
        return "read-only field"
    if ctx.app.lower() in TERMINALS:
        return "terminal"
    return ""


def _block(tag: str, text: str) -> str:
    return f"<{tag}>\n{text}\n</{tag}>\n" if text else ""


def build_prompt(instruction: str, ctx: FocusContext, terms: list[str]) -> str:
    return (_block("app", ctx.app) + _block("window", ctx.window) + _block("before_selection", ctx.before[-300:])
            + _block("after_selection", ctx.after[:200]) + _block("terms", ", ".join(dict.fromkeys(t for t in terms if t)))
            + _block("selected", ctx.selected) + _block("instruction", instruction))


def _strip_fence(text: str) -> str:
    t = text.strip()
    if t.startswith("```") and t.endswith("```") and t.count("\n") >= 2:
        t = t.split("\n", 1)[1].rsplit("\n", 1)[0]
    return t


async def rewrite(router: Router | None, instruction: str, ctx: FocusContext, terms: list[str] | None = None,
                  timeout_s: float = 20.0) -> str | None:
    """The text that replaces the selection, or None (nothing is typed then)."""
    instruction = instruction.strip()
    if router is None or not instruction or not ctx.selected.strip():
        return None
    sel = ctx.selected
    req = ChatRequest(stable=[SYSTEM], messages=[{"role": "user", "content": build_prompt(instruction, ctx, terms or [])}],
                      max_tokens=min(8000, 200 + len(sel) * 4), effort="low", thinking=False, timeout_s=timeout_s)

    async def run() -> str:
        text = ""
        async for delta in router.stream("fast", req, StreamResult()):
            text += delta
        return text

    try:
        out = _strip_fence(await asyncio.wait_for(run(), timeout_s))
    except Exception as e:  # noqa: BLE001 - timeout, no model, provider error: leave the selection alone
        log.info("rewrite failed (%s); the selection is left as it was", type(e).__name__)
        return None
    if not out or len(out) > max(len(sel) * 4, len(sel) + 600):
        log.info("rewrite discarded (%d -> %d chars)", len(sel), len(out))
        return None
    return out
