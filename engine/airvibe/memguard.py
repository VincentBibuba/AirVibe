"""Memory: what each speech engine needs, what this computer has free, and what to do when it runs short.

AirVibe has to run on ordinary laptops (8 GB of RAM, no GPU or a 4-6 GB one) next to a chat app and a browser.

- :data:`NEEDS` is what each engine took, measured with bench/footprint.py (a five-minute two-voice recording replayed
  in real time, the engine limited to 4 cores): the engine process's peak RAM with the model loaded, and its peak GPU
  memory. :func:`airvibe.models.recommend` picks the engine from these, from what the computer has in total,
  and from :data:`OS_AND_APPS_GB`, kept for Windows, a chat app and a browser.
- At engine start (:func:`plan_start`) the free RAM and GPU memory are read; when they are short for the
  configured engine, the next smaller one that is installed is used for this run, with one notice.
- While transcribing (:class:`GuardedEngine`): a CUDA out-of-memory error or free RAM below :data:`LOW_RAM_GB` never
  ends the transcription: the engine drops to the next smaller one (the big model is freed first), the phrase
  is done again, and one notice is shown. The live transcriber keeps queueing audio meanwhile and catches up.

Only the standard library at import (the installers' dry run uses :func:`read`).
"""

from __future__ import annotations

import contextlib
import functools
import gc
import logging
import os
import re
import shutil
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger(__name__)

GB = 2**30


@dataclass(frozen=True)
class Need:
    ram_gb: float  # the engine process at its peak while transcribing, model loaded (Python, packages, model, work)
    vram_gb: float = 0.0  # GPU memory at its peak (0: a CPU engine)


# What each engine took (README "Computer requirements"), rounded up for other
# allocators (Linux, macOS). Keys: "<engine>" or "<engine>:<model>".
# CPU engines: bench/footprint.py, 2026-12-08, a five-minute two-voice recording replayed in real time on 4 cores: SenseVoice's
# whole engine process peaked at 0.57 GB (the speech process alone 0.46), Fun-ASR-Nano ONNX's speech process at
# 1.65 GB, Whisper small (int8) at 1.03 GB.
# GPU engines: bench/footprint.py engines --only gpu, 2026-12-09, the same recording on an RTX 5070 Ti: the speech
# process's RAM peaked at 4.97 GB with Qwen3-ASR-1.7B, 2.78 GB with 0.6B and 4.86 GB with Fun-ASR-Nano (PyTorch's
# GPU memory 4.4, 1.8 and 3.2 GB); the GPU column keeps bench/engine_tiers.py's figures plus the CUDA context.
NEEDS: dict[str, Need] = {
    "qwen3_asr_gpu:Qwen/Qwen3-ASR-1.7B": Need(5.0, 5.0),
    "qwen3_asr_gpu:Qwen/Qwen3-ASR-0.6B": Need(3.0, 2.2),
    "funasr_nano_gpu": Need(5.0, 3.8),
    "whisper:large-v3-turbo": Need(1.8, 2.5),  # on the GPU (float16)
    "whisper:small": Need(1.2),  # on the CPU (int8)
    "funasr_nano": Need(1.9),  # ONNX int8 on the CPU
    "sense_voice": Need(0.7),  # ONNX int8 on the CPU
}
APP_GB = 0.5  # the overlay app (Electron: main, GPU, network and window processes), measured 0.47 GB while transcribing
# kept for Windows itself (about 3 GB in use on an 8 GB laptop), a video chat app (Teams or Zoom,
# 1 to 2 GB) and a browser with a few tabs (1 GB): public figures, README "Computer requirements"
OS_AND_APPS_GB = 5.5
GPU_MARGIN_GB = 1.5  # the desktop's own share of the GPU, and the model's room to work (a 6 GB GPU gets 0.6B)
LOW_RAM_GB = 0.5  # free RAM under this while transcribing: drop to a smaller engine
CHECK_EVERY_S = 2.0  # how often the free RAM is read while transcribing


