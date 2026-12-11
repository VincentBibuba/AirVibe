"""Which speech model fits this machine, and fetching it once with a progress bar.

``recommend`` picks from the computer's RAM, its NVIDIA GPU and that GPU's memory, the CPU, the system and the
languages the user speaks (the language list: one language gets that language's best engine, two or more are
treated as speech that switches language). It is the one decision for the installers, ``airvibe setup``,
``airvibe doctor``, the settings window (:func:`advise`) and the engine's start (``kanpe.memguard``). Tiers
(the measured needs are ``kanpe.memguard.NEEDS``):

==============  ===================================  =====================================================
Tier            Machine                              Engine
==============  ===================================  =====================================================
gpu             NVIDIA GPU with 8 GB or more         mixed / zh / others: Qwen3-ASR-1.7B; ja: Fun-ASR-Nano;
                                                     en: Whisper large-v3-turbo
gpu-small       NVIDIA GPU with 4 to 7 GB            a model that fits with room to spare: Qwen3-ASR-0.6B
                                                     (en: Whisper large-v3-turbo), else a CPU model
cpu             no usable GPU, more than 8 GB RAM    Fun-ASR-Nano ONNX with 8 CPU threads or more (zh / ja /
                                                     en), else SenseVoice-Small (zh / ja / en / ko), else
                                                     Whisper small (any other language)
cpu-8gb         8 GB of RAM or less                  the same, one small CPU model, nothing else preloaded;
                                                     from TIGHT_RAM_GB up to min_ram_gb() the smallest one,
                                                     with a warning that RAM is tight
unsupported     less than TIGHT_RAM_GB               said so, with the reason
==============  ===================================  =====================================================

A GPU model is only picked when it fits with ``kanpe.memguard.GPU_MARGIN_GB`` to spare and the computer's RAM
holds PyTorch besides Windows, a chat app and a browser (``OS_AND_APPS_GB``); macOS has no CUDA.

Why these engines, measured on the maintainer's PC (bench/engine_tiers.py; the table is in the README):
Qwen3-ASR-1.7B is the most accurate on speech that mixes languages (how developers talk); its 0.6B model keeps
most of that in less than half the GPU memory. Fun-ASR-Nano is the best on Japanese and twice as fast, but
loses a sentence that switches language more often. Whisper large-v3-turbo is the fastest and makes no mistake
on the English clips, and is clearly worse on Chinese. Without a GPU, Fun-ASR-Nano's int8 ONNX export
(sherpa-onnx, no PyTorch) is as accurate on one language as the GPU models and takes about 0.8 s per command
on 4 threads; SenseVoice-Small answers in 0.1 s and is a little less accurate, clearly so on mixed sentences.
Whisper on a CPU needs 3 s (small) to 12 s (large-v3-turbo) per command, so it is the CPU pick only for the
languages the other two do not know.

Downloads go through Hugging Face (``HF_ENDPOINT=https://hf-mirror.com`` works from mainland China) into the
usual Hugging Face cache (``HF_HOME``), except the sherpa-onnx models (``LOCAL``), which are loaded from a folder
under the data directory.
"""

from __future__ import annotations

import logging
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

from . import memguard

SENSE_VOICE_REPO = "csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
SENSE_VOICE_FILES = ["model.int8.onnx", "tokens.txt"]
# what each choice downloads, roughly (shown before the download starts)
FUNASR_NANO = "FunAudioLLM/Fun-ASR-Nano-2512"
FUNASR_NANO_ONNX_REPO = "csukuangfj/sherpa-onnx-funasr-nano-int8-2025-12-30"
# sherpa-onnx models (CPU): [stt] engine -> (Hugging Face repository, its files, the folder under <data>/models)
LOCAL = {
    "sense_voice": (SENSE_VOICE_REPO, SENSE_VOICE_FILES, "sense-voice-small"),
    "funasr_nano": (FUNASR_NANO_ONNX_REPO, ["embedding.int8.onnx", "encoder_adaptor.int8.onnx", "llm.int8.onnx",
                                            "Qwen3-0.6B/merges.txt", "Qwen3-0.6B/tokenizer.json",
                                            "Qwen3-0.6B/vocab.json"], "fun-asr-nano-onnx"),
}
SIZES_GB = {"Qwen/Qwen3-ASR-1.7B": 4.7, "Qwen/Qwen3-ASR-0.6B": 1.9, FUNASR_NANO: 2.0, "large-v3-turbo": 1.6,
            "small": 0.5, SENSE_VOICE_REPO: 0.24, FUNASR_NANO_ONNX_REPO: 1.0}
LANGUAGES = ("mixed", "zh", "ja", "en")  # the installers' old --languages values; language codes work too
CPU_THREADS_FOR_NANO = 8  # fewer: SenseVoice (Fun-ASR-Nano is an autoregressive model, about 8 times the work)
# the extra of the Python package each engine needs (engine/pyproject.toml), next to PyTorch for the first two
EXTRAS = {"qwen3_asr_gpu": "qwen", "funasr_nano_gpu": "funasr", "whisper": "gpu", "sense_voice": "cpu",
          "funasr_nano": "cpu"}


@dataclass
class Gpu:
    name: str
    vram_gb: float
    driver: str
    cuda: str  # the newest CUDA the driver supports ("12.8"), from nvidia-smi's header
    free_gb: float | None = None  # free now (None: not read)

    @property
    def torch_index(self) -> str:
        """The PyTorch wheel index for this driver: cu128 (needed by RTX 50xx), cu126, else cu118."""
        try:
            major, minor = (int(x) for x in self.cuda.split(".")[:2])
        except ValueError:
            return "cu126"
        if (major, minor) >= (12, 8):
            return "cu128"
        if (major, minor) >= (12, 6):
            return "cu126"
        return "cu118"


