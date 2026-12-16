"""Building the configured speech engine and model router (shared by every part)."""

from __future__ import annotations

import contextlib
import logging
import os
import sys
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import TypeVar

from . import memguard
from .config import Config, SttConfig
from .llm.router import PRICES, CostMeter, Router, Target, make_provider
from .llm.types import Price

log = logging.getLogger(__name__)


# PyTorch engines and the package each needs; without it (or without a CUDA GPU) AirVibe uses Whisper
TORCH_ENGINES = {"qwen3_asr_gpu": "qwen_asr", "funasr_nano_gpu": "funasr"}


def torch_engine_missing(package: str) -> str:
    """Why a PyTorch speech engine cannot run here; "" when it can."""
    import importlib.util

    if importlib.util.find_spec(package) is None:
        return f"the {package} package is not installed"
    if importlib.util.find_spec("torch") is None:
        return "PyTorch is not installed"
    import torch

    return "" if torch.cuda.is_available() else "PyTorch sees no CUDA GPU"


def _own_model(model: str, default: str) -> str:
    """``[stt] model`` is shared by the engines: a Whisper model name means "this engine's default"."""
    m = model.lower()
    if model == SttConfig().model or "whisper" in m or ("/" not in model and not Path(model).exists()):
        return default
    return model


T = TypeVar("T")
HUB_WAIT_S = 10.0  # loading has waited this long on the Hugging Face Hub: tell the user when it is unreachable


@contextlib.contextmanager
def hub_offline():
    """No requests to the Hugging Face Hub inside: models come from the cache only (``HF_HUB_OFFLINE``).
    huggingface_hub and transformers read that variable once, at import, so their copies are set too, and
    huggingface_hub's HTTP sessions (made offline or online once per thread) are dropped on the way in and out."""
    saved_env = {k: os.environ.get(k) for k in ("HF_HUB_OFFLINE", "TRANSFORMERS_OFFLINE")}
    os.environ.update({"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"})
    try:
        from huggingface_hub import constants
    except ImportError:
        constants = None
    saved = constants.HF_HUB_OFFLINE if constants else False
    if constants:
        constants.HF_HUB_OFFLINE = True
    th = sys.modules.get("transformers.utils.hub")
    th_saved = getattr(th, "_is_offline_mode", None)
    if th is not None and th_saved is not None:
        th._is_offline_mode = True
    _reset_hub_sessions()
    try:
        yield
    finally:
        _reset_hub_sessions()
        for k, v in saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if constants:
            constants.HF_HUB_OFFLINE = saved
        th = sys.modules.get("transformers.utils.hub")  # also when transformers was first imported inside
        if th is not None and hasattr(th, "_is_offline_mode"):
            th._is_offline_mode = saved if th_saved is None else th_saved


def _reset_hub_sessions() -> None:
    try:
        from huggingface_hub.utils import reset_sessions
    except ImportError:  # huggingface_hub 1.x and later check the setting at each request
        return
    reset_sessions()


def hub_reachable(timeout: float = 5.0) -> bool:
    """The Hugging Face endpoint answers (any HTTP status counts), through the same proxy settings."""
    import urllib.error
    import urllib.request

    try:
        from huggingface_hub import constants

        url = constants.ENDPOINT
    except ImportError:
        url = os.environ.get("HF_ENDPOINT", "https://huggingface.co")
    try:
        urllib.request.urlopen(url, timeout=timeout).close()
    except urllib.error.HTTPError:
        return True
    except Exception:  # noqa: BLE001 - refused, timed out, a proxy that does not answer
        return False
    return True


def load_local_first(load: Callable[[], T], what: str = "", wait_s: float = HUB_WAIT_S,
                     reachable: Callable[[], bool] = hub_reachable) -> T:
    """``load()`` with the Hub off first, so a model in the cache loads without the network (online,
    transformers asked the Hub about every file, five tries each, 4 to 6 minutes when it was unreachable).
    Only when files are missing is it loaded again online; if that has waited ``wait_s`` and the Hub does not
    answer, one notice says so (``memguard.announce("hub_unreachable")``: the overlay and the CLI)."""
    if os.environ.get("HF_HUB_OFFLINE", "").strip().lower() in ("1", "true", "yes", "on"):
        return load()  # the user's own offline setting: no second, online try
    try:
        with hub_offline():
            return load()
    except (OSError, ValueError) as e:  # a file not in the cache (not CUDA out of memory: that is a RuntimeError)
        log.warning("%s: not complete in the cache (%s); loading it online", what or "speech model", str(e)[:200])

    def check() -> None:
        if not done.is_set() and not reachable():
            memguard.announce("hub_unreachable", {"engine": what})

    done = threading.Event()
    timer = threading.Timer(wait_s, check)
    timer.daemon = True
    timer.start()
    try:
        return load()
    finally:
        done.set()
        timer.cancel()