def need(engine: str, model: str = "") -> Need:
    """What ``engine`` with ``model`` takes; Whisper on the CPU unless it is the GPU model."""
    if engine == "whisper":
        return NEEDS["whisper:large-v3-turbo"] if "large" in (model or "large-v3-turbo") and model != "small" \
            else NEEDS["whisper:small"]
    if engine == "qwen3_asr_gpu":
        return NEEDS["qwen3_asr_gpu:Qwen/Qwen3-ASR-0.6B" if "0.6b" in (model or "").lower()
                     else "qwen3_asr_gpu:Qwen/Qwen3-ASR-1.7B"]
    return NEEDS.get(engine, Need(2.0))


# ---- what the computer has ----------------------------------------------------------------------------
@dataclass
class Memory:
    ram_total_gb: float
    ram_free_gb: float  # available now (free plus what the system can drop at once)
    vram_total_gb: float = 0.0
    vram_free_gb: float = 0.0


def _run(argv: list[str], timeout: float = 10) -> str:
    try:
        r = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return (r.stdout or "").strip() if r.returncode == 0 else ""
    except (OSError, subprocess.TimeoutExpired):
        return ""


def _cgroup_limit() -> tuple[float, float] | None:
    """Linux in a container (docker --memory): the cgroup's limit and use, in bytes; None without a limit."""
    for limit, used in (("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory.current"),
                        ("/sys/fs/cgroup/memory/memory.limit_in_bytes", "/sys/fs/cgroup/memory/memory.usage_in_bytes")):
        try:
            raw = Path(limit).read_text().strip()
            if raw == "max" or int(raw) >= 1 << 60:
                return None
            return float(raw), float(Path(used).read_text().strip())
        except (OSError, ValueError):
            continue
    return None


def ram() -> tuple[float, float]:
    """(total, available) RAM in GB; (0, 0) when it cannot be read. ``AIRVIBE_FAKE_RAM_GB`` ("total" or
    "total,free") stands in for the reading (the installers' tests: a 4 GB or an 8 GB computer)."""
    fake = os.environ.get("AIRVIBE_FAKE_RAM_GB", "")
    if fake:
        parts = [float(x) for x in fake.split(",")[:2]]
        return parts[0], parts[1] if len(parts) > 1 else parts[0] / 2
    try:
        if sys.platform == "win32":
            import ctypes

            class Mem(ctypes.Structure):
                _fields_ = [("len", ctypes.c_ulong), ("load", ctypes.c_ulong), ("total", ctypes.c_ulonglong),
                            ("avail", ctypes.c_ulonglong), ("tp", ctypes.c_ulonglong), ("ap", ctypes.c_ulonglong),
                            ("tv", ctypes.c_ulonglong), ("av", ctypes.c_ulonglong), ("ae", ctypes.c_ulonglong)]

            m = Mem()
            m.len = ctypes.sizeof(Mem)
            if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
                return 0.0, 0.0
            return m.total / GB, m.avail / GB
        if sys.platform == "darwin":
            total = int(_run(["sysctl", "-n", "hw.memsize"]) or 0)
            vm = _run(["vm_stat"])
            page = int((re.search(r"page size of (\d+)", vm) or [0, 16384])[1])
            pages = sum(int(m.group(1)) for k in ("free", "inactive", "speculative", "purgeable")
                        if (m := re.search(rf"Pages {k}:\s+(\d+)", vm)))
            return total / GB, (pages * page / GB) if pages else total / GB / 2
        info = Path("/proc/meminfo").read_text()
        total = int(re.search(r"MemTotal:\s+(\d+)", info).group(1)) * 1024
        m = re.search(r"MemAvailable:\s+(\d+)", info)
        avail = int(m.group(1)) * 1024 if m else total / 2
        cg = _cgroup_limit()
        if cg:
            total, avail = min(total, cg[0]), min(avail, max(0.0, cg[0] - cg[1]))
        return total / GB, avail / GB
    except (OSError, ValueError, AttributeError):
        return 0.0, 0.0