@dataclass
class Choice:
    engine: str  # [stt] engine
    model: str  # [stt] model: a Hugging Face id, a Whisper name, or a folder
    why: str
    gpu: bool  # needs PyTorch with CUDA (the "qwen" extra and a CUDA wheel)
    tier: str = ""  # TIERS
    reason: dict = field(default_factory=dict)  # codes and values behind ``why``, for the UI's words (reason_text)

    @property
    def supported(self) -> bool:
        return self.tier != "unsupported"

    @property
    def size_gb(self) -> float:
        return SIZES_GB.get(self.model, SIZES_GB.get(LOCAL[self.engine][0] if self.engine in LOCAL else "", 1.0))

    @property
    def extra(self) -> str:
        """The package extra to install for this engine ("whisper": faster-whisper alone, for Whisper on the CPU)."""
        return "whisper" if self.engine == "whisper" and self.model == "small" else EXTRAS.get(self.engine, "")


def detect_gpu(run=subprocess.run) -> Gpu | None:
    """The first NVIDIA GPU, or None (no nvidia-smi, no driver, or it fails)."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return None
    try:
        q = run([exe, "--query-gpu=name,memory.total,driver_version,memory.used", "--format=csv,noheader,nounits"],
                capture_output=True, text=True, timeout=15, check=False)
        head = run([exe], capture_output=True, text=True, timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if q.returncode != 0 or not q.stdout.strip():
        return None
    cols = [x.strip() for x in q.stdout.strip().splitlines()[0].split(",")]
    name, mem, driver = cols[:3]
    m = re.search(r"CUDA (?:UMD |Driver )?Version:\s*([\d.]+)", head.stdout or "")  # newer drivers say "UMD"
    try:
        vram = round(float(mem) / 1024, 1)
    except ValueError:
        vram = 0.0
    try:
        free = round(max(0.0, float(mem) - float(cols[3])) / 1024, 1) if len(cols) > 3 else None
    except ValueError:
        free = None
    return Gpu(name, vram, driver, m.group(1) if m else "", free)


TIERS = ("gpu", "gpu-small", "cpu", "cpu-8gb", "unsupported")
EIGHT_GB = 8.5  # an "8 GB" laptop reports 7.4 to 7.9 GB (the integrated GPU takes some)
# the least RAM AirVibe runs with at all: Windows (about 3 GB), AirVibe with SenseVoice (1.2 GB) and a browser, but
# no room for a video chat app too. An "8 GB" laptop whose integrated GPU takes 2 GB reads 5.9 GB: it gets the
# smallest engine and a warning instead of a refusal
TIGHT_RAM_GB = 5.5
BIG_GPU_GB = 7.5  # an "8 GB" GPU reports 8.0; "6 GB" ones 6.0
QWEN_BIG, QWEN_SMALL = "Qwen/Qwen3-ASR-1.7B", "Qwen/Qwen3-ASR-0.6B"
NAMES = {"qwen3_asr_gpu:" + QWEN_BIG: "Qwen3-ASR-1.7B (GPU)", "qwen3_asr_gpu:" + QWEN_SMALL: "Qwen3-ASR-0.6B (GPU)",
         "funasr_nano_gpu": "Fun-ASR-Nano (GPU)", "whisper:large-v3-turbo": "Whisper large-v3-turbo (GPU)",
         "whisper:small": "Whisper small (CPU)", "funasr_nano": "Fun-ASR-Nano (CPU)",
         "sense_voice": "SenseVoice-Small (CPU)"}
NANO_LANGS = frozenset({"zh", "en", "ja"})
SENSE_LANGS = frozenset({"zh", "en", "ja", "ko"})
# The public build (AirVibe) recommends one small CPU engine on every PC, SenseVoice-Small when it knows the
# languages: no PyTorch or CUDA download (4.5 GB) unless the user picks a GPU engine, which stays offered with its
# size. The private build recommends by the GPU.
SMALL_DEFAULT = True
# the settings window's speech engines, in its order
ENGINES = ("qwen3_asr_gpu", "funasr_nano_gpu", "whisper", "funasr_nano", "sense_voice")


def ui_lang(lang: str = "") -> str:
    """The language of the engine's own words: ``lang`` (the ui_lang setting) when it is a UI language (zh, zh-Hant, ja, en),
    else the system's, else English (the app's rule)."""
    from . import languages as langmod

    return lang if lang in langmod.UI_LANGS else langmod.system_ui_lang()


def display_name(engine: str, model: str = "") -> str:
    if engine == "qwen3_asr_gpu":
        return NAMES["qwen3_asr_gpu:" + (QWEN_SMALL if "0.6b" in (model or "").lower() else QWEN_BIG)]
    if engine == "whisper":
        return NAMES["whisper:small" if model == "small" else "whisper:large-v3-turbo"]
    return NAMES.get(engine, engine)


def language_list(languages=None) -> list[str]:
    """The user's languages as language codes: a list, a comma-separated string, or an old installer value ("mixed" =
    Chinese, Japanese and English); none given: the system's language and English."""
    from . import languages as langmod

    if languages in (None, "", [], ()):
        return langmod.default()
    if isinstance(languages, str):
        languages = ["zh", "ja", "en"] if languages == "mixed" else [x.strip() for x in languages.split(",")]
    return langmod.clean(languages) or langmod.default()


def _speech_langs(codes: list[str]) -> tuple[str, ...]:
    from . import languages as langmod

    return tuple(dict.fromkeys(langmod.ISO.get(c, c) for c in codes))


def _budget(ram_gb: float) -> float:
    """RAM left for AirVibe's engine after Windows, a chat app, a browser and the overlay app."""
    return ram_gb - memguard.OS_AND_APPS_GB - memguard.APP_GB


