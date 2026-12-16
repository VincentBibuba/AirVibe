"""What the first-launch setup window shows, as one JSON line: this PC, every speech engine with its status
here (the recommended one, ones too heavy), the languages to choose from, the key choices and the coding agents.

    python -m airvibe.setup_plan [--languages zh,en] [--lang zh]

Standard library only: the window runs it with a bare Python 3.12 before any package is installed (from the
engine's source folder). The engine table is airvibe.models' (one table for the installers, setup, doctor and the
settings window); nothing is written.
"""

from __future__ import annotations

import argparse
import json
import sys

from . import agent_setup, install_report, keyadvice, languages, memguard, models

# the engine's own packages, without and with a CUDA PyTorch (install_report.VENV_GB), for the sizes shown
PACKAGES_GB = install_report.VENV_GB
WHISPER_GPU_GB = 2.5  # faster-whisper with NVIDIA's cuBLAS and cuDNN: 2.35 GB measured


def engine_rows(advice: dict, gpu: models.Gpu | None, langs, ram: float | None) -> list[dict]:
    rows = []
    for row in advice["engines"]:
        c = models.choose(row["engine"], gpu, langs, ram_gb=ram)
        need = memguard.need(c.engine, c.model)
        # a CUDA PyTorch (6 GB with the engine), Whisper on the GPU (CUDA libraries, about 3 GB), else the CPU packages
        packages = PACKAGES_GB["gpu"] if c.gpu else WHISPER_GPU_GB if c.extra == "gpu" else PACKAGES_GB["cpu"]
        rows.append({**row, "model_gb": c.size_gb, "packages_gb": packages,
                     "ram_gb": need.ram_gb, "vram_gb": need.vram_gb, "gpu": c.gpu,
                     "key": f"{c.engine}:{c.model}" if c.engine in ("qwen3_asr_gpu", "whisper") else c.engine})
    return rows


def plan(language_list: str = "", lang: str = "") -> dict:
    gpu = models.detect_gpu()
    ram_total = round(memguard.ram()[0], 1) or None
    machine = install_report.machine()
    langs = language_list or machine["suggested_languages"]
    lang = lang or languages.ui_from_locale(machine["system_language"])
    advice = models.advise(langs, lang, gpu=gpu, ram_gb=ram_total, is_installed=lambda _e: True)
    env = keyadvice.detect(probe_shortcuts=False)
    keys = [{"id": k, "talk": t, "dictate": d, "talk_name": keyadvice.name(t, env.mac),
             "dictate_name": keyadvice.name(d, env.mac) if d else ""} for k, (t, d, _line) in keyadvice.choices(env).items()]
    agents = agent_setup.detect_agents()
    return {
        "machine": machine, "ui_lang": lang, "languages": models.language_list(langs),
        "all_languages": [{"code": c, "name": languages.NATIVE[c]} for c in languages.CODES],
        "recommended": advice["recommended"], "model": advice["model"], "name": advice["name"], "tier": advice["tier"],
        "supported": advice["supported"], "reason": advice["reason"]["text"],
        "engines": engine_rows(advice, gpu, langs, ram_total),
        "keys": keys, "keys_recommended": keyadvice.recommend(env), "chinese_ime": env.chinese, "japanese_ime": env.japanese,
        "mac": env.mac, "agents": agents, "agent_recommended": agent_setup.recommend_agent(agents),
        # mainland China: the mirrors are offered first (the window also tries huggingface.co itself)
        "china_hint": machine["system_language"].lower() in ("zh-cn", "zh-hans", "zh-sg") or machine["system_language"] == "zh",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="python -m airvibe.setup_plan")
    ap.add_argument("--languages", default="", help="comma-separated codes (zh,ja,en); default: the system's and English")
    ap.add_argument("--lang", default="", help="the window's language: zh, zh-Hant, ja, en")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    print(json.dumps(plan(a.languages, a.lang), ensure_ascii=True))
    return 0


if __name__ == "__main__":
    sys.exit(main())
