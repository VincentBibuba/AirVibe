"""Configuration: ``<data_dir>/config.toml`` plus environment variables for secrets.

Example ``config.toml``::

    ui_lang = "zh"           # the language AirVibe speaks and writes notices in: zh | ja | en

    languages = ["zh", "ja", "en"]  # languages you speak and read: speech recognition picks among these
    preload_stt = true         # load the speech model when the engine starts (false: at the first word)
    stt_rest_after_min = 30    # nobody spoke for this many minutes: the model leaves memory until the next word (0 = never)

    [stt]
    engine = "qwen3_asr_gpu"   # qwen3_asr_gpu (default) | funasr_nano_gpu | whisper; CPU: sense_voice | qwen3_asr | funasr_nano
    model = "large-v3-turbo"   # Whisper model; for the others their default, or a Hugging Face id / folder / sherpa dir
    hotwords = ["Kubernetes", "Terraform"]

    [[roles.fast]]             # the fast model that cleans up dictation and rewrites a selection
    provider = "anthropic"     # anthropic | openai | deepseek | gemini | openrouter | groq | ollama | claude_code
    model = "claude-haiku-5-5"


    [vibe]                     # vibe coding mode: voice commands to a coding agent
    workdir = "C:/code/my-project"   # where the agent works (default: Documents/<app name>, made on first use)
    permission_mode = "auto"         # auto | acceptEdits | manual | plan (Claude Code permission modes)
    hotwords = ["MyProject"]         # names to recognise in voice commands
    keep_audio = false               # keep each command's audio + text in vibe_audio/ (local)
    max_parallel = "auto"            # sessions that may work at the same time: 1-100, or "auto" = by free memory
    worktrees = true                 # in a git repo, parallel sessions (#2, #3...) each get a git worktree
    ptt_key = "shift_r"              # hold this key alone to talk in vibe mode ("" = off); `airvibe setup --keys list`
                                     # shows the recommended keys and what each clashes with (airvibe.keyadvice)
    shot_key = "pause"               # screenshot key ("" = off, the default; f12 clashes with Chrome DevTools)
    dictate_key = "ctrl_r"           # hold alone to dictate into the focused window ("" = off, the default)
    dictate_stream = true            # dictation: partial text on the overlay while you talk
    dictate_rewrite = true           # dictation with text selected: what you say rewrites the selection (Esc cancels)
    dictate_learn = true             # dictation: read the field again later and learn the words you corrected
    dictate_learn_after_s = 8        #   ... this long after typing; kept once corrected dictate_learn_repeat (2) times
    vocab_file = ""                  # learned words ("" = <data_dir>/vocabulary.json)
    overlay_done_max = 3             # the overlay's Vibe board lists this many finished chats/bots/sessions (0 = none)
    notify_cmd = ["ntfy", "publish", "my-topic", "{text}"]  # phone message when work ends while you are away
    notify_away_s = 300              # "away" = no keyboard or mouse input for this long (0 = always send)
    driver = "airvibe"                 # "orca": sessions are Orca chats and bots (AirVibe stays the voice layer)
    orca_cli = "C:/.../Orca/resources/bin/orca.exe"  # with driver = "orca"; empty = found on its own
    orca_hub = ""                    # with driver = "orca": the Orca bot that is session 0 and takes unaddressed commands
    orca_agent = "claude"            # with driver = "orca": a new chat opens on this agent (codex, antigravity, dsh, ...)
    orca_poll_s = 5                  # with driver = "orca": check for a chat waiting on you this often (0 = never)
    announce = false                 # "播报": read out digests and what chats wait on (overlay button, "播报开")
    ask_sound = ""                   # 播报 off: sound when a chat starts waiting (.wav/.mp3; "" = built-in)
    ask_volume = 0.6                 #   its volume, 0-1 (0 = no sound)
    master_volume = 1.0              # multiplies every volume (0-1): announce_volume, talk_volume, ask_volume
    mute_all = false                 #   no sound at all; the volumes keep their values
    announce_volume = 1.0            #   播报 and AirVibe's other own lines, 0-1
    talk_volume = 1.0                #   the replies read aloud in conversation mode, 0-1
    talk = false                     # conversation mode at start: replies read aloud, then AirVibe listens
    talk_tts = "edge"                #   voice: edge (neural, online; Windows offline) | auto (Windows first) | windows
    talk_rate = 1.5                  #   speed of every voice, conversation mode and 播报 (1 = normal)
    talk_max_chars = 300             #   read at most this much of a reply (the rest is on screen)
    talk_listen_s = 8                #   after reading, wait this long for you to speak (0 = do not listen)
    talk_barge_voice = false         #   speaking stops the voice (headset only: on speakers it hears itself)
    acp_fallback = "antigravity"     # without Orca: workers move to this ACP agent at budget_warn ("" = off)
    acp_permissions = "ask"          # an ACP agent's permission requests: ask (refuse, ask you) | allow (once)
    gemini_model = "gemini-3-flash-preview"  # Gemini CLI's model ("" = the CLI's own; GEMINI_MODEL set wins)
    [vibe.acp_agents]                # other coding agents through ACP: name -> command line (adds to the presets)
    gemini = "gemini --acp"
    [vibe.orca_aliases]              # with driver = "orca": spoken name -> bot name or part of a chat title
    "论文" = "paper review"
    [vibe.corrections]               # what the model keeps mishearing -> what you said
    "绘画" = "会话"

    [overlay]                  # the app's overlay
    click_through_apps = []          # programs that switch click-through on while in front, full screen or not
    click_through = false            # click-through switched on by hand; the app keeps it across restarts
    opacity = 88                     # its dark background, percent (30-100); text stays solid
    text_scale = 100                 # its text size, percent (85-130)
    fold_after_s = 60                # Vibe: folds into the small pill after this long without input (0 = never)
    mini_width = 480                 # Vibe: the folded pill's width, px (280-1600); drag its edges to change it
    mini_height = 360                # Vibe: the most height the folded pill takes, px (100-1200)

    [hotkeys]                  # the app's own global keys, as Electron accelerators ("" = none)
    shot = "Ctrl+F12"                # screenshot, same as the overlay's camera button


    [[roles.fast]]             # fallback
    provider = "deepseek"
    model = "deepseek-chat"

API keys come from the environment (ANTHROPIC_API_KEY, OPENAI_API_KEY, DEEPSEEK_API_KEY, ...), never
from this file. ``base_url`` and ``api_key_env`` may be set per target for custom endpoints.
"""