def _gpu_order(speech: tuple[str, ...]) -> list[tuple[str, str, str]]:
    """GPU engines for these languages, best first: (engine, model, why code)."""
    one = speech[0] if len(speech) == 1 else ""
    if one == "en":
        return [("whisper", "large-v3-turbo", "gpu_en")]
    if one == "ja":
        return [("funasr_nano_gpu", FUNASR_NANO, "gpu_ja"), ("qwen3_asr_gpu", QWEN_SMALL, "gpu_small")]
    why = "gpu_mixed" if not one else "gpu_zh" if one == "zh" else "gpu_other"
    return [("qwen3_asr_gpu", QWEN_BIG, why), ("qwen3_asr_gpu", QWEN_SMALL, "gpu_small")]


def _cpu_order(speech: tuple[str, ...], cpus: int, ram_gb: float) -> list[tuple[str, str, str]]:
    """CPU engines for these languages, best first. Fun-ASR-Nano only with 8 threads and more than 8 GB: during a
    call it took 30 % of 4 cores and 1.7 GB, SenseVoice 9 % and 0.5 GB (bench/footprint.py)."""
    out = []
    if SMALL_DEFAULT and set(speech) <= SENSE_LANGS:  # the one small model first
        out.append(("sense_voice", "", "cpu_sense"))
    if set(speech) <= NANO_LANGS and cpus >= CPU_THREADS_FOR_NANO and ram_gb > EIGHT_GB:
        out.append(("funasr_nano", "", "cpu_nano"))
    if set(speech) <= SENSE_LANGS and not SMALL_DEFAULT:
        out.append(("sense_voice", "", "cpu_sense"))
    out.append(("whisper", "small", "cpu_whisper"))
    return out


def _gpu_fits(engine: str, model: str, gpu: Gpu | None) -> bool:
    n = memguard.need(engine, model)
    return bool(gpu) and n.vram_gb + memguard.GPU_MARGIN_GB <= gpu.vram_gb


def recommend(gpu: Gpu | None, languages=None, platform: str | None = None, cpus: int | None = None,
              ram_gb: float | None = None, ram_free_gb: float | None = None) -> Choice:
    """The engine for this computer. ``gpu``: :func:`detect_gpu` (its total and free memory); ``languages``: the
    language codes (or "mixed" / "zh" / "ja" / "en"); ``cpus``: CPU threads; ``ram_gb`` / ``ram_free_gb``: total and
    free RAM (this computer's when None). The totals decide, so a heavy program open during the install does not pick a
    smaller engine for good; what is free decides at each engine start (``kanpe.memguard.plan_start``)."""
    platform = platform or sys.platform
    cpus = cpus or os.cpu_count() or 4
    if ram_gb is None:
        ram_gb, free = memguard.ram()
        ram_free_gb = free if ram_free_gb is None else ram_free_gb
        ram_gb = round(ram_gb, 1) or 16.0  # unreadable: do not refuse the machine for it
    codes = language_list(languages)
    speech = _speech_langs(codes)
    mac = platform == "darwin"
    usable = None if mac else gpu
    budget = _budget(ram_gb)
    params = {"ram": ram_gb, "cpus": cpus, "langs": codes, "machine": "mac" if mac else "gpu" if gpu else "nogpu",
              "gpu": gpu.name if gpu else "", "vram": gpu.vram_gb if gpu else 0}
    if ram_free_gb is not None:
        params["ram_free"] = round(ram_free_gb, 1)
    extra = ""
    if usable and SMALL_DEFAULT:  # the public build: the small CPU engine, and a word that a GPU engine would fit
        if any(_gpu_fits(e, m, usable) for e, m, _ in _gpu_order(speech)):
            extra = "x_small_default"
        usable = None
    if usable:
        order = _gpu_order(speech)
        for engine, model, why in order:
            n = memguard.need(engine, model)
            if not _gpu_fits(engine, model, usable):
                continue
            if n.ram_gb > budget:
                extra, params["need_ram"] = "x_gpu_ram", round(n.ram_gb + memguard.OS_AND_APPS_GB + memguard.APP_GB)
                break
            tier = "gpu" if usable.vram_gb >= BIG_GPU_GB else "gpu-small"
            if why == "gpu_small":
                params["need_vram"] = memguard.need(engine, model).vram_gb
                params["big_vram"] = memguard.need(*order[0][:2]).vram_gb
            params["engine_name"] = display_name(engine, model)
            c = Choice(engine, model, "", engine != "whisper", tier, {"code": why, "params": params})
            c.why = reason_text(c.reason, "en")
            return c
        if not extra:
            smallest = min(memguard.need(e, m).vram_gb for e, m, _ in order)
            extra, params["need_vram"] = "x_gpu_small", round(smallest + memguard.GPU_MARGIN_GB, 1)
    order = _cpu_order(speech, cpus, ram_gb)
    for engine, model, why in order:
        if memguard.need(engine, model).ram_gb <= budget:
            tier = "cpu-8gb" if ram_gb <= EIGHT_GB else "cpu"
            params["engine_name"] = display_name(engine, model)
            c = Choice(engine, model, "", False, tier, {"code": why, "params": params, "extra": extra})
            c.why = reason_text(c.reason, "en")
            return c
    engine, model, why = min(order, key=lambda o: memguard.need(o[0], o[1]).ram_gb)
    params["comfort"] = min_ram_gb(engine, model)
    if ram_gb >= TIGHT_RAM_GB:  # less than is comfortable: the smallest engine, and the user is told
        params["engine_name"] = display_name(engine, model)
        c = Choice(engine, model, "", False, "cpu-8gb", {"code": why, "params": params, "extra": "x_tight_ram"})
        c.why = reason_text(c.reason, "en")
        return c
    params["min_ram"] = TIGHT_RAM_GB
    c = Choice(engine, model, "", False, "unsupported", {"code": "unsupported", "params": params})
    c.why = reason_text(c.reason, "en")
    return c


