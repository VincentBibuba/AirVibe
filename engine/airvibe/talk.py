"""Conversation mode for Vibe: the agent's reply is read aloud, then AirVibe listens for the answer.

Voice to an agent used to be one way: say a command, read the reply on the overlay, press the key and talk
again. With conversation mode on ("对话模式" / "会話モード" / "conversation mode", the overlay's 对话 button, or
``talk = true`` in ``[vibe]``), a reply from the agent the user last spoke to is shown in full on the overlay and
read aloud in a spoken form (no code blocks, tables, URLs or long paths; capped at ``talk_max_chars``, the rest
"on screen"). When it has been read, the mic opens for ``talk_listen_s``; what the user says goes to the same
agent word for word, and silence closes the mic without a sound.

Barge-in: the talk key, the dictation key, the overlay's mic or stop button stop the voice at once (always on);
starting to speak stops it too with ``talk_barge_voice`` (off by default: on loudspeakers the mic hears the voice
itself). Nothing is read while ``in_call()`` holds the voice back.

The same voice and queue read AirVibe's own spoken lines: digests, questions a chat or bot waits on,
confirmations. One utterance at a time, never two at once; those lines are spoken only with the "播报" switch on
(``announce``, default off), and answers to the user's own spoken commands also while conversation mode is on.
With "播报" off, a question that starts waiting plays a short sound instead (:mod:`airvibe.chime`), on the
same queue, once per burst, never while ``in_call()`` holds the voice back. During quiet hours
(:class:`QuietHours`) nothing is read and no sound is played: ``quiet()`` holds the voice back like
``in_call()``, and nothing skipped is played later. How loud each kind of sound is: :class:`Volumes`, applied
to every 40 ms block as it goes out, so a change reaches what is playing.

Voices are free (owner's rule): by default Microsoft's neural voices through edge-tts (online; Xiaoxiao, Nanami,
Ava), with Windows' own SAPI voices (offline, on the CPU) when edge-tts is missing or offline; ``talk_tts`` =
"auto" starts with the local voice (faster first sound) and "windows" never goes online. Everything is read at
``talk_rate`` (1.5x). Each sentence gets the voice of its own language, so a reply that switches between Chinese,
Japanese and English is read by the right voices.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import logging
import math
import queue
import re
import threading
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from .chime import GAP_S

log = logging.getLogger(__name__)

RATE = 24000  # what is played; every voice is resampled to it
SOUND_ASK = "sound:ask"  # the ask sound's queue kind: a newer one replaces a queued one
TEST = "test:"  # the settings window's 试听: TEST + a kind of VOLUMES


@dataclass
class TalkSettings:
    """``[vibe]`` keys of conversation mode (read once at start; the on/off state changes at runtime)."""

    talk: bool = False  # conversation mode at start; the overlay button and "对话模式" / "结束对话" switch it
    talk_tts: str = "edge"  # "edge": neural voices, Windows offline; "auto": Windows first; "windows": offline only
    talk_rate: float = 1.5  # speed of every voice (1 = the voice's normal speed; 0.5-3)
    talk_max_chars: int = 300  # longer replies are read up to a sentence end, the rest is "on screen"
    talk_listen_s: float = 8.0  # after reading, listen this long for the answer (0 = do not listen)
    talk_barge_voice: bool = False  # speaking stops the voice (needs a headset: on loudspeakers it hears itself)
    talk_voices: dict[str, str] = field(default_factory=dict)  # zh/ja/en -> part of a Windows voice name or an edge voice

    @classmethod
    def from_config(cls, vibe: dict | None) -> TalkSettings:
        vibe = vibe or {}
        s = cls(**{k: vibe[k] for k in cls.__dataclass_fields__ if k in vibe})
        if s.talk_tts not in ("auto", "windows", "edge"):
            s.talk_tts = "edge"
        try:
            s.talk_rate = min(3.0, max(0.5, float(s.talk_rate)))
        except (TypeError, ValueError):
            s.talk_rate = 1.5
        try:
            s.talk_max_chars = max(40, int(s.talk_max_chars))
        except (TypeError, ValueError):
            s.talk_max_chars = 300
        try:
            s.talk_listen_s = max(0.0, float(s.talk_listen_s))
        except (TypeError, ValueError):
            s.talk_listen_s = 8.0
        s.talk_voices = {str(k): str(v) for k, v in (s.talk_voices or {}).items()} if isinstance(s.talk_voices, dict) else {}
        return s


# ---- the voice command --------------------------------------------------------------------------------
_PRE = r"^\s*(?:请|帮我|给我|麻烦|那就|好的?|ok(?:ay)?)?\s*[,，、]?\s*"
_END = r"\s*(?:吧|啊|了|一下|下|ね|よ|ください|please)?\s*[。．.!！?？]*\s*$"
_DUI = r"(?:对话|對話)"
_ON = re.compile(
    _PRE + r"(?:(?:开启|开|打开|进入|切换到|切到|换到|切换成|改成|开始)\s*" + _DUI + r"\s*模式|" + _DUI + r"\s*模式(?:\s*(?:开|开启|打开|启动))?"
    r"|开始\s*" + _DUI
    + r"|会話モード(?:に(?:して|切り替えて|する)|を?(?:オン|開始)(?:にして)?|で)?|会話を始め(?:よう|て|ましょう)"
    r"|(?:start|enter|turn\s+on|switch\s+to)\s+(?:the\s+)?(?:conversation|talk)(?:\s+mode)?|(?:conversation|talk)\s+mode(?:\s+on)?)"
    + _END, re.IGNORECASE)
# "结束对话" / "停止对话" alone also closes a session (vibe_hub's close command): they mean "talk off" only
# while conversation mode is on; with 模式 named they always do
_OFF_MODE = re.compile(
    _PRE + r"(?:(?:关闭|关掉|关|退出|结束|停止|停掉)\s*" + _DUI + r"\s*模式|" + _DUI + r"\s*模式\s*(?:关|关闭|关掉|结束|退出)"
    r"|会話モード(?:を?(?:終了|オフ|止めて|やめて|終わって|終わりにして)(?:して)?)|会話(?:を)?(?:終わり|終了)(?:にして|して)?"
    r"|(?:end|stop|exit|leave|turn\s+off)\s+(?:the\s+)?(?:conversation|talk)\s+mode|(?:conversation|talk)\s+mode\s+off"
    r"|(?:end|stop)\s+(?:the\s+)?conversation)" + _END, re.IGNORECASE)
_OFF_BARE = re.compile(_PRE + r"(?:结束|停止|退出)\s*" + _DUI + _END, re.IGNORECASE)


def parse_talk_command(text: str, on: bool = False) -> str | None:
    """"on", "off", or None when ``text`` is not this command (it goes on as usual). ``on``: conversation mode
    is on now, so a bare "结束对话" ends it instead of closing the session."""
    text = text or ""
    if _OFF_MODE.match(text) or (on and _OFF_BARE.match(text)):
        return "off"
    if _ON.match(text):
        return "on"
    return None


_BO = r"(?:语音)?(?:播报|播放提醒)"
_ANN_ON = re.compile(
    _PRE + r"(?:(?:打开|开启|开|启用|恢复)\s*" + _BO + r"|" + _BO + r"\s*[,，、]?\s*(?:打开|开启|开|启用|on)"
    r"|読み上げ\s*(?:を)?\s*(?:オン|開始|on)(?:にして)?|アナウンス\s*(?:を)?\s*(?:オン|on)(?:にして)?"
    r"|(?:turn\s+on|enable|unmute)\s+(?:the\s+)?(?:voice\s+)?announcements?|(?:voice\s+)?announcements?\s+on)"
    + _END, re.IGNORECASE)
_ANN_OFF = re.compile(
    _PRE + r"(?:(?:关闭|关掉|关上|关|停止|停掉|禁用|别|不要)\s*" + _BO + r"(?:\s*了)?|" + _BO + r"\s*[,，、]?\s*(?:关闭|关掉|关|off)"
    r"|読み上げ\s*(?:を)?\s*(?:オフ|停止|止めて|やめて|off)(?:にして)?|アナウンス\s*(?:を)?\s*(?:オフ|off)(?:にして)?"
    r"|(?:turn\s+off|disable|mute|stop)\s+(?:the\s+)?(?:voice\s+)?announcements?|(?:voice\s+)?announcements?\s+off)"
    + _END, re.IGNORECASE)


def parse_announce_command(text: str) -> str | None:
    """"播报开" / "关闭播报" / "読み上げオン" / "announcements off": "on", "off", or None when ``text`` is not
    this command (the whole utterance must be it, so a sentence that mentions 播报 still goes to the agent)."""
    text = text or ""
    if _ANN_OFF.match(text):
        return "off"
    if _ANN_ON.match(text):
        return "on"
    return None


SAID = {
    "on": {"zh": "对话模式开了：回复会读出来，读完我接着听。说「结束对话」关掉。",
           "ja": "会話モードにしました。返事を読み上げて、そのまま次を聞きます。「会話終了」で止めます。",
           "en": "Conversation mode on: replies are read aloud and I listen for your answer. Say \"end conversation\" to stop."},
    "off": {"zh": "对话模式关了。", "ja": "会話モードを終了しました。", "en": "Conversation mode off."},
    "test:announce": {"zh": "播报的音量是这样。", "ja": "読み上げの音量です。", "en": "This is how loud read-outs are."},
    "test:reply": {"zh": "对话朗读的音量是这样。", "ja": "会話の返事の音量です。", "en": "This is how loud replies are."},
    "announce_on": {"zh": "语音播报开了。", "ja": "読み上げをオンにしました。", "en": "Voice announcements on."},
    "announce_off": {"zh": "语音播报关了。", "ja": "読み上げをオフにしました。", "en": "Voice announcements off."},
}
NO_VOICE = {"zh": "没有{lang}的朗读语音：在 Windows 设置 › 时间和语言 › 语音 里添加，或安装 edge-tts",
            "ja": "{lang}の読み上げ音声がありません：Windows の設定 › 時刻と言語 › 音声 で追加するか、edge-tts を入れてください",
            "en": "No voice for {lang}: add one in Windows Settings › Time & language › Speech, or install edge-tts"}
LANG_NAME = {"zh": {"zh": "中文", "ja": "日语", "en": "英语"}, "ja": {"zh": "中国語", "ja": "日本語", "en": "英語"},
             "en": {"zh": "Chinese", "ja": "Japanese", "en": "English"}}
ON_SCREEN = {"zh": "详细内容见屏幕。", "ja": "詳しくは画面を見てください。", "en": "Details are on screen."}


def said(key: str, lang: str) -> str:
    return SAID[key].get(lang, SAID[key]["en"])


# ---- what is read -------------------------------------------------------------------------------------
_KANA = re.compile(r"[぀-ヿㇰ-ㇿｦ-ﾟ]")
_HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿]")
_LATIN = re.compile(r"[A-Za-z]")
_FENCE = re.compile(r"^\s*(```|~~~).*?(?:^\s*\1[^\n]*$|\Z)", re.DOTALL | re.MULTILINE)
# up to a space, a closing mark, or Chinese and Japanese text that follows without a space
URL = re.compile(r"(?:https?://|www\.)[^\s)>\]`\u3000-\u30ff\u3400-\u9fff\uff00-\uffef]+", re.IGNORECASE)
_MDLINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_WINPATH = re.compile(r"(?:[A-Za-z]:|\\\\)[\\/][^\s,，。、;；:：)）\]'\"`]*")
_POSIXPATH = re.compile(r"(?<![\w.])(?:~|\.{1,2})?(?:/[\w.@+-]+){2,}/?|(?<![\w/])[\w.@+-]+(?:/[\w.@+-]+){2,}/?")
# what pointed at a removed URL: "详情见" / "参见：" / "詳細は" / "see" / "details at", left before a full stop
_POINTER = re.compile(r"[，,、]?\s*(?:(?:详情|详细|具体)?请?(?:见|参见|参考|看)|詳細は|詳しくは|see|details\s+at)\s*[:：]?\s*"
                      r"(?=[。．.!！?？\n]|$)", re.IGNORECASE)
_INLINE = re.compile(r"`([^`\n]*)`")
_SENT_END = re.compile(r"(?<=[。！？!?；;\n])|(?<=\.)(?=\s)")  # after a full stop ("v1.2" and "a.py" stay whole)


def doc_lang(text: str, hint: str = "zh") -> str:
    """The reply's main language: Japanese when it has kana, Chinese when it has Han characters, English when
    it is Latin letters, else ``hint``."""
    kana, han = len(_KANA.findall(text)), len(_HAN.findall(text))
    if kana and kana >= 0.3 * (kana + han):  # Japanese prose is mostly kana; a Chinese reply may quote some
        return "ja"
    if han:
        return "zh"
    if _LATIN.search(text):
        return "en"
    return hint if hint in ("zh", "ja", "en") else "zh"


def _short_path(m: re.Match) -> str:
    """A path is read as its file name when it has one ("src/overlay/overlay.js" -> "overlay.js"), else dropped."""
    last = re.split(r"[\\/]", m.group(0).rstrip("\\/"))[-1]
    return last if "." in last.strip(".") and len(last) <= 40 else ""


def site_names(text: str) -> str:
    """Each address as its site ("staging.example.com"): :func:`speakable` leaves addresses out, but in a question one may
    be what is asked about."""
    return URL.sub(lambda m: re.match(r"(?:https?://)?(?:www\.)?([^/?#]*)", m[0], re.IGNORECASE)[1], text)


def speakable(text: str, max_chars: int = 300, hint: str = "zh") -> str:
    """The reply as it is read aloud: no code blocks, tables, URLs, long paths or Markdown marks; at most
    ``max_chars`` (cut at a sentence end); "details are on screen" when anything was left out."""
    text = (text or "").replace("\r\n", "\n")
    lang = doc_lang(text, hint)
    omitted = False
    t, n = _FENCE.subn("\n", text)
    omitted |= n > 0
    lines = []
    for line in t.split("\n"):
        s = line.strip()
        if s.startswith("|") or re.fullmatch(r"[-=*_|:\s]{3,}", s or "x"):  # a table row or a rule
            omitted |= s.startswith("|")
            continue
        s = re.sub(r"^#{1,6}\s+", "", s)  # heading
        s = re.sub(r"^>\s?", "", s)  # quote
        s = re.sub(r"^(?:[-*+•]|\d+[.)])\s+", "", s)  # list mark
        if re.match(r"\[ask\]", s, re.IGNORECASE):  # a worker's "[ask] question | option | option"
            s = re.sub(r"\s*\|\s*", "，" if _HAN.search(s) or _KANA.search(s) else ", ", s[5:].strip())
        s = re.sub(r"[→›»⇒➜]\s*", "", s)
        lines.append(s)
    t = "\n".join(lines)
    t = _MDLINK.sub(r"\1", t)
    t, n = URL.subn("", t)
    omitted |= n > 0
    t = _POINTER.sub("", t)  # "详情见 <URL>" / "see <URL>" without the URL
    t = _INLINE.sub(lambda m: m.group(1) if len(m.group(1)) <= 30 else "", t)
    t, n1 = _WINPATH.subn(_short_path, t)
    t, n2 = _POSIXPATH.subn(_short_path, t)
    omitted |= bool(n1 or n2)
    t = re.sub(r"(\*\*|__|~~)", "", t)
    t = re.sub(r"(?<!\w)[*_](?=\S)|(?<=\S)[*_](?!\w)", "", t)
    t = re.sub(r"[ \t]+", " ", t)
    t = re.sub(r"\s*\n\s*", "\n", t).strip()
    t = re.sub(r"\(\s*\)|（\s*）|\[\s*\]", "", t)
    # each line ends as a sentence (a list item has no full stop of its own)
    out = []
    for line in t.split("\n"):
        line = line.strip(" ：:")
        if not re.search(r"[\w぀-ヿ㐀-鿿]", line):
            continue
        if not re.search(r"[。！？!?.；;…]$", line):
            line += "。" if _HAN.search(line) or _KANA.search(line) else "."
        out.append(line)
    t = "\n".join(out)
    if len(t) > max_chars:
        cut = t[:max_chars]
        ends = [m.end() for m in re.finditer(r"[。！？!?；;\n]|\.(?=\s)", cut)]
        t = cut[: ends[-1]] if ends and ends[-1] >= max_chars * 0.4 else cut
        omitted = True
    if not t.strip():
        return ""
    if omitted:
        t = t.rstrip() + ("\n" if t.rstrip()[-1:] in ".!?;" else "") + ON_SCREEN[lang]
    return t.strip()


def segments(text: str, hint: str = "zh", limit: int = 160) -> list[tuple[str, str]]:
    """Sentences grouped by language -> [(lang, text)]: a sentence with kana is Japanese, one with Han
    characters takes the reply's language (Japanese replies use kanji too), one with Latin letters only is
    English; neighbours in the same language are joined up to ``limit`` characters (the first one short, so the
    voice starts soon)."""
    main = doc_lang(text, hint)
    out: list[tuple[str, str]] = []
    for s in _SENT_END.split(text or ""):
        s = s.strip()
        if not re.search(r"[\w぀-ヿ㐀-鿿]", s):
            continue
        if _KANA.search(s):
            lang = "ja"
        elif _HAN.search(s):
            lang = main if main in ("zh", "ja") else "zh"
        elif _LATIN.search(s):
            lang = "en"
        else:  # numbers only: the language around it
            lang = out[-1][0] if out else main
        cap = 60 if len(out) == 1 else limit
        if out and out[-1][0] == lang and len(out[-1][1]) + len(s) <= cap:
            sep = " " if lang == "en" else ""
            out[-1] = (lang, out[-1][1] + sep + s)
        else:
            out.append((lang, s))
    return out


# ---- voices -------------------------------------------------------------------------------------------
class Backend(Protocol):
    name: str

    def has(self, lang: str) -> bool: ...

    def synth(self, text: str, lang: str) -> np.ndarray | None: ...  # float32 mono at RATE


_LCID = {"zh": 0x804, "ja": 0x411, "en": 0x409}
_CATEGORIES = (r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech_OneCore\Voices",
               r"HKEY_LOCAL_MACHINE\SOFTWARE\Microsoft\Speech\Voices")


class WindowsVoice:
    """Windows' installed speech voices through SAPI (comtypes), OneCore ones first; synthesis into memory on
    the CPU (about 0.07 s for 6 s of speech). Not thread-safe: the Speaker uses it from one thread only."""

    name = "windows"

    def __init__(self, prefer: dict[str, str] | None = None, rate: float = 1.0) -> None:
        self.prefer = {k: v for k, v in (prefer or {}).items() if "Neural" not in v}
        self.rate = sapi_rate(rate)
        self._voice = None
        self._tokens: dict[str, object] = {}
        self._failed = False

    def _init(self) -> bool:
        if self._voice is not None or self._failed:
            return not self._failed
        try:
            import comtypes
            import comtypes.client

            comtypes.CoInitialize()
            self._voice = comtypes.client.CreateObject("SAPI.SpVoice")
            for cat_id in _CATEGORIES:
                cat = comtypes.client.CreateObject("SAPI.SpObjectTokenCategory")
                cat.SetId(cat_id, False)
                toks = cat.EnumerateTokens()
                for i in range(toks.Count):
                    tok = toks.Item(i)
                    langs = {int(x, 16) for x in (tok.GetAttribute("Language") or "").split(";") if x.strip()}
                    desc = tok.GetDescription()
                    for lang, lcid in _LCID.items():
                        want = self.prefer.get(lang, "")
                        if lcid not in langs:
                            continue
                        if lang not in self._tokens or (want and want.lower() in desc.lower()
                                                        and want.lower() not in self._tokens[lang].GetDescription().lower()):
                            self._tokens[lang] = tok
        except Exception:  # no SAPI (not Windows, or comtypes missing)
            log.info("no Windows speech voices", exc_info=True)
            self._failed = True
            self._voice = None
        return not self._failed

    def has(self, lang: str) -> bool:
        return self._init() and lang in self._tokens

    def synth(self, text: str, lang: str) -> np.ndarray | None:
        if not self.has(lang):
            return None
        import comtypes.client

        stream = comtypes.client.CreateObject("SAPI.SpMemoryStream")
        fmt = comtypes.client.CreateObject("SAPI.SpAudioFormat")
        fmt.Type = 26  # SAFT24kHz16BitMono
        stream.Format = fmt
        self._voice.Voice = self._tokens[lang]
        self._voice.Rate = self.rate
        self._voice.AudioOutputStream = stream
        self._voice.Speak(text, 0x02)  # SVSFIsNotXML: the text is never read as SAPI markup
        data = bytes(stream.GetData())
        return np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768.0


def sapi_rate(speed: float) -> int:
    """SAPI's Rate (-10..10) for a speed factor: +10 is about 3x, so each step is 3 ** 0.1 (measured on Huihui
    and Zira: Rate 4 = 1.55x and 1.60x)."""
    return max(-10, min(10, round(10 * math.log(max(speed, 0.1)) / math.log(3))))


def edge_rate(speed: float) -> str:
    """edge-tts's rate for a speed factor: "+50%" = 1.5x (measured: 1.49-1.50x on all six voices tried)."""
    return f"{round((speed - 1) * 100):+d}%"