from __future__ import annotations

import math
import os
import sys
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

PRODUCT = "AirVibe"  # the name a user reads in the phone messages
APP_DIR = "AirVibe"  # the data folder's name under %LOCALAPPDATA% (macOS: Application Support)
DEFAULT_PORT = 8770  # the engine's local API (127.0.0.1 only); AIRVIBE_PORT or api_port changes it


def open_local(url, timeout: float):
    """``urlopen`` for the engine's own API on 127.0.0.1, past any HTTP(S)_PROXY: a proxy elsewhere (or one that
    does not send requests back to this PC) never sees them. ``url``: a URL or a ``urllib.request.Request``."""
    import urllib.request

    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(url, timeout=timeout)


def data_dir_pointer() -> Path | None:
    """The data folder the Windows installer was given when it is not the default: one line in
    ``%APPDATA%\\<APP_DIR>\\data-dir``, UTF-16 with a byte order mark (written by NSIS) or UTF-8."""
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    try:
        raw = (Path(appdata) / APP_DIR / "data-dir").read_bytes()
    except OSError:
        return None
    text = raw[2:].decode("utf-16-le", "replace") if raw[:2] == b"\xff\xfe" else raw.decode("utf-8-sig", "replace")
    text = text.strip()
    return Path(text) if text else None


def default_data_dir() -> Path:
    env = os.environ.get("AIRVIBE_DATA")
    if env:
        return Path(env)
    if sys.platform == "win32":
        chosen = data_dir_pointer()
        if chosen:
            return chosen
        return Path(os.environ.get("LOCALAPPDATA", Path.home())) / APP_DIR
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR
    return Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_DIR.lower()


@dataclass
class SttConfig:
    """Speech engines (bench/RESULTS.md): ``qwen3_asr_gpu`` (Qwen3-ASR-1.7B, best on mixed zh/ja/en),
    ``funasr_nano_gpu`` (Fun-ASR-Nano) and ``whisper`` (large-v3-turbo; fastest, kept for English
    only). The first two need PyTorch with CUDA and the ``qwen`` / ``funasr`` extra; without them AirVibe
    falls back to Whisper."""

    engine: str = "qwen3_asr_gpu"
    model: str = "large-v3-turbo"
    hotwords: list[str] = field(default_factory=list)


@dataclass
class TargetConfig:
    provider: str
    model: str
    base_url: str | None = None
    api_key_env: str | None = None