def fallback_for(choice: Choice, languages=None) -> Choice | None:
    """The small CPU engine fetched next to a GPU model, for the memory guard to drop to (SenseVoice, 0.24 GB,
    when it knows the languages); None for a CPU engine (it is small already)."""
    if not (choice.gpu or (choice.engine == "whisper" and choice.model != "small")):
        return None
    if languages is None:
        languages = (choice.reason.get("params") or {}).get("langs")
    if not set(_speech_langs(language_list(languages))) <= SENSE_LANGS:
        return None
    return Choice("sense_voice", "", "the spare for low memory", False)


def min_ram_gb(engine: str = "sense_voice", model: str = "") -> float:
    """The least total RAM AirVibe runs with: the engine and the app next to Windows, a chat app and a browser."""
    import math

    return math.ceil((memguard.need(engine, model).ram_gb + memguard.OS_AND_APPS_GB + memguard.APP_GB) * 10 - 1e-9) / 10


def choose(engine: str, gpu: Gpu | None, languages=None, platform: str | None = None,
           cpus: int | None = None, ram_gb: float | None = None, ram_free_gb: float | None = None) -> Choice:
    """The engine the user asked for ("auto" = :func:`recommend`), with the model that fits this machine."""
    best = recommend(gpu, languages, platform, cpus, ram_gb, ram_free_gb)
    if engine in ("", "auto") or engine == best.engine:
        return best
    if engine == "whisper":
        model = "large-v3-turbo" if gpu and _gpu_fits("whisper", "large-v3-turbo", gpu) and platform != "darwin" \
            else "small"
    elif engine == "qwen3_asr_gpu":
        model = QWEN_BIG if not gpu or _gpu_fits("qwen3_asr_gpu", QWEN_BIG, gpu) else QWEN_SMALL
    elif engine == "funasr_nano_gpu":
        model = FUNASR_NANO
    else:
        model = ""
    params = {**best.reason.get("params", {}), "engine_name": display_name(engine, model)}
    return Choice(engine, model, "chosen with --stt", engine.endswith("_gpu"), best.tier,
                  {"code": "chosen", "params": params})