# the nicest free voice per language: Microsoft's neural voices, the same service as Edge's read-aloud
EDGE_VOICES = {"zh": "zh-CN-XiaoxiaoNeural", "ja": "ja-JP-NanamiNeural", "en": "en-US-AvaNeural"}


class EdgeVoice:
    """edge-tts (free, online; optional package): Microsoft's neural voices from the Edge browser's read-aloud.
    After a failure (offline) it is skipped for a minute, so a reply is not held up sentence by sentence."""

    name = "edge"
    online = True  # slow to start (about 1 s): the Speaker fetches a waiting line's first piece ahead
    RETRY_S = 60.0

    def __init__(self, prefer: dict[str, str] | None = None, rate: float = 1.0) -> None:
        self.voices = {**EDGE_VOICES, **{k: v for k, v in (prefer or {}).items() if "Neural" in v}}
        self.rate = edge_rate(rate)
        self._down_until = 0.0
        try:
            import edge_tts  # noqa: F401

            self.available = True
        except ImportError:
            self.available = False

    def has(self, lang: str) -> bool:
        return self.available and lang in self.voices and time.monotonic() >= self._down_until

    def synth(self, text: str, lang: str) -> np.ndarray | None:
        if not self.has(lang):
            return None
        import io

        import edge_tts
        import soundfile as sf
        import soxr

        async def fetch() -> bytes:
            buf = bytearray()
            async for chunk in edge_tts.Communicate(text, self.voices[lang], rate=self.rate).stream():
                if chunk.get("type") == "audio":
                    buf += chunk["data"]
            return bytes(buf)

        try:
            data = asyncio.run(asyncio.wait_for(fetch(), 15))
            x, sr = sf.read(io.BytesIO(data), dtype="float32")
        except Exception:
            log.info("edge-tts failed; skipped for %.0f s", self.RETRY_S, exc_info=True)
            self._down_until = time.monotonic() + self.RETRY_S
            return None
        if x.ndim > 1:
            x = x.mean(axis=1)
        return soxr.resample(x, sr, RATE).astype(np.float32) if sr != RATE else x