def build_engine(cfg: Config, engine: str = "", model: str | None = None):
    """Only the configured engine is loaded (the others take no GPU memory). ``engine`` / ``model``: another one
    for this run (the memory guard's smaller engine, airvibe.memguard)."""
    from .languages import ENGINE_LANGS, asr

    if engine:
        cfg = replace(cfg, stt=replace(cfg.stt, engine=engine, model=model if model is not None else cfg.stt.model))
    engine = cfg.stt.engine
    langs = asr(cfg)  # it picks among the chosen languages only
    if engine in TORCH_ENGINES:
        why = torch_engine_missing(TORCH_ENGINES[engine])
        if why:
            log.warning("speech engine %s is not available (%s); using Whisper %s", engine, why, SttConfig().model)
            engine = "whisper"
    instead = gpu_room(cfg)  # a GPU model without room: a CPU engine instead (None for a CPU engine)
    if instead:
        return build_engine(cfg, *instead)
    if engine == "qwen3_asr_gpu":
        from .stt.qwen3 import DEFAULT_MODEL, Qwen3AsrEngine

        m = _own_model(cfg.stt.model, DEFAULT_MODEL)
        return load_local_first(lambda: Qwen3AsrEngine(m, languages=langs), m)
    if engine == "funasr_nano_gpu":
        from .stt.funasr_nano import DEFAULT_MODEL, FunAsrNanoEngine

        m = _own_model(cfg.stt.model, DEFAULT_MODEL)
        return load_local_first(lambda: FunAsrNanoEngine(m), m)
    if engine == "whisper":
        from .stt.whisper import WhisperEngine

        m = cfg.stt.model  # a fallback keeps the Whisper default when the model named another engine's
        m = SttConfig().model if any(k in m.lower() for k in ("qwen", "fun-asr", "funasr")) else m
        return load_local_first(lambda: WhisperEngine(m, languages=langs), m)
    from . import models
    from .stt.sherpa import SherpaEngine

    model = cfg.stt.model
    if cfg.stt.engine in models.LOCAL and not (model and Path(model).is_dir()):  # "" would be the current folder
        # switched in the settings window: the folder `airvibe setup --stt <engine> --download` fills
        model = str(models.local_dir(cfg.stt.engine, cfg.data_dir))
    one = langs[0] if len(langs) == 1 and cfg.stt.engine == "sense_voice" and langs[0] in ENGINE_LANGS["sense_voice"] else ""
    return SherpaEngine(cfg.stt.engine, model, language=one)


def resolved(cfg: Config) -> tuple[str, str]:
    """The engine and model :func:`build_engine` loads for this config (a PyTorch engine that cannot run here
    becomes Whisper; each engine's own default model)."""
    from . import models

    engine, model = cfg.stt.engine, cfg.stt.model
    if engine in TORCH_ENGINES and not models.installed(engine):
        engine = "whisper"
    if engine == "qwen3_asr_gpu":
        from .stt.qwen3 import DEFAULT_MODEL

        return engine, _own_model(model, DEFAULT_MODEL)
    if engine == "funasr_nano_gpu":
        return engine, models.FUNASR_NANO
    if engine == "whisper":
        return engine, SttConfig().model if any(k in model.lower() for k in ("qwen", "fun-asr", "funasr")) else model
    return engine, model


