"""``airvibe selftest``: proof that an install works, with no microphone, no key press and no window.

1. The engine starts (``airvibe serve`` on a free port of its own, so an AirVibe that is already running is not
   touched) and answers ``/health`` and an API call with its token; then it is stopped.
2. The configured speech engine transcribes a bundled clip (``assets/selftest.flac``: 11 s of John F.
   Kennedy's 1961 inaugural address, a work of the US government and so in the public domain) and the text
   is compared with what was said.

The last line printed is one JSON object, for installers and AI agents to read.
"""

from __future__ import annotations

import dataclasses
import json
import os
import re
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from .config import Config, open_local

CLIP = Path(__file__).resolve().parent / "assets" / "selftest.flac"
SAID = "And so, my fellow Americans, ask not what your country can do for you, ask what you can do for your country."
PASS_SHARE = 0.7  # this share of the spoken words must come back (CPU models drop a word or two)


def words(text: str) -> list[str]:
    return re.findall(r"[a-z']+", text.lower())


def heard_share(text: str, said: str = SAID) -> float:
    """Which share of the words said are in the text (each counted as often as it was said)."""
    want, got = words(said), words(text)
    pool = {w: got.count(w) for w in set(got)}
    hit = 0
    for w in want:
        if pool.get(w, 0) > 0:
            pool[w] -= 1
            hit += 1
    return hit / len(want) if want else 0.0


def free_port() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]
    finally:
        s.close()