# ---- the reason, in the UI's languages (zh, zh-Hant, ja, en: the app's) ---------------------------
REASONS = {
    "en": {
        "sentence": "This computer has {machine}, and you speak {langs}: {engine}, {why}.{extra}",
        "unsupported": "This computer has {machine}: AirVibe needs at least {min_ram} GB of RAM ({comfort} GB to run "
                       "next to a video chat app and a browser), so it is not supported here.",
        "m_gpu": "{ram} GB of RAM and {gpu} with {vram} GB", "m_nogpu": "{ram} GB of RAM and no NVIDIA GPU",
        "m_mac": "{ram} GB of RAM (a Mac: no CUDA)", "and": " + ",
        "gpu_mixed": "the most accurate when you switch language, even within a sentence",
        "gpu_zh": "the most accurate on Chinese", "gpu_ja": "the best on Japanese and twice as fast",
        "gpu_en": "the fastest and the most accurate on English",
        "gpu_other": "accurate on all of these languages",
        "gpu_small": "it fits the GPU with room to spare ({need_vram} GB; the larger model needs {big_vram} GB)",
        "cpu_nano": "on the CPU about 1 s per phrase, as accurate as the GPU models on one language",
        "cpu_sense": "on the CPU an answer in about 0.1 s and light on memory (weaker when a sentence switches "
                     "language)",
        "cpu_whisper": "on the CPU, the one light model that knows all of these languages",
        "chosen": "chosen by you",
        "x_gpu_ram": " A GPU model would need about {need_ram} GB of RAM with your other programs open.",
        "x_gpu_small": " The GPU is too small for a GPU speech model ({need_vram} GB with room to spare).",
        "x_small_default": " A GPU engine would be more accurate on this PC; it downloads PyTorch (about 4.5 GB), so "
                           "pick it below if you want it.",
        "x_tight_ram": " RAM is tight (AirVibe is comfortable from {comfort} GB): while you use it, close a video chat "
                       "app or browser tabs you do not need.",
    },
    "zh": {
        "sentence": "这台电脑有 {machine}，你说 {langs}：所以用 {engine}，{why}。{extra}",
        "unsupported": "这台电脑有 {machine}：AirVibe 至少需要 {min_ram} GB 内存（要和视频聊天软件、浏览器一起用需要 "
                       "{comfort} GB），所以这台电脑不支持。",
        "m_gpu": "{ram} GB 内存和 {gpu}（{vram} GB 显存）", "m_nogpu": "{ram} GB 内存，没有 NVIDIA 显卡",
        "m_mac": "{ram} GB 内存（Mac，没有 CUDA）", "and": " + ",
        "gpu_mixed": "中途换语言（甚至一句话里混着说）时最准", "gpu_zh": "中文最准", "gpu_ja": "日语最准，速度快一倍",
        "gpu_en": "英语最快也最准", "gpu_other": "这些语言都认得准",
        "gpu_small": "放得进显卡还有余量（{need_vram} GB；大模型要 {big_vram} GB）",
        "cpu_nano": "在 CPU 上每句约 1 秒，单一语言时和显卡模型一样准",
        "cpu_sense": "在 CPU 上约 0.1 秒出字、占内存少（一句话里换语言时弱一些）",
        "cpu_whisper": "在 CPU 上，轻量模型里唯一认得这些语言的", "chosen": "你自己选的",
        "x_gpu_ram": "用显卡模型的话，连同你开着的其他程序需要约 {need_ram} GB 内存。",
        "x_gpu_small": "显卡太小，放不下显卡语音模型（需要 {need_vram} GB 含余量）。",
        "x_small_default": "这台电脑的显卡能跑更准的显卡引擎，但要下载 PyTorch（约 4.5 GB），需要的话在下面选。",
        "x_tight_ram": "内存比较紧（{comfort} GB 以上才宽裕）：用的时候请关掉用不到的视频聊天软件和浏览器标签页。",
    },
    "zh-Hant": {
        "sentence": "這台電腦有 {machine}，你說 {langs}：所以用 {engine}，{why}。{extra}",
        "unsupported": "這台電腦有 {machine}：AirVibe 至少需要 {min_ram} GB 記憶體（要和視訊聊天軟體、瀏覽器一起用需要 "
                       "{comfort} GB），所以這台電腦不支援。",
        "m_gpu": "{ram} GB 記憶體和 {gpu}（{vram} GB 顯示記憶體）", "m_nogpu": "{ram} GB 記憶體，沒有 NVIDIA 顯示卡",
        "m_mac": "{ram} GB 記憶體（Mac，沒有 CUDA）", "and": " + ",
        "gpu_mixed": "中途換語言（甚至一句話裡混著說）時最準", "gpu_zh": "中文最準", "gpu_ja": "日語最準，速度快一倍",
        "gpu_en": "英語最快也最準", "gpu_other": "這些語言都認得準",
        "gpu_small": "放得進顯示卡還有餘裕（{need_vram} GB；大模型要 {big_vram} GB）",
        "cpu_nano": "在 CPU 上每句約 1 秒，單一語言時和顯示卡模型一樣準",
        "cpu_sense": "在 CPU 上約 0.1 秒出字、佔記憶體少（一句話裡換語言時弱一些）",
        "cpu_whisper": "在 CPU 上，輕量模型裡唯一認得這些語言的", "chosen": "你自己選的",
        "x_gpu_ram": "用顯示卡模型的話，連同你開著的其他程式需要約 {need_ram} GB 記憶體。",
        "x_gpu_small": "顯示卡太小，放不下顯示卡語音模型（需要 {need_vram} GB 含餘裕）。",
        "x_small_default": "這台電腦的顯示卡能跑更準的顯示卡引擎，但要下載 PyTorch（約 4.5 GB），需要的話在下面選。",
        "x_tight_ram": "記憶體比較緊（{comfort} GB 以上才寬裕）：用的時候請關掉用不到的視訊聊天軟體和瀏覽器分頁。",
    },
    "ja": {
        "sentence": "このパソコンは {machine}、話す言語は {langs}。そこで {engine}：{why}。{extra}",
        "unsupported": "このパソコンは {machine}。AirVibe には最低 {min_ram} GB のメモリが必要です（ビデオチャットアプリや"
                       "ブラウザと一緒に使うなら {comfort} GB）。このパソコンには対応していません。",
        "m_gpu": "メモリ {ram} GB、{gpu}（{vram} GB）", "m_nogpu": "メモリ {ram} GB、NVIDIA GPU なし",
        "m_mac": "メモリ {ram} GB（Mac：CUDA なし）", "and": " + ",
        "gpu_mixed": "途中で言語が切り替わっても（一文の中でも）いちばん正確", "gpu_zh": "中国語でいちばん正確",
        "gpu_ja": "日本語でいちばん正確で 2 倍速い", "gpu_en": "英語でいちばん速く正確", "gpu_other": "これらの言語をどれも正確に認識",
        "gpu_small": "GPU に余裕をもって収まる（{need_vram} GB、大きいモデルは {big_vram} GB）",
        "cpu_nano": "CPU で 1 文約 1 秒、1 言語なら GPU モデル並みに正確",
        "cpu_sense": "CPU で約 0.1 秒で文字になり、メモリも少ない（一文の中で言語が変わると弱め）",
        "cpu_whisper": "CPU で、これらの言語をすべて認識できる唯一の軽いモデル", "chosen": "あなたが選んだもの",
        "x_gpu_ram": " GPU モデルだと、ほかのアプリと合わせて約 {need_ram} GB のメモリが要ります。",
        "x_gpu_small": " GPU が小さく GPU 用の音声モデルが収まりません（余裕込みで {need_vram} GB）。",
        "x_small_default": " この PC の GPU ならより正確な GPU エンジンも使えますが、PyTorch（約 4.5 GB）をダウンロードします。"
                           "必要なら下で選んでください。",
        "x_tight_ram": " メモリに余裕がありません（{comfort} GB 以上なら余裕あり）。使うときは不要なビデオチャットアプリや"
                       "ブラウザのタブを閉じてください。",
    },
}


def reason_text(reason: dict, lang: str = "en", engine: str = "") -> str:
    """The one sentence that says why (``Choice.reason``) in a UI language (zh, zh-Hant, ja, en)."""
    from . import languages as langmod

    t = REASONS.get(lang, REASONS["en"])
    p = dict(reason.get("params") or {})
    p["machine"] = t["m_" + p.get("machine", "nogpu")].format(**{**p, "ram": f"{p.get('ram', 0):g}",
                                                                  "vram": f"{p.get('vram', 0):g}"})
    names = langmod.ENGLISH if lang == "en" else langmod.NATIVE
    p["langs"] = t["and"].join(names.get(c, c) for c in p.get("langs") or [])
    code = reason.get("code", "")
    if code == "unsupported":
        return t["unsupported"].format(**p)
    p["engine"] = engine or p.get("engine_name", "")
    p["why"] = t.get(code, code).format(**p)
    p["extra"] = t[reason["extra"]].format(**p) if reason.get("extra") else ""
    return t["sentence"].format(**p).strip()