def gpu_room(cfg: Config, gpu_memory=None, available=None) -> tuple[str, str] | None:
    """Before a GPU model loads: None when it fits the free GPU memory (``airvibe.memguard.NEEDS``), else the
    CPU engine on disk to load instead, with one notice. Without one, :class:`memguard.GpuMemoryShort`: loading
    PyTorch without room can end the process with a segmentation fault and no message. Checked here
    so every load is covered, the self-test's too, not only the engine's start (``build_guarded``)."""
    from . import models

    engine, model = resolved(cfg)
    n = memguard.need(engine, model)
    if not n.vram_gb:
        return None
    total, free = (gpu_memory or memguard.gpu_memory)()
    if not total or free >= n.vram_gb:  # no NVIDIA GPU to read (the engine finds out itself), or room enough
        return None
    params = {"engine": models.display_name(engine, model), "have": memguard.gb(free), "need": memguard.gb(n.vram_gb)}
    for e, m, name in smaller_engines(cfg, engine, model, available):
        if not memguard.need(e, m).vram_gb:
            memguard.announce("start_short", {**params, "fallback": name})
            return e, m
    memguard.announce("start_gpu_short", params)
    raise memguard.GpuMemoryShort(memguard.notice("start_gpu_short", "en", **params))


def smaller_engines(cfg: Config, engine: str, model: str, available=None) -> list[tuple[str, str, str]]:
    """The engines to drop to when memory runs short, smaller first after ``engine``: (engine, model, name). Only
    ones installed and already on disk (nothing is downloaded while transcribing) that know the user's
    languages. ``available(engine, model)`` tells (tests give their own)."""
    from . import models
    from .languages import ENGINE_LANGS, asr

    langs = set(asr(cfg))

    def on_disk(e: str, m: str) -> bool:
        if not models.installed(e):
            return False
        return models.is_downloaded(models.Choice(e, m, "", False), cfg.data_dir)

    available = available or on_disk
    order = [("qwen3_asr_gpu", models.QWEN_SMALL), ("funasr_nano", ""), ("sense_voice", ""), ("whisper", "small")]
    def weight(e: str, m: str) -> float:  # GPU memory first: a CPU engine never drops to a GPU one
        n = memguard.need(e, m)
        return n.vram_gb * 100 + n.ram_gb

    mine = weight(engine, model)
    out = []
    for e, m in order:
        if weight(e, m) >= mine or not langs <= set(ENGINE_LANGS.get(e, ())):
            continue
        if available(e, m):
            out.append((e, m, models.display_name(e, m)))
    return out


def build_guarded(cfg: Config, mem: memguard.Memory | None = None, available=None, build=None, download: bool = False):
    """The configured engine behind the memory guard (airvibe.memguard): at start, when the free RAM or GPU
    memory is short for it, the first smaller engine that fits is loaded for this run instead (one notice); during
    a call a CUDA out-of-memory error or too little free RAM drops to the next smaller one. ``download``: the
    engine's start (``airvibe serve``) fetches a missing CPU model first (:func:`airvibe.models.fetch_missing`)."""
    from . import models

    build = build or (lambda e, m: build_engine(cfg, e, m))
    engine, model = resolved(cfg)
    chain = smaller_engines(cfg, engine, model, available)
    plan = memguard.plan_start(engine, model, [(e, m) for e, m, _ in chain], mem)
    name = models.display_name(engine, model)
    if plan.notice_code:
        memguard.announce(plan.notice_code, {**(plan.params or {}), "engine": name,
                                             "fallback": models.display_name(plan.engine, plan.model)})
    if (plan.engine, plan.model) != (engine, model):
        chain = chain[[(e, m) for e, m, _ in chain].index((plan.engine, plan.model)) + 1:]
        name = models.display_name(plan.engine, plan.model)
    if download:  # a CPU model whose download failed or was skipped at setup: fetched now, not a dead overlay
        folder = plan.model if plan.model and Path(plan.model).is_dir() else ""  # as build_engine finds it
        models.fetch_missing(models.Choice(plan.engine, folder, "", False), cfg.data_dir, notify=memguard.announce)
    inner = build(plan.engine, plan.model)
    return memguard.GuardedEngine(inner, name, chain, build, notify=memguard.announce)


def build_router(cfg: Config) -> Router | None:
    roles: dict[str, list[Target]] = {}
    for role, targets in cfg.roles.items():
        built = []
        for t in targets:
            key = os.environ.get(t.api_key_env) if t.api_key_env else None
            built.append(Target(make_provider(t.provider, key, t.base_url), t.model, PRICES.get(t.model, Price())))
        roles[role] = built
    if not roles.get("fast"):
        return None
    return Router(roles, CostMeter(polish_cap_usd=cfg.polish_cap_usd))