def backends_for(settings: TalkSettings) -> list[Backend]:
    win = WindowsVoice(settings.talk_voices, settings.talk_rate)
    edge = EdgeVoice(settings.talk_voices, settings.talk_rate)
    if settings.talk_tts == "windows":
        return [win]
    if settings.talk_tts == "auto":
        return [win, edge]
    return [edge, win]


class Sink(Protocol):
    def write(self, block: np.ndarray) -> None: ...  # blocks until there is room

    def close(self, drop: bool) -> None: ...


class SpeakerSink:
    """The default output device (PyAudioWPatch on Windows, sounddevice elsewhere: airvibe.audio.mic)."""

    def __init__(self) -> None:
        from .audio.mic import SpeakerStream

        self._out = SpeakerStream(RATE)

    def write(self, block: np.ndarray) -> None:
        self._out.write(block)

    def close(self, drop: bool) -> None:
        self._out.close(drop)


class Speaker:
    """Reads segments aloud: one thread synthesises (the voices stay in it; COM objects are not shared) while
    the caller's thread plays the previous segment in 40 ms blocks, so ``stop()`` silences it within one block."""

    BLOCK = int(RATE * 0.04)

    def __init__(self, backends: list[Backend], sink_factory: Callable[[], Sink] | None = None) -> None:
        self.backends = backends
        self.sink_factory = sink_factory or SpeakerSink
        self._stop = threading.Event()
        self._pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="airvibe-tts")
        # an online voice's first piece of a line that waits its turn, fetched while the current one plays
        self._ahead = ThreadPoolExecutor(max_workers=1, thread_name_prefix="airvibe-tts-ahead")
        self._early: dict[tuple[str, str], Future] = {}
        self.gain: Callable[[], float] = lambda: 1.0  # the volume now (0-1), asked for every block
        self._level: float | None = None  # the last block's volume; None: nothing of this line played yet
        self.missing: set[str] = set()  # languages that no voice could read (told once)
        self.playing = False
        self.last_played = 0.0  # monotonic time the voice last made a sound (the always-on mic ignores it)

    def stop(self) -> None:
        self._stop.set()
        self._early.clear()

    def prefetch(self, parts: list[tuple[str, str]]) -> None:
        """A line waits for its turn: with an online voice first in line (edge), fetch its first piece now, so it
        starts right after the one being read instead of a second later. A local voice is fast enough as it is
        (and its COM objects must stay in the synthesis thread)."""
        first = self.backends[0] if self.backends else None
        if not parts or first is None or not getattr(first, "online", False) or parts[0] in self._early:
            return
        lang, text = parts[0]
        if first.has(lang):
            self._early[(lang, text)] = self._ahead.submit(first.synth, text, lang)
            while len(self._early) > 4:
                self._early.pop(next(iter(self._early)))

    def _synth(self, text: str, lang: str) -> np.ndarray | None:
        early = self._early.pop((lang, text), None)
        if early is not None:
            try:
                x = early.result(timeout=20)
            except Exception:  # noqa: BLE001 - fetched ahead and failed: the voices are tried below
                x = None
            if x is not None and x.size:
                return x
        for b in self.backends:
            if self._stop.is_set():
                return None
            try:
                if not b.has(lang):
                    continue
                x = b.synth(text, lang)
            except Exception:
                log.warning("voice %s failed", getattr(b, "name", b), exc_info=True)
                continue
            if x is not None and x.size:
                return x
        self.missing.add(lang)
        return None

    def _write(self, sink: Sink, x: np.ndarray) -> None:
        """``x`` to the sound card block by block, each at the volume of that moment (the samples themselves keep
        none). A change fades over one block, so it does not click."""
        self.playing = True
        for i in range(0, x.size, self.BLOCK):
            if self._stop.is_set():
                break
            block = x[i: i + self.BLOCK]
            now = self.gain()
            was = now if self._level is None else self._level
            self._level = now
            level = now if was == now else np.linspace(was, now, block.size, dtype=np.float32)
            sink.write(np.clip(block * level, -1.0, 1.0))
            self.last_played = time.monotonic()

    def _play_all(self, parts: list[tuple[str, str]]) -> bool:
        q: queue.Queue = queue.Queue(maxsize=2)
        self._level = None

        def produce() -> None:
            try:
                for lang, text in parts:
                    if self._stop.is_set():
                        break
                    x = self._synth(text, lang)
                    if x is not None:
                        q.put(x)
            finally:
                q.put(None)

        self._pool.submit(produce)
        sink = None
        try:
            while True:
                x = q.get()
                if x is None:
                    break
                if self._stop.is_set():
                    continue  # drain, so the producer is never stuck on a full queue
                if sink is None:
                    sink = self.sink_factory()
                self._write(sink, x)
        finally:
            self.playing = False
            if sink is not None:
                sink.close(drop=self._stop.is_set())
                self.last_played = time.monotonic()
        return not self._stop.is_set()

    async def speak(self, parts: list[tuple[str, str]]) -> bool:
        """Read ``parts`` aloud; True when it reached the end, False when it was stopped."""
        self._stop.clear()
        if not parts:
            return True
        return await asyncio.to_thread(self._play_all, parts)

    def _play_samples(self, x: np.ndarray) -> bool:
        sink = None
        self._level = None
        try:
            if not self._stop.is_set():
                sink = self.sink_factory()
                self._write(sink, x)
        finally:
            self.playing = False
            if sink is not None:
                sink.close(drop=self._stop.is_set())
                self.last_played = time.monotonic()
        return not self._stop.is_set()

    async def play(self, x: np.ndarray) -> bool:
        """Play a sound (float32 mono at RATE; the ask sound) the way a line is read: ``stop()`` silences it
        within one block. True when it reached the end."""
        self._stop.clear()
        if x is None or not x.size:
            return True
        return await asyncio.to_thread(self._play_samples, x)