# ---- every engine for this computer: the settings window's marks (GET /settings/engine-advice) ----------
WARNS = {
    "en": {"needs_gpu": "Needs an NVIDIA GPU with room for it; this computer has none.",
           "too_heavy_gpu": "Too heavy for this computer: needs {need} GB of GPU memory with room to spare; the GPU "
                            "has {have} GB.",
           "too_heavy_ram": "Too heavy for this computer: needs about {need} GB of RAM with your other programs "
                            "open; it has {have} GB.",
           "not_installed": "Not installed: run the installer again with --engine {engine}.",
           "other": "Works here; {name} fits this computer better.",
           "langs": "Works here, but does not recognise {langs}."},
    "zh": {"needs_gpu": "需要放得下它的 NVIDIA 显卡，这台电脑没有。",
           "too_heavy_gpu": "这台电脑跑不动：需要 {need} GB 显存（含余量），显卡只有 {have} GB。",
           "too_heavy_ram": "这台电脑跑不动：连同其他程序需要约 {need} GB 内存，电脑只有 {have} GB。",
           "not_installed": "没有安装：用 --engine {engine} 再运行一次安装程序。",
           "other": "能用；{name} 更适合这台电脑。", "langs": "能用，但认不出 {langs}。"},
    "zh-Hant": {"needs_gpu": "需要放得下它的 NVIDIA 顯示卡，這台電腦沒有。",
                "too_heavy_gpu": "這台電腦跑不動：需要 {need} GB 顯示記憶體（含餘裕），顯示卡只有 {have} GB。",
                "too_heavy_ram": "這台電腦跑不動：連同其他程式需要約 {need} GB 記憶體，電腦只有 {have} GB。",
                "not_installed": "沒有安裝：用 --engine {engine} 再執行一次安裝程式。",
                "other": "能用；{name} 更適合這台電腦。", "langs": "能用，但認不出 {langs}。"},
    "ja": {"needs_gpu": "余裕のある NVIDIA GPU が必要ですが、このパソコンにはありません。",
           "too_heavy_gpu": "このパソコンには重すぎます：余裕込みで GPU メモリ {need} GB が必要、GPU は {have} GB です。",
           "too_heavy_ram": "このパソコンには重すぎます：ほかのアプリと合わせて約 {need} GB のメモリが必要、搭載は {have} GB です。",
           "not_installed": "入っていません：--engine {engine} を付けてインストーラーをもう一度実行してください。",
           "other": "使えますが、このパソコンには {name} のほうが合っています。", "langs": "使えますが、{langs} は認識しません。"},
}
PACKAGES = {"qwen3_asr_gpu": ("torch", "qwen_asr"), "funasr_nano_gpu": ("torch", "funasr"),
            "whisper": ("faster_whisper",), "funasr_nano": ("sherpa_onnx",), "sense_voice": ("sherpa_onnx",)}


def installed(engine: str) -> bool:
    """The engine's packages are there (not imported: this is quick)."""
    import importlib.util

    try:
        return all(importlib.util.find_spec(p) is not None for p in PACKAGES.get(engine, ()))
    except (ImportError, ValueError):
        return False


def advise(languages=None, lang: str = "en", gpu: Gpu | None = None, platform: str | None = None,
           cpus: int | None = None, ram_gb: float | None = None, is_installed=installed) -> dict:
    """For the settings window: the engine :func:`recommend` picks, the sentence saying why (``lang``: zh,
    zh-Hant, ja, en), and every engine's status here: recommended, ok, too_heavy or not_installed, each with a
    one-line warning (codes and values too, so a UI may word them itself)."""
    from . import languages as langmod

    platform = platform or sys.platform
    best = recommend(gpu, languages, platform, cpus, ram_gb)
    p = best.reason.get("params", {})
    ram, usable = p.get("ram", 0), (None if platform == "darwin" else gpu)
    t = WARNS.get(lang, WARNS["en"])
    rows = []
    for engine in ENGINES:
        c = choose(engine, gpu, languages, platform, cpus, ram_gb)
        n = memguard.need(c.engine, c.model)
        name = display_name(c.engine, c.model)
        warn: dict | None = None
        if engine.endswith("_gpu") and not usable:
            status, warn = "too_heavy", {"code": "needs_gpu", "params": {}}
        elif n.vram_gb and not _gpu_fits(c.engine, c.model, usable):
            status, warn = "too_heavy", {"code": "too_heavy_gpu",
                                         "params": {"need": round(n.vram_gb + memguard.GPU_MARGIN_GB, 1),
                                                    "have": usable.vram_gb if usable else 0}}
        elif n.ram_gb > _budget(ram):
            status, warn = "too_heavy", {"code": "too_heavy_ram",
                                         "params": {"need": round(n.ram_gb + memguard.OS_AND_APPS_GB + memguard.APP_GB, 1),
                                                    "have": ram}}
        elif not is_installed(engine):
            status, warn = "not_installed", {"code": "not_installed", "params": {"engine": engine}}
        elif engine == best.engine and best.supported:
            status = "recommended"
        else:
            status = "ok"
            from .languages import ENGINE_LANGS

            missing = [c2 for c2 in p.get("langs") or [] if langmod.ISO.get(c2, c2) not in ENGINE_LANGS.get(engine, ())]
            warn = ({"code": "langs", "params": {"langs": " + ".join(langmod.NATIVE.get(x, x) for x in missing)}}
                    if missing else {"code": "other", "params": {"name": display_name(best.engine, best.model)}})
        if warn:
            warn["text"] = t[warn["code"]].format(**warn["params"])
        rows.append({"engine": engine, "model": c.model, "name": name, "status": status, "warn": warn})
    return {"recommended": best.engine, "model": best.model, "name": display_name(best.engine, best.model),
            "tier": best.tier, "supported": best.supported,
            "reason": {**best.reason, "text": reason_text(best.reason, lang)}, "engines": rows}