def gpu_memory() -> tuple[float, float]:
    """(total, free) memory of the first NVIDIA GPU in GB from nvidia-smi; (0, 0) without one."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return 0.0, 0.0
    out = _run([exe, "--query-gpu=memory.total,memory.used", "--format=csv,noheader,nounits"])
    try:
        total, used = (float(x) for x in out.splitlines()[0].split(",")[:2])
    except (ValueError, IndexError):
        return 0.0, 0.0
    return total / 1024, max(0.0, total - used) / 1024


def peak_rss_gb() -> float:
    """This process's peak resident memory so far (Windows: peak working set), in GB; 0 when unknown."""
    try:
        if sys.platform == "win32":
            import ctypes
            from ctypes import wintypes

            class Counters(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("faults", wintypes.DWORD), ("peak_wset", ctypes.c_size_t),
                            ("wset", ctypes.c_size_t), *[(f"x{i}", ctypes.c_size_t) for i in range(6)]]

            c = Counters()
            c.cb = ctypes.sizeof(Counters)
            k32 = ctypes.WinDLL("kernel32")
            k32.GetCurrentProcess.restype = wintypes.HANDLE
            info = ctypes.WinDLL("psapi").GetProcessMemoryInfo
            info.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
            if not info(k32.GetCurrentProcess(), ctypes.byref(c), c.cb):
                return 0.0
            return round(c.peak_wset / GB, 2)
        import resource

        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss  # KB on Linux, bytes on macOS
        return round(peak / (GB if sys.platform == "darwin" else 2**20), 2)
    except (OSError, AttributeError, ImportError, ValueError):
        return 0.0


def read(gpu: bool = True) -> Memory:
    t, f = ram()
    vt, vf = gpu_memory() if gpu else (0.0, 0.0)
    return Memory(round(t, 1), round(f, 1), round(vt, 1), round(vf, 1))


def ram_free_now() -> float:
    return ram()[1]