# ---- quiet hours: no voice and no sound at night ---------------------------------------------------
# ``[vibe] quiet_hours`` / ``quiet_start`` / ``quiet_end``, the computer's local time; unset: these
QUIET_ON = False
QUIET_START, QUIET_END = "00:00", "09:00"


def clock(text, default: str) -> dt.time:
    """"HH:MM" as a time of day; ``default`` when it is not one."""
    m = re.fullmatch(r"\s*([01]?\d|2[0-3]):([0-5]\d)\s*", str(text or ""))
    return dt.time(int(m[1]), int(m[2])) if m else clock(default, "00:00")


def quiet_window(now: dt.datetime, start: dt.time, end: dt.time) -> tuple[dt.datetime, dt.datetime] | None:
    """The quiet window ``now`` is in (its start and its end), or None. ``start`` after ``end`` crosses midnight
    (23:00-07:00); ``start`` == ``end`` is no window."""
    day, t = now.date(), now.time()
    at = dt.datetime.combine
    if start < end:
        return (at(day, start), at(day, end)) if start <= t < end else None
    if start > end and t >= start:
        return at(day, start), at(day + dt.timedelta(days=1), end)
    if start > end and t < end:
        return at(day - dt.timedelta(days=1), start), at(day, end)
    return None


class QuietHours:
    """Whether AirVibe's voice is quiet now. ``settings()``: the ``[vibe]`` table as it is now (the settings window
    changes it at once). ``override(True)``: sound on until the end of the quiet window it is in, then quiet again
    by itself the next night."""

    def __init__(self, settings: Callable[[], dict], now: Callable[[], dt.datetime] = dt.datetime.now) -> None:
        self.settings = settings
        self.now = now
        self._until: dt.datetime | None = None  # the override: sound on until then

    def _rule(self) -> tuple[bool, dt.time, dt.time]:
        v = self.settings() or {}
        return (bool(v.get("quiet_hours", QUIET_ON)), clock(v.get("quiet_start"), QUIET_START),
                clock(v.get("quiet_end"), QUIET_END))

    def window(self) -> tuple[dt.datetime, dt.datetime] | None:
        on, start, end = self._rule()
        return quiet_window(self.now(), start, end) if on else None

    @property
    def overridden(self) -> bool:
        if self._until is not None and self.now() >= self._until:
            self._until = None
        return self._until is not None

    def active(self) -> bool:
        """Quiet now: inside the window and not overridden."""
        return self.window() is not None and not self.overridden

    def override(self, on: bool) -> bool:
        """Sound on for now (``on``) or quiet again; False when there is no quiet window now to override."""
        w = self.window() if on else None
        self._until = w[1] if w else None
        return self._until is not None or not on

    def snapshot(self) -> dict:
        on, start, end = self._rule()
        now = self.now()
        if on and start != end:  # when the tray should look again: the next start or end of a window
            nxt = [dt.datetime.combine(now.date() + dt.timedelta(days=d), t) for d in (0, 1) for t in (start, end)]
            nxt = min(x for x in nxt if x > now).timestamp()
        else:
            nxt = None
        return {"on": on, "start": start.strftime("%H:%M"), "end": end.strftime("%H:%M"), "active": self.active(),
                "override": self.overridden, "until": self._until.timestamp() if self.overridden else None, "next": nxt}