def local_dir(engine: str, data_dir: Path) -> Path:
    """Where a sherpa-onnx model (``LOCAL``) lives under the data directory."""
    return Path(data_dir) / "models" / LOCAL[engine][2]


def sense_voice_dir(data_dir: Path) -> Path:
    return local_dir("sense_voice", data_dir)


def is_downloaded(choice: Choice, data_dir: Path, legacy: bool = True) -> bool:
    """The model is on disk already (nothing is fetched to find out). A Hugging Face model counts only when
    :func:`download` finished it (every file of the repository's listing in the snapshot): a download that
    stopped half way leaves a snapshot that loads only while online. Models fetched before that record
    existed fall back to the old test (in the cache and over 10 MB) unless ``legacy`` is False (setup then
    fetches it again, which only checks the files that are there and adds the missing ones)."""
    if choice.engine in LOCAL:
        d = Path(choice.model) if choice.model else local_dir(choice.engine, data_dir)
        return all((d / f).exists() for f in LOCAL[choice.engine][1])
    if Path(choice.model).is_dir():
        return True
    repo = _repo_id(choice)
    snapshot = local_snapshot(repo)
    if snapshot is None:
        return False
    entry = _downloads(data_dir).get(repo)
    if entry is not None:
        return bool(entry.get("complete")) and all((snapshot / f).exists() for f in entry.get("files") or [])
    if not legacy:
        return False
    try:
        return sum(f.stat().st_size for f in snapshot.rglob("*") if f.is_file()) > 10_000_000
    except OSError:
        return False


def local_snapshot(repo: str) -> Path | None:
    """The cached snapshot folder of ``repo`` in the Hugging Face cache, without the network (None: none)."""
    try:
        from huggingface_hub import snapshot_download

        return Path(snapshot_download(repo, local_files_only=True))
    except Exception:  # noqa: BLE001 - not cached, or huggingface_hub missing
        return None


def _downloads_file(data_dir: Path) -> Path:
    return Path(data_dir) / "models" / "hub-downloads.json"