# ---- the notices (the engine's own words, in the UI language like its other notices) --------------------
NOTICES = {
    "start_short": {
        "en": "Not enough free memory for {engine} right now ({have} free, {need} needed): {fallback} is used "
              "for this run.",
        "zh": "现在空闲内存不够运行 {engine}（空闲 {have}，需要 {need}）：本次改用 {fallback}。",
        "zh-Hant": "現在可用記憶體不足以執行 {engine}（可用 {have}，需要 {need}）：本次改用 {fallback}。",
        "ja": "いま空きメモリが足りず {engine} を動かせません（空き {have}、必要 {need}）。今回は {fallback} を使います。",
    },
    "start_short_kept": {
        "en": "Memory is short for {engine} ({have} free, {need} needed) and no smaller speech engine is "
              "installed: it may be slow. Close a program, or run: airvibe setup --stt auto --download",
        "zh": "运行 {engine} 的内存不足（空闲 {have}，需要 {need}），且没有装更小的语音引擎，可能会变慢。"
              "关掉一些程序，或运行 airvibe setup --stt auto --download。",
        "zh-Hant": "執行 {engine} 的記憶體不足（可用 {have}，需要 {need}），且沒有安裝更小的語音引擎，可能會變慢。"
                   "關掉一些程式，或執行 airvibe setup --stt auto --download。",
        "ja": "{engine} にはメモリが足りません（空き {have}、必要 {need}）。小さい音声エンジンも入っていないため遅くなる"
              "かもしれません。ほかのアプリを閉じるか airvibe setup --stt auto --download を実行してください。",
    },
    "start_gpu_short": {
        "en": "Not enough free GPU memory for {engine} ({have} free, {need} needed) and no CPU speech engine is "
              "downloaded, so it was not loaded. Close programs that use the GPU and restart AirVibe, or run: "
              "airvibe setup --stt sense_voice --download",
        "zh": "显存不够运行 {engine}（空闲 {have}，需要 {need}），也没有下载 CPU 语音引擎，所以没有加载。"
              "关掉占用显卡的程序后重启 AirVibe，或运行 airvibe setup --stt sense_voice --download。",
        "zh-Hant": "顯示卡記憶體不足以執行 {engine}（可用 {have}，需要 {need}），也沒有下載 CPU 語音引擎，所以沒有載入。"
                   "關掉佔用顯示卡的程式後重新啟動 AirVibe，或執行 airvibe setup --stt sense_voice --download。",
        "ja": "GPU メモリが足りず {engine} を読み込みませんでした（空き {have}、必要 {need}）。CPU 用の音声エンジンも"
              "入っていません。GPU を使うアプリを閉じて AirVibe を再起動するか、airvibe setup --stt sense_voice "
              "--download を実行してください。",
    },
    "gpu_oom": {
        "en": "The GPU ran out of memory: switched to {fallback} for the rest of this run; no speech was lost.",
        "zh": "显卡内存用完了：本次剩下的时间改用 {fallback}，语音没有丢。",
        "zh-Hant": "顯示卡記憶體用完了：本次剩下的時間改用 {fallback}，語音沒有遺失。",
        "ja": "GPU メモリが足りなくなったため、今回は残りを {fallback} で続けます。音声は失われていません。",
    },
    "low_ram": {
        "en": "The computer is low on memory ({have} free): switched to {fallback} for the rest of this run; no "
              "speech was lost.",
        "zh": "电脑内存快用完了（空闲 {have}）：本次剩下的时间改用 {fallback}，语音没有丢。",
        "zh-Hant": "電腦記憶體快用完了（可用 {have}）：本次剩下的時間改用 {fallback}，語音沒有遺失。",
        "ja": "パソコンのメモリが残り少なくなりました（空き {have}）。今回は残りを {fallback} で続けます。音声は失われていません。",
    },
    # not about memory: a CPU speech model missing at the engine's start is downloaded first (models.fetch_missing)
    "model_download": {
        "en": "Downloading the speech model {engine} (about {size}); voice input works once it is done.",
        "zh": "正在下载语音模型 {engine}（约 {size}），下载完就能用语音了。",
        "zh-Hant": "正在下載語音模型 {engine}（約 {size}），下載完就能用語音了。",
        "ja": "音声モデル {engine} をダウンロードしています（約 {size}）。終わると音声入力が使えます。",
    },
    "model_progress": {
        "en": "Downloading the speech model {engine}: {pct}%",
        "zh": "正在下载语音模型 {engine}：{pct}%",
        "zh-Hant": "正在下載語音模型 {engine}：{pct}%",
        "ja": "音声モデル {engine} をダウンロード中：{pct}%",
    },
    "model_retry": {
        "en": "The download of {engine} stopped; trying again in {s} s (try {n} of {of}).",
        "zh": "{engine} 的下载中断了，{s} 秒后重试（第 {n} 次，共 {of} 次）。",
        "zh-Hant": "{engine} 的下載中斷了，{s} 秒後重試（第 {n} 次，共 {of} 次）。",
        "ja": "{engine} のダウンロードが止まりました。{s} 秒後にやり直します（{of} 回中 {n} 回目）。",
    },
    "model_ready": {
        "en": "The speech model {engine} is downloaded.",
        "zh": "语音模型 {engine} 下载好了。",
        "zh-Hant": "語音模型 {engine} 下載好了。",
        "ja": "音声モデル {engine} のダウンロードが終わりました。",
    },
    # not about memory: the speech model misses files in the cache and the Hub does not answer (airvibe.engines)
    "hub_unreachable": {
        "en": "Checking the speech model {engine} online, but the network is not reachable: it may take minutes "
              "and fail. Connect, or once online run: airvibe setup --download",
        "zh": "正在联网检查语音模型 {engine}，但网络不通：可能要等几分钟并失败。请联网，或联网后运行 airvibe setup --download。",
        "zh-Hant": "正在連網檢查語音模型 {engine}，但網路不通：可能要等幾分鐘並失敗。請連網，或連網後執行 airvibe setup --download。",
        "ja": "音声モデル {engine} をオンラインで確認していますが、ネットワークにつながりません。数分かかって失敗するかも"
              "しれません。接続するか、オンラインで airvibe setup --download を実行してください。",
    },
}


_listeners: list[Callable[[str, dict], None]] = []
_pending: list[tuple[str, dict]] = []  # said before anyone listened (the engine starts before the API)


def announce(code: str, params: dict) -> None:
    """A switch to tell the user about (``code``: a :data:`NOTICES` key). Logged; kept until a listener comes."""
    log.warning("notice: %s %s", code, params)  # memory switches, and the Hub unreachable while loading
    if not _listeners:
        _pending.append((code, params))
    for fn in _listeners:
        with contextlib.suppress(Exception):
            fn(code, params)