# ---- volumes ----------------------------------------------------------------------------------------
# what AirVibe plays, by kind -> its ``[vibe]`` key and default (0-1): its own lines ("播报"), the replies read in
# conversation mode, the ask sound
VOLUMES = {"announce": ("announce_volume", 1.0), "reply": ("talk_volume", 1.0), "ask": ("ask_volume", 0.6)}
MASTER = ("master_volume", 1.0)  # multiplies all of them


def volume(raw, default: float) -> float:
    """A volume setting as a number from 0 to 1; ``default`` when it is not one."""
    try:
        v = float(raw)
    except (TypeError, ValueError):
        return default
    return min(1.0, max(0.0, v)) if math.isfinite(v) else default


class Volumes:
    """How loud each kind of sound is now. ``settings()``: the ``[vibe]`` table as it is now (the settings window
    and ``airvibe config`` change it at once)."""

    def __init__(self, settings: Callable[[], dict]) -> None:
        self.settings = settings

    def _read(self, key: str, default: float) -> float:
        return volume((self.settings() or {}).get(key, default), default)

    def silent(self, kind: str) -> str:
        """Why ``kind`` makes no sound: "mute" (``mute_all``), "master" or "own" (that volume is 0); "" = it does."""
        if (self.settings() or {}).get("mute_all", False):
            return "mute"
        return "master" if self._read(*MASTER) <= 0 else "own" if self._read(*VOLUMES[kind]) <= 0 else ""

    def __call__(self, kind: str) -> float:
        return 0.0 if self.silent(kind) else self._read(*MASTER) * self._read(*VOLUMES[kind])