def _downloads(data_dir: Path) -> dict:
    import json

    try:
        return json.loads(_downloads_file(data_dir).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _record(data_dir: Path, repo: str, complete: bool, files: list[str] | None = None) -> None:
    import json

    f = _downloads_file(data_dir)
    data = _downloads(data_dir)
    data[repo] = {"complete": complete, "files": files or []}
    try:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _repo_id(choice: Choice) -> str:
    if choice.engine == "whisper" and "/" not in choice.model:
        try:
            from faster_whisper.utils import _MODELS
        except ImportError:
            return f"Systran/faster-whisper-{choice.model}"
        return _MODELS.get(choice.model, choice.model)
    return choice.model


def _no_symlink_privilege(e: BaseException) -> bool:
    return getattr(e, "winerror", None) == 1314


def quiet_symlink_warning() -> None:
    """Without the symlink privilege (Windows without developer mode) huggingface_hub prints a long warning that
    tells the user to turn developer mode on; AirVibe's downloads work without it (hub_download), so the warning
    only frightens. Read at import time by huggingface_hub, so the constant is set as well."""
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    try:
        from huggingface_hub import constants

        constants.HF_HUB_DISABLE_SYMLINKS_WARNING = True
    except ImportError:
        pass


def hub_download(repo: str, **kw) -> str:
    """``snapshot_download`` into the Hugging Face cache, safe on Windows without the symlink privilege.

    huggingface_hub decides once per folder whether symlinks work, but records "yes" before it tries, so a
    second download thread can create a symlink in that gap and fail with WinError 1314 (about 4 in 10 fresh
    downloads on Windows without developer mode). The check is made here first, on this thread, for the
    folder the threads ask about; a 1314 that still comes through is retried once (the download resumes).
    huggingface_hub 2.x records the answer only after trying, but transformers 4 keeps it below 1.0."""
    from huggingface_hub import constants, snapshot_download

    quiet_symlink_warning()
    try:
        from huggingface_hub.file_download import are_symlinks_supported, repo_folder_name

        cache = kw.get("cache_dir") or constants.HF_HUB_CACHE
        are_symlinks_supported(Path(cache) / repo_folder_name(repo_id=repo, repo_type="model"))
    except (ImportError, OSError):
        pass  # a cache folder that cannot be written fails in snapshot_download with its own message
    try:
        return snapshot_download(repo, **kw)
    except OSError as e:
        if not _no_symlink_privilege(e):
            raise
        return snapshot_download(repo, **kw)


class _QuotaNotice(logging.Filter):
    """hf-mirror.com passes on the notice Hugging Face sends its own account about the download quota ("You have used
    a large amount of egress over the last 30 days ... throttled or blocked", an X-HF-Warning header). Printed twice
    in full during the install it reads as if the user's downloads were about to be blocked (cn-laptop test). It is
    kept off the console; ``setup.log`` gets one short line."""

    def __init__(self, log: Path):
        super().__init__()
        self.log, self.noted = log, False

    def filter(self, record: logging.LogRecord) -> bool:
        message = record.getMessage()
        if "egress" not in message.lower():
            return True
        if not self.noted:
            self.noted = True
            from datetime import datetime

            try:
                self.log.parent.mkdir(parents=True, exist_ok=True)
                with self.log.open("a", encoding="utf-8") as f:
                    f.write(f"{datetime.now().isoformat(timespec='seconds')} the download server passed on a notice "
                            f"about its own download quota (not an error, the download goes on): {message[:60]}...\n")
            except OSError:
                pass
        return False


def quiet_quota_notice(data_dir: Path) -> None:
    """Keep the download server's quota notice off the console, one line in ``<data>/setup.log`` (:class:`_QuotaNotice`).
    The filter sits on the logger that emits it, so every handler (huggingface_hub's own, the root's) misses it."""
    hub_http = logging.getLogger("huggingface_hub.utils._http")
    log = Path(data_dir) / "setup.log"
    mine = next((f for f in hub_http.filters if isinstance(f, _QuotaNotice)), None)
    if mine is None:
        hub_http.addFilter(_QuotaNotice(log))
    elif mine.log != log:  # another data folder in the same process: its own line there
        mine.log, mine.noted = log, False


def download(choice: Choice, data_dir: Path) -> str:
    """Fetch the model (resumes a partial download; prints a progress bar). Returns the [stt] model value."""
    from huggingface_hub import snapshot_download

    quiet_symlink_warning()
    quiet_quota_notice(data_dir)

    if choice.engine in LOCAL:
        repo, files, _ = LOCAL[choice.engine]
        d = Path(choice.model) if choice.model else local_dir(choice.engine, data_dir)
        d.mkdir(parents=True, exist_ok=True)
        snapshot_download(repo, allow_patterns=files, local_dir=str(d))
        return str(d)
    if Path(choice.model).is_dir():
        return choice.model
    repo = _repo_id(choice)
    _record(data_dir, repo, False)  # until it finishes, a partial snapshot is not "downloaded"
    snapshot = Path(hub_download(repo))
    _record(data_dir, repo, True, sorted(p.relative_to(snapshot).as_posix() for p in snapshot.rglob("*")
                                         if not p.is_dir()))
    return choice.model


def _folder_bytes(d: Path) -> int:
    try:  # partial files too (huggingface_hub keeps them under <d>/.cache while downloading)
        return sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
    except OSError:
        return 0


def _download_plain(choice: Choice, data_dir: Path) -> str:
    """:func:`download` over plain HTTP, not Xet: the file then grows on disk as it comes (the progress is read from
    the folder) and a try after a broken one resumes from the bytes already there."""
    try:
        from huggingface_hub import constants
    except ImportError:
        return download(choice, data_dir)
    was = constants.HF_HUB_DISABLE_XET
    constants.HF_HUB_DISABLE_XET = True
    try:
        return download(choice, data_dir)
    finally:
        constants.HF_HUB_DISABLE_XET = was


def fetch_missing(choice: Choice, data_dir: Path, notify=None, attempts: int = 3, waits=(5.0, 20.0),
                  fetch=None, sleep=None, every_s: float = 3.0) -> bool:
    """A CPU (sherpa-onnx) speech model whose files are missing (its download failed or was skipped at setup) is
    downloaded when the engine starts, before it loads: tried ``attempts`` times (each resumes),
    with the progress in steps of 20 % as notices (``notify(code, params)``, kanpe.memguard). True when it
    downloaded; a RuntimeError in plain words when every try failed. Other engines download as they load."""
    import threading
    import time

    if choice.engine not in LOCAL or is_downloaded(choice, data_dir):
        return False
    fetch = fetch or _download_plain
    sleep = sleep or time.sleep
    say = notify or (lambda code, params: None)
    name = display_name(choice.engine, choice.model)
    total = SIZES_GB.get(LOCAL[choice.engine][0], 0) * 1e9
    d = Path(choice.model) if choice.model else local_dir(choice.engine, data_dir)
    stop = threading.Event()

    def watch() -> None:
        shown = 0
        while not stop.wait(every_s):
            step = min(80, int(_folder_bytes(d) * 100 / total) // 20 * 20) if total else 0
            if step > shown:
                shown = step
                say("model_progress", {"engine": name, "pct": step})

    say("model_download", {"engine": name, "size": f"{total / 1e9:.2g} GB"})
    watcher = threading.Thread(target=watch, name="model-progress", daemon=True)
    watcher.start()
    error: BaseException | None = None
    try:
        for i in range(attempts):
            try:
                fetch(choice, data_dir)
                error = None
                break
            except Exception as e:  # noqa: BLE001 - no network, a proxy, a mirror that is down: try again
                error = e
                print("\n".join(download_failed(e, data_dir, name)), flush=True)
                if i + 1 < attempts:
                    wait = waits[min(i, len(waits) - 1)]
                    say("model_retry", {"engine": name, "n": i + 2, "of": attempts, "s": round(wait)})
                    sleep(wait)
    finally:
        stop.set()
    if error is not None:
        first = (str(error).splitlines() or [""])[0][:120]
        raise RuntimeError(f"{name} could not be downloaded ({type(error).__name__}{': ' + first if first else ''})"
                           ) from error
    say("model_ready", {"engine": name})
    return True


def download_failed(e: BaseException, data_dir: Path, what: str) -> list[str]:
    """One or two plain lines for a download that failed, the traceback appended to ``<data>/setup.log``."""
    import traceback
    from datetime import datetime

    log = Path(data_dir) / "setup.log"
    try:
        log.parent.mkdir(parents=True, exist_ok=True)
        with log.open("a", encoding="utf-8") as f:
            f.write(f"\n{datetime.now().isoformat(timespec='seconds')} downloading {what} failed\n")
            f.write("".join(traceback.format_exception(e)))
    except OSError:
        log = None
    first = str(e).splitlines()[0] if str(e) else ""
    first = first if len(first) <= 120 else first[:120].rsplit(" ", 1)[0] + " …"
    return [f"The download of {what} stopped: {type(e).__name__}{': ' + first if first else ''}",
            "Fix: run setup again; it resumes where it stopped. From mainland China run the installer again with "
            "--china (/CHINA for the setup program), or set HF_ENDPOINT=https://hf-mirror.com first."
            + (f" Details: {log}" if log else "")]