@dataclass
class Config:
    data_dir: Path = field(default_factory=default_data_dir)
    user_name: str = "the user"
    ui_lang: str = "zh"  # the language AirVibe speaks and writes notices in (zh, zh-Hant, ja, en or another of `languages`)
    languages: list = field(default_factory=list)  # the languages spoken and read (airvibe.languages); [] = the default
    stt: SttConfig = field(default_factory=SttConfig)
    roles: dict[str, list[TargetConfig]] = field(default_factory=dict)
    polish_cap_usd: float | None = 1.0  # with API billing: no more polish requests once this run spent this much
    preload_stt: bool = True  # load the speech model when the engine starts (off: at the first word)
    stt_rest_after_min: float = 30  # nobody spoke for this many minutes: the model is let go until the next word (0 = never)
    vibe: dict = field(default_factory=dict)  # [vibe] section: workdir, permission_mode, model (see airvibe.vibe)
    api_port: int = DEFAULT_PORT
    hotkeys: dict = field(default_factory=dict)  # [hotkeys]: the app's global keys (airvibe.settings.HOTKEYS)
    overlay: dict = field(default_factory=dict)  # [overlay]: the click-through keys (airvibe.foreground); its look (airvibe.overlay_look)



STT_REST_AFTER_MIN = (10, 30, 120, 0)  # the settings window's choices; 0 = never (D107)


def stt_rest_after_s(cfg: Config) -> float:
    """Seconds without speech before the speech model is let go; 0 = never. A value that is no number counts as the
    default (config.toml is written by hand; any number of minutes works there)."""
    n = cfg.stt_rest_after_min
    ok = isinstance(n, (int, float)) and not isinstance(n, bool) and math.isfinite(n) and n >= 0
    return 60.0 * (n if ok else Config.stt_rest_after_min)


# [vibe] driver: who runs the sessions; the first is the default. Any other value (a config written when the product, and
# so this value, had another name) counts as the default, here and in settings.json, vibe.json and `airvibe setup`.
DRIVERS = ("airvibe", "orca")
FIELDS = tuple(f for f in Config.__dataclass_fields__ if f not in ("data_dir", "stt", "roles"))  # plain values


class ConfigFileError(ValueError):
    """config.toml cannot be read; the message is one line for the user (the app shows the engine's last line)."""


# The usual mistake: a Windows path in double quotes, where a backslash starts an escape ("C:\Users" fails)
BAD_TOML = {
    "zh": "config.toml 第 {line} 行写错了（{why}）：Windows 路径请用 / 或单引号，例如 workdir = 'C:\\me\\proj'。文件：{path}",
    "zh-Hant": "config.toml 第 {line} 行寫錯了（{why}）：Windows 路徑請用 / 或單引號，例如 workdir = 'C:\\me\\proj'。檔案：{path}",
    "ja": "config.toml の {line} 行目が正しくありません（{why}）。Windows のパスは / か単一引用符で書いてください"
          "（例：workdir = 'C:\\me\\proj'）。ファイル：{path}",
    "en": "config.toml line {line} is wrong ({why}): write Windows paths with / or in single quotes, "
          "e.g. workdir = 'C:\\me\\proj'. File: {path}",
}


def bad_toml(path: Path, error: Exception) -> str:
    """One line in the system's language: which line of config.toml is wrong, and how to write a Windows path."""
    import re

    from .languages import system_ui_lang

    msg = str(error)
    m = re.search(r"\(at line (\d+), column \d+\)", msg)
    line = str(getattr(error, "lineno", None) or (m.group(1) if m else "?"))
    why = re.sub(r"\s*\((?:at line \d+, column \d+|at end of document)\)", "", msg).strip() or msg
    return BAD_TOML.get(system_ui_lang(), BAD_TOML["en"]).format(line=line, why=why, path=path)


def load_config(data_dir: Path | None = None) -> Config:
    cfg = Config(data_dir=data_dir or default_data_dir())
    from . import settings

    path = cfg.data_dir / "config.toml"
    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
    except tomllib.TOMLDecodeError as e:
        raise ConfigFileError(bad_toml(path, e)) from e
    raw = settings.apply(raw, settings.read(cfg.data_dir))  # what the settings window changed
    if not raw:
        return cfg
    for key in FIELDS:
        if key in raw:
            setattr(cfg, key, raw[key])
    if cfg.vibe.get("driver", DRIVERS[0]) not in DRIVERS:
        cfg.vibe["driver"] = DRIVERS[0]
    if "stt" in raw:
        cfg.stt = SttConfig(**{k: v for k, v in raw["stt"].items() if k in SttConfig.__dataclass_fields__})
    for role, targets in (raw.get("roles") or {}).items():
        cfg.roles[role] = [TargetConfig(**{k: v for k, v in t.items() if k in TargetConfig.__dataclass_fields__})
                           for t in targets]
    return cfg