# ---- the turn: reply -> speak -> (barge-in | done -> listen -> send) ----------------------------------
class Listener(Protocol):
    """One recording at a time. ``cancel`` that comes before ``hear`` has started makes that ``hear`` return ""
    at once (Talk calls it only while a hear is pending, so it is never left over for a later one)."""

    async def hear(self, timeout_s: float | None, on_speech: Callable[[], None] | None = None) -> str: ...

    def expire_in(self, seconds: float) -> None: ...  # no speech by then: stop and hear nothing

    def cancel(self) -> None: ...  # stop now; nothing is heard


class Talk:
    """The conversation state machine and AirVibe's only voice. ``reply`` is called with every finished reply (on
    the event loop); replies of the agent the user last sent to (``peer``) are read, then the mic listens and
    ``send`` gets what was said. ``say`` queues AirVibe's own lines on the same voice, so nothing is ever read over
    something else. States: "off", "idle" (on, waiting for a reply), "speaking", "listening".

    ``announce`` is the "播报" switch: unsolicited lines (digests, questions waiting on the user) are read
    only while it is on; answers to the user's own commands also while conversation mode is on. With it off, a
    new question plays ``chime`` instead (``ask_chime``); None = no sound (tests).

    ``volume`` gives each kind's volume now (:class:`Volumes`). A line whose volume is 0 (or muted) when its turn
    comes is not read, and nothing is listened for; one that is being read goes on at the new volume."""

    MAX_PENDING = 8

    def __init__(self, settings: TalkSettings, emit: Callable[[dict], None], speaker: Speaker | None = None,
                 lang: str = "zh", in_call: Callable[[], bool] = lambda: False, announce: bool = False,
                 chime: Callable[[], np.ndarray | None] | None = None,
                 quiet: Callable[[], bool] = lambda: False, volume: Callable[[str], float] = lambda kind: 1.0) -> None:
        self.settings = settings
        self.emit = emit
        self.lang = lang
        self.in_call = in_call
        self.quiet = quiet  # quiet hours now (QuietHours.active): nothing is read or played
        self.volume = volume  # a kind of VOLUMES -> its volume now, 0-1
        self._speaker = speaker
        self.listener: Listener | None = None  # set by the server (the mic); None = read only, no listening
        self.send: Callable[[str], Awaitable[object]] | None = None  # routes what the user said (VibeHub.command)
        self.on = bool(settings.talk)
        self.announce = bool(announce)
        self.state = "idle" if self.on else "off"
        self.agent: int | None = None  # whose reply is being read or answered
        self.peer: int | None = None  # the agent the user last sent a command to
        self._task: asyncio.Task | None = None
        self._listen: asyncio.Task | None = None  # the recording this turn opened, while it runs
        # (session or None for AirVibe's own line, text, listen afterwards, kind), oldest first; a newer line of the
        # same kind replaces a queued one ("done:2", "ask:<key>": only the latest of each is still news)
        self._pending: list[tuple[int | None, str, bool, str]] = []
        self._why = ""  # why the voice stopped: "key", "button", "voice", "off"
        self._told_missing: set[str] = set()
        self.chime = chime  # the ask sound as configured now (airvibe.chime.AskSound)
        self._chimed_at = -1e9
        self._sounds: dict[str, np.ndarray] = {}  # queued sounds by kind (SOUND_ASK, TEST + "ask"): their samples

    @property
    def speaker(self) -> Speaker:
        if self._speaker is None:
            self._speaker = Speaker(backends_for(self.settings))
        return self._speaker

    def snapshot(self) -> dict:
        return {"type": "vibe_talk", "on": self.on, "state": self.state, "agent": self.agent,
                "barge_voice": self.settings.talk_barge_voice}

    def _set_state(self, state: str, agent: int | None = None) -> None:
        self.state = state
        self.agent = agent
        self.emit(self.snapshot())

    def set(self, on: bool) -> None:
        if not on:
            self.stop("off")
        self.on = on
        self._set_state("idle" if on else "off")

    def set_announce(self, on: bool) -> None:
        """The "播报" switch: off silences AirVibe's lines at once (the one being read and the queued ones); a reply
        of conversation mode goes on."""
        self.announce = bool(on)
        if on:
            return
        self._pending = [p for p in self._pending if p[0] is not None or p[3] in self._sounds or p[3].startswith(TEST)]
        if self.active and self.state == "speaking" and self.agent is None and self._speaker is not None:
            self._why = "off"
            self._speaker.stop()

    def may_say(self, own: bool = False) -> bool:
        """AirVibe's own line would be read now: "播报" on, or ``own`` (an answer to the user's command) with
        conversation mode on; never while ``in_call()`` or ``quiet()`` holds the voice back, nor at volume 0."""
        return ((self.announce or (own and self.on)) and not self.in_call() and self.volume("announce") > 0
                and not self._hushed("line"))

    def sent(self, n: int) -> None:
        """The user sent a command to session ``n``: its replies are the ones read."""
        self.peer = n
        self._pending = [p for p in self._pending if p[0] is None]  # older replies are stale now

    @property
    def active(self) -> bool:
        """Reading aloud or listening for the answer."""
        return self._task is not None and not self._task.done()

    def reply(self, n: int, text: str) -> bool:
        """A reply from session ``n`` finished; True when it will be read aloud (no spoken digest then)."""
        if not self.on or n != self.peer or self.in_call() or not speakable(text, self.settings.talk_max_chars, self.lang):
            return False
        if self.volume("reply") <= 0 or self._hushed("reply"):
            return False
        self._queue(n, text, True)
        return True

    def say(self, text: str, listen: bool = False, kind: str = "", own: bool = False) -> bool:
        """AirVibe's own line (a digest, a question a chat waits on, a confirmation) through the same voice, after
        whatever is being read, and the same keys stop it. ``own``: it answers the user's own command (see
        ``may_say``). ``listen``: open the mic afterwards (the answer to a question; conversation mode only).
        ``kind``: a newer line of the same kind replaces a queued one. False when it is not read."""
        if not text.strip() or not self.may_say(own):
            return False
        self._queue(None, text, listen and self.on, kind)
        return True

    def ask_chime(self) -> bool:
        """A question started waiting on the user: when it is not read (with "播报" on it is, unless the
        read-outs' volume is 0), play the ask sound on the voice queue, after whatever is being read. Asks within
        ``chime.GAP_S`` of the last sound are one burst: one sound. Not while ``in_call()``. True when the sound is
        queued."""
        if self.chime is None or self.reads_asks() or self.in_call() or self.volume("ask") <= 0 or self._hushed("ask sound"):
            return False
        now = time.monotonic()
        if now - self._chimed_at < GAP_S:
            return False
        x = self.chime()
        if x is None or not x.size:
            return False
        self._chimed_at = now
        self._sounds[SOUND_ASK] = x
        self._queue(None, "", False, SOUND_ASK)
        return True

    def reads_asks(self) -> bool:
        """A question is read aloud, so it needs no sound: "播报" is on and can be heard."""
        return self.announce and self.volume("announce") > 0

    def _hushed(self, what: str) -> bool:
        """Quiet hours: ``what`` is not read or played (logged); nothing is kept to play later."""
        if not self.quiet():
            return False
        log.info("quiet hours: %s not played", what)
        return True

    def preview(self, kind: str, sound: np.ndarray | None = None) -> bool:
        """The settings window's 试听 for a kind of VOLUMES: ``sound``, else a short line, once on the queue (never over
        a line being read; not while ``in_call()``; also in quiet hours, the user asked for it)."""
        if self.in_call():
            return False
        if sound is not None:
            self._sounds[TEST + kind] = sound
        self._queue(None, "" if sound is not None else said(TEST + kind, self.lang), False, TEST + kind)
        return True

    def drop(self, kind: str) -> None:
        """A queued line or sound is stale (the question was answered elsewhere): it is not played."""
        self._pending = [p for p in self._pending if not (kind and p[3] == kind)]
        self._prune()

    def _prune(self) -> None:
        """Samples of sounds no longer queued are let go."""
        keep = {p[3] for p in self._pending}
        self._sounds = {k: v for k, v in self._sounds.items() if k in keep}

    def _queue(self, n: int | None, text: str, listen: bool, kind: str = "") -> None:
        item = (n, text, listen, kind)
        if not self.active:
            self._task = asyncio.ensure_future(self._turn(n, text, listen, kind))
            return
        same = [i for i, p in enumerate(self._pending) if kind and p[3] == kind]
        if same:  # the queued one of this kind is stale: the newer takes its place in the line
            self._pending[same[0]] = item
            self._ahead(text)
            return
        self._pending.append(item)  # after this turn, unless the user says something first
        del self._pending[:-self.MAX_PENDING]
        self._prune()
        self._ahead(text)

    def _ahead(self, text: str) -> None:
        """The voice starts on a waiting line now (its first piece), so it follows the current one without a gap."""
        if not text.strip():  # a sound
            return
        parts = segments(speakable(text, self.settings.talk_max_chars, self.lang), self.lang)
        self.speaker.prefetch(parts[:1])

    def stop(self, why: str = "button") -> None:
        """Barge-in: stop the voice now and do not listen afterwards (the talk key opens its own recording)."""
        self._pending = []
        self._prune()
        if not self.active:
            return
        self._why = why
        if self._speaker is not None:
            self._speaker.stop()
        if self.listener is not None and self._listen is not None and not self._listen.done():
            self.listener.cancel()  # only the recording this turn opened

    def heard_itself(self, since: float) -> bool:
        """The voice was playing at some point after ``since`` (monotonic): what the always-on mic heard then
        may be the voice itself."""
        sp = self._speaker
        return sp is not None and (sp.playing or sp.last_played >= since)

    def voice_barge(self) -> None:
        """The user started to speak while the voice was on (talk_barge_voice); called from the mic's thread."""
        if self.state == "speaking" and self._speaker is not None:
            self._why = "voice"
            self._speaker.stop()

    def _tell_missing(self) -> None:
        for lang in sorted(self.speaker.missing - self._told_missing):
            self._told_missing.add(lang)
            name = LANG_NAME.get(self.lang, LANG_NAME["en"])[lang]
            self.emit({"type": "vibe_talk_notice", "text": NO_VOICE.get(self.lang, NO_VOICE["en"]).format(lang=name)})

    async def _turn(self, n: int | None, text: str, listen_after: bool = True, kind: str = "") -> None:
        self._why = ""
        self._listen = listen = None
        sound = self._sounds.pop(kind, None) if kind else None
        test = kind.startswith(TEST)
        # whose volume it follows
        source = kind.removeprefix(TEST) if test else "ask" if sound is not None else "announce" if n is None else "reply"
        try:
            if self.volume(source) <= 0:  # turned down since it was queued
                return
            self.speaker.gain = lambda: self.volume(source)
            if not test and self._hushed("queued " + (kind or "line")):  # queued before quiet hours began
                return
            if sound is not None:  # a sound: no state change, nothing listened for
                if not self.in_call():
                    await self.speaker.play(sound)
                return
            if test:  # a line of the settings window: no state change either
                if not self.in_call():
                    await self.speaker.speak(segments(text, self.lang))
                    self._tell_missing()
                return
            spoken = speakable(text, self.settings.talk_max_chars, self.lang)
            self._set_state("speaking", n)
            can_listen = listen_after and self.listener is not None and self.settings.talk_listen_s > 0
            if can_listen and self.settings.talk_barge_voice:  # the mic is open while it reads: speaking stops it
                self._listen = listen = asyncio.ensure_future(self.listener.hear(None, on_speech=self.voice_barge))
            await self.speaker.speak(segments(spoken, self.lang))
            self._tell_missing()
            if self._why not in ("", "voice") or not self.on or self.in_call() or not can_listen:
                return  # stopped by a key or button (the key records on its own), switched off, or in_call() began
            if listen is None:
                self._listen = listen = asyncio.ensure_future(self.listener.hear(self.settings.talk_listen_s))
            else:
                self.listener.expire_in(self.settings.talk_listen_s)  # no effect once the user is speaking
            self._set_state("listening", n)
            heard = (await listen).strip()
            self._listen = listen = None
            if heard and self.on and self.send is not None and self._why in ("", "voice"):
                if n is not None:
                    self.peer = n
                # the user answered: a question queued behind this reply is stale now; plain lines (another
                # session's digest, a confirmation) are still news and are read next
                self._pending = [p for p in self._pending if p[0] is None and not p[2]]
                await self.send(heard)  # word for word; "2号，…" or "结束对话" still work as commands
        except asyncio.CancelledError:
            raise
        except Exception:
            log.warning("conversation turn failed", exc_info=True)
        finally:
            if listen is not None:  # the turn ends with the mic still open: close it and let it finish
                if not listen.done():
                    self.listener.cancel()
                try:
                    await asyncio.wait_for(asyncio.shield(listen), 5)
                except (TimeoutError, asyncio.CancelledError, OSError, RuntimeError):
                    listen.cancel()
                self._listen = None
            if sound is None and not test and self.state != "off":
                self._set_state("idle" if self.on else "off")
            # what may still play: nothing while in_call(); a sound with both switches off; a line with one on
            self._pending = [p for p in self._pending if not self.in_call()
                             and (p[3] in self._sounds or p[3].startswith(TEST) or self.on or self.announce)]
            self._prune()
            if self._pending:
                self._task = asyncio.ensure_future(self._turn(*self._pending.pop(0)))

    async def close(self) -> None:
        self.stop("off")
        if self._task is not None:
            self._task.cancel()