def _get(url: str, token: str = "", timeout: float = 2.0) -> dict:
    req = urllib.request.Request(url, headers={"x-airvibe-token": token} if token else {})
    with open_local(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def check_serve(cfg: Config, timeout_s: float = 90.0, port: int | None = None) -> dict:
    """Start the engine as its own process (no key hook, the speech model not preloaded), wait for /health,
    call one API route with the token, stop it."""
    port = port or free_port()
    env = {**os.environ, "AIRVIBE_DATA": str(cfg.data_dir), "AIRVIBE_PORT": str(port), "AIRVIBE_NO_KEYHOOK": "1",
           "AIRVIBE_NO_PREFLIGHT": "1", "AIRVIBE_NO_PRELOAD": "1", "PYTHONUNBUFFERED": "1"}
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW
    proc = subprocess.Popen([sys.executable, "-m", "airvibe.cli", "serve", "--port", str(port)], env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, creationflags=flags)
    t0 = time.monotonic()
    out: dict = {"ok": False, "port": port}
    try:
        while time.monotonic() - t0 < timeout_s:
            if proc.poll() is not None:
                tail = (proc.stdout.read() or b"").decode("utf-8", "replace").strip().splitlines()[-6:]
                out["error"] = f"the engine exited with code {proc.returncode}: " + " | ".join(tail)
                return out
            try:
                health = _get(f"http://127.0.0.1:{port}/health", timeout=1.0)
            except Exception:  # noqa: BLE001 - not up yet
                time.sleep(0.5)
                continue
            out["health"] = health
            out["start_s"] = round(time.monotonic() - t0, 1)
            token = (cfg.data_dir / "api-token").read_text(encoding="utf-8").strip()
            settings = _get(f"http://127.0.0.1:{port}/vibe/settings", token)
            out["ok"] = bool(health.get("ok")) and isinstance(settings, dict)
            return out
        out["error"] = f"no answer on /health within {timeout_s:.0f} s"
        return out
    except Exception as e:  # noqa: BLE001
        out["error"] = f"{type(e).__name__}: {e}"[:300]
        return out
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill()


def load_clip(path: Path):
    """Mono float32 at 16 kHz."""
    import numpy as np
    import soundfile as sf

    x, sr = sf.read(str(path), dtype="float32", always_2d=True)
    x = x.mean(axis=1)
    if sr != 16000:
        import soxr

        x = soxr.resample(x, sr, 16000).astype(np.float32)
    return x


HEARTBEAT_S = 30.0  # "still loading" this often while the model loads (minutes of silence before)


def _quiet(_line: str) -> None:
    pass


def check_stt(cfg: Config, clip: Path = CLIP, said: str = SAID, say: Callable[[str], None] = _quiet) -> dict:
    """Load the configured speech engine and transcribe the clip; ``say`` gets the progress lines."""
    from . import memguard, models
    from .engines import build_engine
    from .languages import asr, chosen

    out: dict = {"ok": False, "engine": cfg.stt.engine, "clip": clip.name}
    if clip == CLIP and "en" not in asr(cfg):  # the bundled clip is English: an engine held to other languages
        cfg = dataclasses.replace(cfg, languages=[*chosen(cfg), "en"])  # would not hear it
    lang = models.ui_lang(cfg.ui_lang)
    memguard.listen(lambda code, p: say("  " + memguard.notice(code, lang, **p)))  # e.g. the Hub unreachable
    loaded = threading.Event()
    t0 = time.monotonic()

    def heartbeat() -> None:
        while not loaded.wait(HEARTBEAT_S):
            say(f"  still loading the speech model ({time.monotonic() - t0:.0f} s)...")

    say(f"Loading the speech model ({cfg.stt.engine}); a GPU model takes up to a minute...")
    beat = threading.Thread(target=heartbeat, daemon=True)
    beat.start()
    try:
        try:
            audio = load_clip(clip)
            engine = build_engine(cfg)
        finally:
            loaded.set()
            beat.join()  # a "still loading" on its way comes before the next line, not after it
        out["load_s"] = round(time.monotonic() - t0, 1)
        say(f"Transcribing the clip ({out['load_s']} s to load)...")
        t1 = time.monotonic()
        res = engine.transcribe(audio, lang_hint="en")
        out["transcribe_s"] = round(time.monotonic() - t1, 2)
    except Exception as e:  # noqa: BLE001 - most often a model that is not downloaded
        out["error"] = f"{type(e).__name__}: {e}"[:300]
        out["fix"] = "airvibe setup --download  (then airvibe doctor)"
        return out
    out["engine"] = getattr(engine, "name", cfg.stt.engine)
    from .memguard import peak_rss_gb

    out["peak_rss_gb"] = peak_rss_gb()  # the engine with its model (CI holds it to the tier's budget)
    out["text"] = res.text
    out["heard"] = round(heard_share(res.text, said), 2)
    out["ok"] = out["heard"] >= PASS_SHARE
    if not out["ok"]:
        out["fix"] = "the model heard something else: run airvibe doctor; airvibe setup --stt <another engine> --download"
    return out


def run(cfg: Config, serve: bool = True, stt: bool = True, clip: Path = CLIP, said: str = SAID,
        say: Callable[[str], None] = _quiet) -> dict:
    """Both checks; ``say`` gets a line as each starts (``print`` from the command line)."""
    result: dict = {"selftest": "airvibe", "platform": sys.platform, "data_dir": str(cfg.data_dir)}
    if serve:  # first, so a large GPU model is not loaded twice at once
        say("Starting the engine on a port of its own...")
        result["serve"] = check_serve(cfg)
    if stt:
        result["stt"] = check_stt(cfg, clip, said, say)
    result["ok"] = all(result[k]["ok"] for k in ("serve", "stt") if k in result)
    return result


def lines(result: dict) -> list[str]:
    """The result for a person: one line per check, a fix under a failed one."""
    out = []
    s, t = result.get("serve"), result.get("stt")
    if s:
        out.append(f"{'✓' if s['ok'] else '✗'} engine: " + (f"answered /health on port {s['port']} after "
                                                           f"{s.get('start_s')} s" if s["ok"] else s.get("error", "no answer")))
    if t:
        detail = (f"{t['engine']} heard {t['heard']:.0%} of the clip in {t.get('transcribe_s')} s: {t['text']!r}"
                  if "text" in t else t.get("error", ""))
        out.append(f"{'✓' if t['ok'] else '✗'} speech: {detail}")
        if not t["ok"] and t.get("fix"):
            out.append(f"    fix: {t['fix']}")
    return out


def report(result: dict) -> int:
    for line in lines(result):
        print(line)
    print(json.dumps(result))  # ASCII: readable whatever the console code page
    return 0 if result["ok"] else 1