def listen(fn: Callable[[str, dict], None]) -> None:
    """``fn(code, params)`` for each notice; what was said before is given at once."""
    _listeners.append(fn)
    while _pending:
        code, params = _pending.pop(0)
        with contextlib.suppress(Exception):
            fn(code, params)


def notice(code: str, lang: str, **params) -> str:
    table = NOTICES[code]
    return table.get(lang, table["en"]).format(**params)


def gb(x: float) -> str:
    return f"{x:.1f} GB"


# ---- engine start -------------------------------------------------------------------------------------
@dataclass
class Plan:
    engine: str
    model: str
    notice_code: str = ""  # "" = the configured engine, nothing to say
    params: dict | None = None


class GpuMemoryShort(RuntimeError):
    """A GPU speech model was not loaded: too little free GPU memory, and no CPU engine on disk to use instead.
    Loading it anyway can end the whole process without a word (a segmentation fault in PyTorch)."""


def fits_now(engine: str, model: str, mem: Memory) -> str:
    """"" when ``engine`` can load with this much free memory, else what is short ("ram" or "gpu")."""
    n = need(engine, model)
    if n.vram_gb and mem.vram_total_gb and mem.vram_free_gb < n.vram_gb:
        return "gpu"
    # a GPU engine also loads PyTorch and CUDA into RAM; the model itself mostly goes to the GPU
    if mem.ram_total_gb and mem.ram_free_gb < n.ram_gb:
        return "ram"
    return ""


def plan_start(engine: str, model: str, chain: list[tuple[str, str]], mem: Memory | None = None) -> Plan:
    """The engine to load now: the configured one when it fits the free memory, else the first of ``chain``
    (smaller engines, already installed and on disk) that does. Nothing fits: the configured one, said so."""
    mem = mem or read(gpu=bool(need(engine, model).vram_gb))
    short = fits_now(engine, model, mem)
    if not short:
        return Plan(engine, model)
    n = need(engine, model)
    have, needed = ((mem.vram_free_gb, n.vram_gb) if short == "gpu" else (mem.ram_free_gb, n.ram_gb))
    for e, m in chain:
        if not fits_now(e, m, mem):
            return Plan(e, m, "start_short", {"have": gb(have), "need": gb(needed)})
    if short == "gpu":  # not "kept": airvibe.engines.build_engine refuses to load it (GpuMemoryShort) and says why
        return Plan(engine, model)
    return Plan(engine, model, "start_short_kept", {"have": gb(have), "need": gb(needed)})


# ---- while transcribing --------------------------------------------------------------------------------
def is_oom(e: BaseException) -> bool:
    """A CUDA (PyTorch, CTranslate2) or host out-of-memory error."""
    if isinstance(e, MemoryError):
        return True
    name = type(e).__name__
    text = str(e).lower()
    return name == "OutOfMemoryError" or "out of memory" in text or "cuda_error_out_of_memory" in text \
        or "failed to allocate" in text


def free_gpu_cache(idle: bool = False) -> None:
    """Give back what a model that was dropped held. ``idle``: nothing runs on the GPU in this process. Then the matrix
    library's scratch memory goes too: 40 MB, one piece per thread that recognised something, but each keeps a block of
    PyTorch's memory from being freed, 0.6 to 1.2 GB together (measured with Qwen3-ASR-1.7B, D107)."""
    gc.collect()
    if "torch" in sys.modules:
        if idle:
            with contextlib.suppress(Exception):
                sys.modules["torch"]._C._cuda_clearCublasWorkspaces()
        with contextlib.suppress(Exception):
            sys.modules["torch"].cuda.empty_cache()


