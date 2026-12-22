"""Command line: ``airvibe setup | doctor | selftest | config | skill | devices | serve``."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from .config import DEFAULT_PORT, ConfigFileError, load_config


def cmd_devices(_args) -> None:
    if sys.platform == "win32":
        from .audio.capture import list_devices
    else:
        from .audio.mic import list_devices

    devs = list_devices()
    for kind, items in devs.items():
        print(f"[{kind}]")
        for d in items:
            print(f"  {d.index:3d}  {d.name}  ({d.samplerate} Hz, {d.channels} ch)")


def cmd_serve(args) -> None:
    import uvicorn

    from .api.server import create_app
    from .config import default_data_dir
    from .engines import build_guarded, build_router
    from .languages import migrate

    migrate(default_data_dir())  # an install from before the languages setting keeps zh, ja, en
    cfg = load_config()
    # the speech engine behind the memory guard: a smaller one when memory is short
    app = create_app(cfg, engine_factory=lambda: build_guarded(cfg, download=True), router_factory=lambda: build_router(cfg))
    print(f"AirVibe engine on http://127.0.0.1:{args.port or cfg.api_port}  (token in {cfg.data_dir / 'api-token'})")
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=args.port or cfg.api_port, log_level="warning"))
    server.run()


def cmd_setup(args) -> None:
    """A first config.toml for this machine (speech model by GPU and languages), the model download, and the
    coding agent (airvibe.agent_setup)."""
    from . import agent_setup, models
    from .config import default_data_dir

    data_dir = default_data_dir()
    cfg_path = data_dir / "config.toml"
    if args.keys == "list":  # what `--keys` offers on this PC, the recommended one marked; nothing is written
        from . import keyadvice

        print("Keys to hold (airvibe setup --keys <name>):")
        print("\n".join(keyadvice.choice_lines(keyadvice.detect(probe_shortcuts=False))))
        return
    languages = args.languages or None
    if languages is None and cfg_path.exists():  # the configured ones, else the system's and English
        from .languages import chosen

        languages = chosen(load_config(data_dir))
    if args.recommend:  # for the installer: what to install for this PC; nothing is written
        import json

        gpu = models.detect_gpu()
        c = models.choose(args.stt or "auto", gpu, languages)
        agents = agent_setup.detect_agents()
        print(json.dumps({"engine": c.engine, "model": c.model, "why": c.why, "tier": c.tier, "supported": c.supported,
                          "torch": c.gpu, "extra": c.extra, "torch_index": gpu.torch_index if gpu else "",
                          "gpu": gpu.name if gpu else "", "vram_gb": gpu.vram_gb if gpu else 0, "size_gb": c.size_gb,
                          "languages": models.language_list(languages),
                          "agent": agent_setup.recommend_agent(agents), "agents": agents}))
        return
    if args.show:  # for the installers: what is configured now, as JSON; nothing is written
        import json

        cfg = load_config(data_dir)
        vibe = cfg.vibe or {}
        print(json.dumps({"config": str(cfg_path), "exists": cfg_path.exists(), "data_dir": str(data_dir),
                          "engine": cfg.stt.engine, "model": cfg.stt.model, "port": cfg.api_port,
                          "driver": vibe.get("driver", "airvibe"), "agent": vibe.get("agent") or "claude",
                          "workdir": vibe.get("workdir", ""), "ptt_key": vibe.get("ptt_key", ""),
                          "dictate_key": vibe.get("dictate_key", "")}, ensure_ascii=False))
        return
    first = not cfg_path.exists()
    if args.stt or first:
        choice = models.choose(args.stt or "auto", models.detect_gpu(), languages)
        if args.model:
            choice.model = args.model
        print(f"Speech model: {choice.engine} {choice.model or ''} (tier {choice.tier}: {choice.why})")
        model = choice.model
        if choice.engine in models.LOCAL:  # a sherpa-onnx model: a folder under the data directory
            model = str(models.local_dir(choice.engine, data_dir))
        # the language AirVibe and the app speak (ui_lang): asked for, else the one spoken, else the system's
        from .languages import system_ui_lang

        spoken = models.language_list(languages)
        lang = args.lang or (spoken[0] if len(spoken) == 1 and spoken[0] in ("en", "ja") else system_ui_lang())
        agent_setup.write_base_config(data_dir, choice.engine, model, lang, args.port,
                                      languages=spoken if args.languages else None)
        print(f"Saved {cfg_path}")
    if args.keys or first:  # asked for, or a first config: the keys that fit this PC
        print("\n".join(agent_setup.setup_keys(data_dir, args.keys or "auto").lines))
    if args.download or args.stt:
        cfg = load_config(data_dir)
        choice = models.Choice(cfg.stt.engine, cfg.stt.model, "", False)
        if choice.engine == "qwen3_asr_gpu" and "/" not in choice.model:
            from .stt.qwen3 import DEFAULT_MODEL

            choice.model = DEFAULT_MODEL
        if models.is_downloaded(choice, data_dir, legacy=False):
            print(f"{choice.model or choice.engine}: already downloaded")
        elif not args.no_download:
            print(f"Downloading {choice.model or choice.engine} (about {choice.size_gb:g} GB; resumes if stopped)...")
            try:
                models.download(choice, data_dir)
            except Exception as e:  # noqa: BLE001 - plain words on screen, the traceback in setup.log
                print("\n".join(models.download_failed(e, data_dir, choice.model or choice.engine)))
                sys.exit(1)
            print("Download done.")
        spare = models.fallback_for(choice, models.language_list(languages))
        if spare and not args.no_download and not models.is_downloaded(spare, data_dir):
            # the memory guard drops to it when memory runs short; nothing is downloaded while transcribing
            print(f"Downloading {models.display_name(spare.engine)} (about {spare.size_gb:g} GB), the smaller engine "
                  "AirVibe switches to when memory runs short...")
            try:
                models.download(spare, data_dir)
            except Exception as e:  # noqa: BLE001 - the main model is there; this one is a spare
                print(f"  not downloaded ({type(e).__name__}); AirVibe works without it")
    if not args.no_skill:  # the AirVibe skill for Claude Code, Codex and Gemini CLI (airvibe.skill)
        from . import skill

        try:
            print("\n".join(skill.install()))
        except OSError as e:
            print(f"Agent skill: not installed ({e}); run `airvibe skill install` later")
    if args.agent:
        res = agent_setup.setup_agent(args.agent, data_dir, workdir=args.workdir or "", hub=args.hub or "")
        print("\n".join(res.lines))
        if not res.ok:
            sys.exit(1)
    elif args.workdir:  # the project folder alone (no agent yet): the agent that is wired later works there
        print(agent_setup.set_workdir(data_dir, args.workdir))
    print("Next: airvibe doctor")


def cmd_doctor(args) -> None:
    from . import doctor

    sys.exit(doctor.report(doctor.run(load_config(), port=args.port, mic=args.mic), as_json=args.json))


def cmd_selftest(args) -> None:
    from . import selftest

    cfg = load_config()
    clip = Path(args.clip) if args.clip else selftest.CLIP
    said = args.said or (selftest.SAID if not args.clip else "")
    sys.exit(selftest.report(selftest.run(cfg, serve=not args.no_serve, stt=not args.no_stt, clip=clip, said=said,
                                          say=lambda line: print(line, flush=True))))


def main(argv: list[str] | None = None) -> None:
    try:
        _main(argv)
    except ConfigFileError as e:  # one line saying which line of config.toml to fix, not a traceback
        sys.exit(f"airvibe: {e}")


def _main(argv: list[str] | None = None) -> None:
    logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    p = argparse.ArgumentParser(prog="airvibe")
    sub = p.add_subparsers(dest="cmd", required=True)
    st = sub.add_parser("setup", help="first config, speech model download, and wiring to your coding agent")
    st.add_argument("--agent", choices=["claude", "codex", "gemini", "antigravity", "dsh", "orca", "t3code"])
    st.add_argument("--stt", choices=["auto", "qwen3_asr_gpu", "funasr_nano_gpu", "whisper", "funasr_nano", "sense_voice"],
                    help="speech engine (default: auto from the GPU and --languages, only on the first run)")
    st.add_argument("--model", help="with --stt: a Hugging Face id, a Whisper name or a folder")
    st.add_argument("--languages", default="",
                    help="the languages you speak, comma-separated (zh, zh-Hant, ja, en, ko, es, ...; one language: "
                         "its best engine, two or more: speech that switches language); mixed = zh,ja,en; default: "
                         "the configured ones, else the system's language and English")
    st.add_argument("--keys", choices=["auto", "keyboard", "mouse", "pause", "one", "list"],
                    help="the keys to hold for talking and dictating (auto = what fits this PC; list = show them)")
    st.add_argument("--lang", choices=["zh", "zh-Hant", "ja", "en"],
                    help="the language AirVibe and its app speak to you (default: the system's, English when it is none of these)")
    st.add_argument("--recommend", action="store_true",
                    help="print the speech engine that fits this PC (with --stt / --languages) as JSON; changes nothing")
    st.add_argument("--show", action="store_true", help="print what is configured now as JSON; changes nothing")
    st.add_argument("--download", action="store_true", help="download the configured speech model now")
    st.add_argument("--no-download", action="store_true")
    st.add_argument("--workdir", help="the project folder the agent works in (default: Documents/<app name>)")
    st.add_argument("--hub", help="with --agent orca: the Orca bot that takes commands that name nobody")
    st.add_argument("--port", type=int, help=f"the engine's port (default {DEFAULT_PORT})")
    st.add_argument("--no-skill", action="store_true",
                    help="do not install the AirVibe skill for Claude Code / Codex / Gemini CLI (airvibe skill install)")
    dp = sub.add_parser("doctor", help="check everything AirVibe needs; one fix per problem")
    dp.add_argument("--port", type=int)
    dp.add_argument("--mic", action="store_true", help="also record 1.5 s from the microphone")
    dp.add_argument("--json", action="store_true")
    tp = sub.add_parser("selftest", help="start the engine and transcribe a bundled clip (no microphone, no keys)")
    tp.add_argument("--no-serve", action="store_true", help="skip starting the engine")
    tp.add_argument("--no-stt", action="store_true", help="skip the speech model")
    tp.add_argument("--clip", help="another audio file to transcribe (with --said: what it says)")
    tp.add_argument("--said", help="the words in --clip")
    from . import config_cli, skill

    config_cli.add_parser(sub)
    skill.add_parser(sub)
    sub.add_parser("devices", help="list the microphones")
    sp = sub.add_parser("serve", help="run the local API for the app")
    sp.add_argument("--port", type=int)
    args = p.parse_args(argv)
    if args.cmd == "setup":
        cmd_setup(args)
    elif args.cmd == "doctor":
        cmd_doctor(args)
    elif args.cmd == "selftest":
        cmd_selftest(args)
    elif args.cmd == "devices":
        cmd_devices(args)
    elif args.cmd == "serve":
        cmd_serve(args)
    elif args.cmd == "config":
        sys.exit(config_cli.main(args))
    elif args.cmd == "skill":
        sys.exit(skill.main(args))


if __name__ == "__main__":
    main()