class GuardedEngine:
    """The speech engine with a way down: a CUDA out-of-memory error, or free RAM under :data:`LOW_RAM_GB`
    (read at most every :data:`CHECK_EVERY_S`), switches to the next engine of ``chain`` for the rest of the
    run (the current model is freed first), and the phrase is done again; ``notify(code, params)`` is called
    once per switch. Never raises for memory: with nothing smaller left, the error of the smallest engine is
    logged and an empty text returned, so the live transcriber goes on with the next phrase.

    ``chain``: (engine, model, display name) smaller engines, installed and on disk; ``build(engine, model)``
    makes one; ``ram_free`` reads the free RAM in GB (tests give a fake)."""

    prewarmed = True

    def __init__(self, inner, label: str, chain: list[tuple[str, str, str]], build: Callable[[str, str], object],
                 notify: Callable[[str, dict], None] | None = None, ram_free: Callable[[], float] = ram_free_now,
                 clock: Callable[[], float] = time.monotonic) -> None:
        self.inner, self.label = inner, label
        self.chain = list(chain)
        self._build, self._notify, self._ram_free, self._clock = build, notify, ram_free, clock
        self._checked = -1e9
        self._lock = threading.RLock()
        self.switches: list[str] = []

    @property
    def name(self) -> str:
        return getattr(self.inner, "name", "?")

    def _pressure(self) -> float | None:
        """Free RAM in GB when it is under the floor (read at most every CHECK_EVERY_S), else None."""
        now = self._clock()
        if not self.chain or now - self._checked < CHECK_EVERY_S:
            return None
        self._checked = now
        try:
            free = self._ram_free()
        except Exception:  # noqa: BLE001 - a reading that fails never stops the transcription
            return None
        return free if free and free < LOW_RAM_GB else None

    def _step_down(self, code: str, params: dict) -> bool:
        """Free the current model and load the next of the chain that loads; False when none is left (the current
        one is kept: nothing smaller to go to)."""
        with self._lock:
            if not self.chain:
                return False
            old = self.label
            self.inner = None
            free_gpu_cache()
            while self.chain:
                engine, model, label = self.chain.pop(0)
                try:
                    self.inner = self._build(engine, model)
                except Exception as e:  # noqa: BLE001 - try the next smaller one
                    log.warning("memory guard: %s did not load (%s)", label, e)
                    free_gpu_cache()
                    continue
                self.label = label
                self.switches.append(label)
                log.warning("memory guard: %s -> %s (%s %s)", old, label, code, params)
                if self._notify:
                    with contextlib.suppress(Exception):
                        self._notify(code, {**params, "engine": old, "fallback": label})
                return True
            return False

    def _call(self, method: str, *args, **kwargs):
        free = self._pressure()
        if free is not None:
            self._step_down("low_ram", {"have": gb(free)})
        while True:
            inner = self.inner
            if inner is None:
                raise RuntimeError("no speech engine is loaded (memory)")
            fn = getattr(inner, method, None)
            if fn is None:  # the smaller engine lacks this helper (decode, language_probs): its plain transcribe
                if method in ("decode",):
                    from .stt.base import SttResult

                    r = inner.transcribe(args[0], lang_hint=args[1] if len(args) > 1 else kwargs.get("lang"))
                    return SttResult(r.text, r.lang, r.confidence, r.no_speech_prob)
                if method == "language_probs":
                    return {}
                if method == "pick_language":
                    return kwargs.get("prior", args[1] if len(args) > 1 else None)
                raise AttributeError(method)
            try:
                return fn(*args, **kwargs)
            except Exception as e:
                if not is_oom(e):
                    raise
                code = "gpu_oom" if "cuda" in str(e).lower() or type(e).__name__ == "OutOfMemoryError" else "low_ram"
                log.warning("memory guard: %s on %s: %s", type(e).__name__, self.label, str(e)[:200])
                if not self._step_down(code, {"have": gb(ram_free_now())}):
                    log.error("memory guard: no smaller speech engine left; this phrase is skipped")
                    from .stt.base import SttResult

                    return SttResult("") if method in ("transcribe", "decode") else (
                        {} if method == "language_probs" else None)

    def transcribe(self, *args, **kwargs):
        return self._call("transcribe", *args, **kwargs)

    @property
    def languages(self):
        """The engine in use's languages (the settings window sets them on the loaded engine)."""
        return self.inner.languages

    @languages.setter
    def languages(self, value) -> None:
        self.inner.languages = value

    def __getattr__(self, attr):
        """The engine in use's other helpers; decode / language_probs / pick_language go through the guard. Only
        what the engine in use has exists here (callers test ``hasattr(engine, "decode")``)."""
        if attr.startswith("_"):
            raise AttributeError(attr)
        value = getattr(self.__dict__.get("inner"), attr)
        if attr in GUARDED:
            return functools.partial(self._call, attr)
        return value


GUARDED = ("decode", "language_probs", "pick_language")


