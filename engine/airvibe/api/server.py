"""Local API for the app: REST control + a WebSocket event stream. Binds to 127.0.0.1 with a token."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import secrets
import sys
import threading
import time
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse

from ..config import Config, stt_rest_after_s
from ..vibe_hub import wake_gate

log = logging.getLogger(__name__)



def _warm_up_voice() -> None:
    try:
        from ..vibe import warm_up_voice

        warm_up_voice()
    except Exception:  # the recording itself says what is missing
        log.warning("voice warm-up failed", exc_info=True)


def ensure_token(data_dir: Path) -> str:
    path = data_dir / "api-token"
    if path.exists():
        return path.read_text(encoding="utf-8").strip()
    data_dir.mkdir(parents=True, exist_ok=True)
    tok = secrets.token_urlsafe(24)
    path.write_text(tok, encoding="utf-8")
    return tok


def create_app(cfg: Config, engine_factory=None, router_factory=None) -> FastAPI:
    # the app's windows are file:// pages, which Electron lets reach the engine without CORS; no API browser either
    app = FastAPI(title="AirVibe engine", version="0.1.1", docs_url=None, redoc_url=None, openapi_url=None)
    token = ensure_token(cfg.data_dir)

    # a request body that is not JSON, or not UTF-8 (request.json() in any endpoint): the caller's mistake, so 400
    # with why, not 500
    @app.exception_handler(json.JSONDecodeError)
    @app.exception_handler(UnicodeDecodeError)
    async def bad_body(request: Request, exc: Exception):
        tb = exc.__traceback__
        while tb and not (tb.tb_frame.f_code.co_name == "json" and "starlette" in tb.tb_frame.f_code.co_filename):
            tb = tb.tb_next
        if tb is None:  # not raised by request.json(): a fault of the engine (500, logged)
            raise exc
        return JSONResponse({"detail": f"the body is not JSON in UTF-8: {exc}"[:200]}, status_code=400)

    state: dict = {"session": None, "clients": set(), "engine": None, "history": []}

    def check(req_token: str | None) -> None:
        if not req_token or not secrets.compare_digest(req_token, token):
            raise HTTPException(status_code=401, detail="bad token")

    def broadcast(ev: dict) -> None:
        if ev.get("type", "").startswith("vibe_") and "ts" not in ev:
            ev = {**ev, "ts": round(time.time(), 3)}  # the console draws timelines from these
        # keep what a reconnecting overlay needs; streaming in-between states are followed by a final event,
        # "screenshot taken" is a notice of the moment, the waiting list is sent whole on connecting, and a
        # text for the app to paste is never pasted again
        transient = ev.get("type") in ("vibe_text", "vibe_partial", "shot_taken", "vibe_waiting", "type_text",
                                       "stt_loading")
        if not transient:
            history = state["history"]
            if ev.get("type") == "vibe_orca":  # Orca's board: a reconnecting overlay needs only the newest
                history[:] = [h for h in history if h.get("type") != "vibe_orca"]
            history.append(ev)
            if len(history) > 2000:  # the engine runs all day: stay bounded
                del history[:-1500]
        data = json.dumps(ev, ensure_ascii=False)
        for ws in list(state["clients"]):
            asyncio.ensure_future(_send(ws, data))

    app.state.airvibe = state  # for tests and debugging
    app.state.broadcast = broadcast

    async def _send(ws: WebSocket, data: str) -> None:
        try:
            await ws.send_text(data)
        except Exception:  # noqa: BLE001 - client went away
            state["clients"].discard(ws)

    from ..stt.lazy import LazyEngine

    # the speech model loads in the background from the start: the first command does not wait for it
    if engine_factory:
        # AIRVIBE_NO_PRELOAD=1: `airvibe selftest` only checks that the engine answers
        preload = cfg.preload_stt and os.environ.get("AIRVIBE_NO_PRELOAD") != "1"
        state["engine"] = LazyEngine(engine_factory, start=preload, rest_after=lambda: stt_rest_after_s(cfg),
                                     busy=lambda: voice_needed())
        if preload:  # and what a recording needs besides the model: the first push-to-talk loses no words
            threading.Thread(target=_warm_up_voice, name="voice-warm-up", daemon=True).start()

    def engine():
        if state["engine"] is not None:
            state["engine"].start()
        return state["engine"]

    def voice_needed() -> bool:
        """The speech model stays loaded (D107): a talk or dictation key is held. A mic that only waits for somebody
        to speak (always on, or after a reply was read) does not count."""
        ptt, dictate = vstate.get("ptt"), vstate.get("dictate")
        return bool((dictate and dictate.active)
                    or (ptt and ptt.active and not ptt.wait_for_speech and not vstate.get("continuous")))

    def wake_engine() -> None:
        """Somebody starts to speak: a speech model that was let go is loaded while the words are being recorded,
        and the overlay says so."""
        eng = engine()
        if eng is not None and not eng.ready and not state.get("stt_loading"):
            asyncio.ensure_future(watch_stt_load())

    def wake_on_speech(also=None):
        """``on_speech`` of a mic that waits (called in the recording thread): the first words wake the model."""
        loop = asyncio.get_running_loop()

        def on_speech() -> None:
            loop.call_soon_threadsafe(wake_engine)
            if also is not None:
                also()

        return on_speech

    @app.get("/health")
    async def health():
        return {"ok": True}

    # ---- settings window ------------------------------------------------------------------------
    @app.get("/settings")
    async def get_settings(request: Request):
        check(request.headers.get("x-airvibe-token"))
        from .. import settings

        return {"schema": settings.schema(), "values": settings.values(cfg), "explicit": settings.explicit(cfg)}

    @app.put("/settings")
    async def put_settings(request: Request):
        """Store changes in settings.json and apply them to the running engine (next session uses them)."""
        check(request.headers.get("x-airvibe-token"))
        from .. import settings
        from ..config import load_config
        from ..overlay_look import look

        was_verbatim, was_done_max, was_announce, was_look = verbatim_on(), done_max(), announce_on(), look(cfg)
        changes = (await request.json()).get("values") or {}
        if not isinstance(changes, dict):
            raise HTTPException(400, "values must be an object")
        try:
            restart = settings.save(cfg.data_dir, changes)
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        fresh = load_config(cfg.data_dir)
        for name in cfg.__dataclass_fields__:
            if name != "data_dir":
                setattr(cfg, name, getattr(fresh, name))
        # [vibe] values the running sessions read (permission mode, folder, model, budgets...): at once
        live = [k.partition(".")[2] for k in changes if k.startswith("vibe.")]
        live = [k for k in live if k in vibemod.VibeSettings.__dataclass_fields__]
        for name in live:
            setattr(vstate["settings"], name, cfg.vibe[name])
        if live:
            broadcast({"type": "vibe_settings", "permission_mode": vstate["settings"].permission_mode,
                       "workdir": vstate["settings"].cwd})
        if "max_parallel" in live:  # raised: tasks that wait may start now
            hub().start_waiting()
        engine_keys = {k.partition(".")[2] for k in changes} & {"ptt_key", "dictate_key", "dictate_raw_key", "shot_key"}
        if engine_keys:  # the talk, dictation and screenshot keys: the new one works at once
            set_keys({name: str(cfg.vibe.get(name) or "") for name in engine_keys})
        if any(k.startswith("hotkeys.") for k in changes):  # the app registers its own keys again
            broadcast({"type": "hotkeys", "keys": settings.hotkeys(cfg)})
        if verbatim_on() != was_verbatim:  # the overlay chip and the tray follow the settings window
            broadcast({"type": "dictate_verbatim", "on": verbatim_on()})
        if done_max() != was_done_max:  # the overlay's Vibe board follows at once
            broadcast({"type": "vibe_overlay", "done_max": done_max()})
        if "languages" in changes:  # speech recognition picks among the new ones at once; SenseVoice at a restart
            from ..languages import asr

            inner = getattr(state.get("engine"), "loaded", None)  # one that rests is loaded with the new ones
            if inner is not None and hasattr(inner, "languages"):
                inner.languages = asr(cfg)
        if look(cfg) != was_look:  # the overlay's look: it follows at once
            broadcast({"type": "overlay_look", **look(cfg)})
        if announce_on() != was_announce:  # the "播报" switch: the voice, the overlay button and the tray follow
            talk.set_announce(announce_on())
            broadcast({"type": "vibe_announce", "on": announce_on()})
        return {"saved": True, "restart": restart, "values": settings.values(cfg)}

    @app.get("/foreground")
    async def foreground_get(request: Request):
        """Is one of the user's programs in front ([overlay] click_through_apps)? The app asks about
        every second and lets clicks pass through the overlay while one is (airvibe.foreground)."""
        check(request.headers.get("x-airvibe-token"))
        from .. import foreground

        return foreground.state(cfg)

    @app.get("/foreground/windows")
    async def foreground_windows(request: Request):
        """The programs with a visible window now (name and one window title), for the settings window's picker of
        programs that switch click-through on. Read only; nothing is kept or sent to them."""
        check(request.headers.get("x-airvibe-token"))
        from .. import foreground

        return {"windows": await asyncio.to_thread(foreground.windows)}

    def verbatim_on() -> bool:
        """"原样输入": dictation types exactly what was heard (no polish, no rewrite); settings.json, default off."""
        return bool(cfg.vibe.get("dictate_verbatim", False))

    def announce_on() -> bool:
        """"播报": AirVibe reads out digests and what chats wait on; settings.json, default off."""
        return bool(cfg.vibe.get("announce", False))

    def set_announce(on: bool) -> None:
        """The "播报" switch from the overlay, the tray or by voice: kept in settings.json, applied at once."""
        from .. import settings

        settings.save(cfg.data_dir, {"vibe.announce": on})
        cfg.vibe = {**cfg.vibe, "announce": on}
        talk.set_announce(on)
        broadcast({"type": "vibe_announce", "on": on})

    def done_max() -> int:
        from ..vibe import overlay_done_max

        return overlay_done_max(cfg.vibe)

    @app.get("/vibe/overlay")
    async def overlay_get(request: Request):
        """The overlay's own settings: how many finished rows its Vibe board lists ([vibe] overlay_done_max)."""
        check(request.headers.get("x-airvibe-token"))
        return {"done_max": done_max()}

    @app.get("/overlay/look")
    async def overlay_look_get(request: Request):
        """How the overlay looks: background opacity, text size, when it folds (airvibe.overlay_look)."""
        check(request.headers.get("x-airvibe-token"))
        from ..overlay_look import look

        return look(cfg)

    @app.get("/vibe/verbatim")
    async def verbatim_get(request: Request):
        check(request.headers.get("x-airvibe-token"))
        return {"on": verbatim_on()}

    @app.post("/vibe/verbatim")
    async def verbatim_set(request: Request):
        """{"on": true | false}: the "原样输入" switch of the overlay, the console and the tray; kept in
        settings.json (same as the settings window), so it survives a restart. Applies to the next dictation."""
        check(request.headers.get("x-airvibe-token"))
        on = (await request.json()).get("on")
        if not isinstance(on, bool):
            raise HTTPException(400, "on must be true or false")
        from .. import settings

        settings.save(cfg.data_dir, {"vibe.dictate_verbatim": on})
        cfg.vibe = {**cfg.vibe, "dictate_verbatim": on}
        broadcast({"type": "dictate_verbatim", "on": on})
        return {"on": on}

    @app.get("/vibe/announce")
    async def announce_get(request: Request):
        check(request.headers.get("x-airvibe-token"))
        return {"on": announce_on()}

    @app.post("/vibe/announce")
    async def announce_set(request: Request):
        """{"on": true | false}: the "播报" switch of the overlay and the tray (also "播报开" / "播报关" by voice and
        the settings window). Off: nothing AirVibe says on its own is read, and what is being read stops."""
        check(request.headers.get("x-airvibe-token"))
        on = (await request.json()).get("on")
        if not isinstance(on, bool):
            raise HTTPException(400, "on must be true or false")
        set_announce(on)
        return {"on": on}

    @app.get("/quiet")
    async def quiet_get(request: Request):
        """Quiet hours: the rule ([vibe] quiet_hours, quiet_start, quiet_end), whether it holds now, the
        override and when it ends, and when the next window starts or ends (epoch seconds; the tray looks again)."""
        check(request.headers.get("x-airvibe-token"))
        return quiet_hours.snapshot()

    @app.post("/quiet/override")
    async def quiet_override(request: Request):
        """{"on": true | false}: sound on until the end of this night's quiet window (the settings window, the
        tray), or quiet again. 409 when there is no quiet window now."""
        check(request.headers.get("x-airvibe-token"))
        on = (await request.json()).get("on")
        if not isinstance(on, bool):
            raise HTTPException(400, "on must be true or false")
        if not quiet_hours.override(on):
            raise HTTPException(409, "not in quiet hours now")
        return quiet_hours.snapshot()

    @app.post("/vibe/sound/test")
    async def sound_test(request: Request):
        """The settings window's 试听: {"kind": "announce" | "reply" | "ask" | "all"} plays that kind of sound once at the
        volumes set now, on AirVibe's voice queue after a line being read (``waits``); "all": each of them in turn.
        ``silent`` says why nothing is heard: "mute", "master", "own" (that volume is 0) or "all" (each of them is). 400
        when the ask sound's file cannot be used, 409 when nothing may play now."""
        check(request.headers.get("x-airvibe-token"))
        from ..chime import samples
        from ..talk import VOLUMES

        body = await request.json()
        kind = body.get("kind") if isinstance(body, dict) else None
        if kind != "all" and kind not in VOLUMES:
            raise HTTPException(400, f"kind must be all, {', '.join(VOLUMES)}")
        kinds = list(VOLUMES) if kind == "all" else [kind]
        heard = [k for k in kinds if not volumes.silent(k)]
        if not heard:
            why = volumes.silent(kinds[0])
            return {"ok": True, "silent": "all" if kind == "all" and why == "own" else why, "waits": False}
        try:
            ask = await asyncio.to_thread(samples, ask_sound_setting(), TALK_RATE) if "ask" in heard else None
        except ValueError as e:
            raise HTTPException(400, str(e)) from e
        waits = talk.active
        if not all(talk.preview(k, ask if k == "ask" else None) for k in heard):
            raise HTTPException(409, "no sound now")
        return {"ok": True, "silent": "", "waits": waits}

    async def watch_stt_load() -> None:
        """The overlay says the speech model is loading until it is ready (on a CPU the first load takes up to a
        minute, and a command said meanwhile waits for it): ``stt_loading`` on, then off (also when it failed;
        preflight says why). An overlay that connects meanwhile is told on connecting. A model nobody asked for
        (``preload_stt`` off) is not loaded by looking."""
        eng = state["engine"]
        if eng is None or eng.ready or not eng.started or state.get("stt_loading"):
            return
        state["stt_loading"] = True
        broadcast({"type": "stt_loading", "on": True})
        try:
            await asyncio.to_thread(eng.get)
        except Exception as e:  # noqa: BLE001 - preflight says it to the user
            log.info("speech model not loaded: %s", e)
        state["stt_loading"] = False
        broadcast({"type": "stt_loading", "on": False})

    async def run_preflight() -> None:
        """Check, once, what would get in the way (mic, disk, speech model, model access) and tell the overlay."""
        from .. import preflight

        problems = await asyncio.to_thread(preflight.run, cfg, state["engine"])
        broadcast({"type": "preflight", "problems": problems})

    @app.websocket("/ws")
    async def ws(websocket: WebSocket):
        if not secrets.compare_digest(websocket.query_params.get("token", ""), token):
            await websocket.close(code=4401)
            return
        await websocket.accept()
        if "preflight" not in state and os.environ.get("AIRVIBE_NO_PREFLIGHT") != "1":
            state["preflight"] = asyncio.ensure_future(run_preflight())
            state["stt_watch"] = asyncio.ensure_future(watch_stt_load())
            state["advice"] = asyncio.ensure_future(first_start_advice())
        vstate["loop"] = asyncio.get_running_loop()  # macOS: typed text goes to the app from other threads
        hub().start_watch()  # with Orca: chats and bots that wait for the user are read out (orca_voice)
        if os.environ.get("AIRVIBE_NO_KEYHOOK") != "1":
            start_key_hook()
            start_shot_hook()
            start_dictate_hook()
        try:  # the console asks for more history than the overlay
            replay = max(0, min(2000, int(websocket.query_params.get("replay", 500))))
        except ValueError:
            replay = 500
        for ev in state["history"][-replay:] if replay else []:  # catch up a late or reconnecting overlay
            await websocket.send_text(json.dumps(ev, ensure_ascii=False))
        # what waits on the user now: replaces what an overlay kept from before (an engine restart)
        await websocket.send_text(json.dumps(hub().waiting.snapshot(), ensure_ascii=False))
        state["clients"].add(websocket)
        if state.get("stt_loading"):
            await websocket.send_text(json.dumps({"type": "stt_loading", "on": True}))
        try:
            while True:
                await websocket.receive_text()  # the overlay sends nothing the engine needs here
        except WebSocketDisconnect:
            pass
        finally:
            state["clients"].discard(websocket)

    # ---- vibe coding mode ------------------------------------------------------------------
    from .. import vibe as vibemod
    from ..vibe_hub import VibeHub

    vstate: dict = {"ptt": None, "settings": vibemod.load_settings(cfg.data_dir, cfg.vibe)}

    # ---- memory: the speech engine switched to a smaller one; the reason the engine was picked ----
    from .. import memguard, models

    def memory_notice(code: str, params: dict) -> None:
        """From the engine's loader or STT thread: one notice in the UI language, kept for a late overlay."""
        ev = {"type": "vibe_talk_notice", "code": f"memory_{code}",
              "text": memguard.notice(code, models.ui_lang(cfg.ui_lang), **params)}
        loop = vstate.get("loop")
        if loop is not None and loop.is_running():
            loop.call_soon_threadsafe(broadcast, ev)
        else:
            state["history"].append(ev)

    memguard.listen(memory_notice)

    def engine_advice(lang: str = "") -> dict:
        from ..languages import UI_LANGS, chosen

        out = models.advise(chosen(cfg), lang if lang in UI_LANGS else models.ui_lang(cfg.ui_lang), models.detect_gpu())
        out["configured"] = cfg.stt.engine
        # the first-start notice (the overlay asks for it in its own language, ``?lang=``)
        mine = next((e for e in out["engines"] if e["engine"] == cfg.stt.engine), None)
        out["notice"] = out["reason"]["text"] + (
            f" ({mine['name']}: {mine['warn']['text']})" if mine and mine["status"] != "recommended" and mine.get("warn") else "")
        return out

    @app.get("/settings/engine-advice")
    async def get_engine_advice(request: Request, lang: str = ""):
        """For the settings window: the engine recommended for this computer and the user's languages, the
        sentence saying why, and each engine's status here (recommended / ok / too_heavy / not_installed).
        ``lang`` (zh, zh-Hant, ja, en): the words in that language; ``notice``: the first-start sentence."""
        check(request.headers.get("x-airvibe-token"))
        return await asyncio.to_thread(engine_advice, lang)

    async def first_start_advice() -> None:
        """Once per data folder: why this speech engine (and what is wrong with the configured one, if anything)."""
        mark = cfg.data_dir / "engine-advice-shown"
        if mark.exists():
            return
        try:
            a = await asyncio.to_thread(engine_advice)
            broadcast({"type": "vibe_talk_notice", "code": "engine_advice", "text": a["notice"]})
            mark.write_text("the first-start notice on the speech engine was shown\n", encoding="utf-8")
        except Exception:
            log.warning("engine advice failed", exc_info=True)
    from ..notify import Notifier

    notifier = Notifier.from_config(cfg.vibe)  # [vibe] notify_cmd: a phone message when work ends while you are away
    from ..dictate import type_text as type_here

    def type_text(text: str) -> bool:
        """Type into the focused window: the engine itself on Windows; on macOS the app pastes it (Cmd+V
        under the Accessibility permission the app has), so the text goes to the app's overlay as ``type_text``."""
        loop = vstate.get("loop")
        if sys.platform != "darwin" or loop is None or not state["clients"]:
            return type_here(text)
        loop.call_soon_threadsafe(broadcast, {"type": "type_text", "text": text})
        return True
    from ..vibe_history import SessionLog, open_resume

    session_log = SessionLog(cfg.data_dir / "vibe_sessions.json")  # every vibe session, to continue it later

    def hub_emit(ev: dict) -> None:
        session_log.note(ev)
        broadcast(ev)

    from ..chime import AskSound
    from ..talk import RATE as TALK_RATE
    from ..talk import QuietHours, Talk, TalkSettings, Volumes

    def ask_sound_setting() -> str:
        """[vibe] ask_sound as it is now (the settings window changes it at once)."""
        return str(cfg.vibe.get("ask_sound") or "")

    # conversation mode (airvibe.talk): replies read aloud, then listening
    # it is also AirVibe's one voice: the "播报" lines queue on it, never two at once; silent in quiet hours
    quiet_hours = QuietHours(lambda: cfg.vibe)
    volumes = Volumes(lambda: cfg.vibe)  # the master volume, "mute all" and one volume per kind of sound
    talk = Talk(TalkSettings.from_config(cfg.vibe), broadcast, lang=cfg.ui_lang,
                in_call=lambda: state["session"] is not None,
                announce=announce_on(), chime=AskSound(ask_sound_setting, TALK_RATE), quiet=quiet_hours.active,
                volume=volumes)
    vstate["hub"] = VibeHub(vstate["settings"], hub_emit, lang=cfg.ui_lang, notify=notifier if notifier.enabled else None,
                            typer=type_text, undo_dir=cfg.data_dir / "undo", state_path=cfg.data_dir / "vibe_state.json",
                            talk=talk)
    talk.send = vstate["hub"].command  # what the user answers goes through the same routing, word for word
    vstate["hub"].on_announce = set_announce  # "播报开" / "播报关" said: kept and shown like the button
    app.state.vibe = vstate  # for tests and benches (bench/announce_e2e.py): the hub and its voice (hub.talk)
    vstate["hub"].done_default = done_max  # "显示 10 条已完成" says what it goes back to
    vibe_stt = vstate["stt"] = vibemod.VibeStt.from_config(cfg.vibe)  # its keys follow the settings window (set_keys)
    vstate["hub"].loose_type = lambda: not vibe_stt.dictate_key  # saying "输入…" is the only way to dictate then
    from ..vocab import Vocabulary, with_learned

    # words learned from the user's own corrections of dictated text (airvibe.vocab)
    vocab = Vocabulary(Path(vibe_stt.vocab_file) if vibe_stt.vocab_file else cfg.data_dir / "vocabulary.json",
                       repeat=vibe_stt.dictate_learn_repeat)

    def stt_now() -> vibemod.VibeStt:
        return with_learned(vibe_stt, vocab)

    def hear_sync(eng, audio) -> str:
        """Transcribe one command or dictation (blocking); empty if it is a known STT hallucination."""
        from ..stt.hallucination import is_hallucination

        r = vibemod.transcribe_command(eng, audio, stt_now(), cfg.data_dir)
        if not r.text.strip() or is_hallucination(r.text, r.no_speech_prob, r.confidence):
            return ""
        return r.text

    async def hear(audio, min_s: float) -> str:
        """Transcribe one command; empty if it is too short or a known STT hallucination."""
        if audio.size < 16000 * min_s:
            return ""
        broadcast({"type": "vibe_state", "state": "transcribing"})
        eng = await asyncio.to_thread(engine)
        return await asyncio.to_thread(hear_sync, eng, audio)

    def hub():
        return vstate["hub"]

    class MicListener:
        """Conversation mode's ears: after a reply is read, the mic listens for the answer (airvibe.talk.Listener)."""

        def __init__(self) -> None:
            self.ptt = None
            self._cancelled = False  # cancel() came before hear() opened the mic
            self._expire: float | None = None

        async def hear(self, timeout_s, on_speech=None) -> str:
            if self._cancelled:
                self._cancelled = False
                return ""
            if vstate.get("continuous"):  # the always-on mic listens already: take the answer without the wake word
                vstate["last_cmd"] = time.monotonic()
                broadcast({"type": "vibe_state", "state": "awake"})
                return ""
            ptt = self.ptt = vstate["ptt"] = vibemod.PushToTalk(vstate["settings"])
            ptt.on_speech = wake_on_speech(on_speech)
            ptt.wait_for_speech = True
            if timeout_s is not None:
                ptt.expire_in(timeout_s)
            broadcast({"type": "vibe_state", "state": "listening"})
            try:
                audio = await asyncio.to_thread(ptt.record)
            finally:
                self.ptt = None
            text = "" if ptt.discarded else await hear(audio, 0.3)
            if not text and not ptt.discarded:  # nothing said: close the mic quietly
                broadcast({"type": "vibe_state", "state": hub().status.get(hub().current, {}).get("state", "idle")})
            return text

        def expire_in(self, seconds: float) -> None:
            if self.ptt is not None:
                self.ptt.expire_in(seconds)

        def cancel(self) -> None:
            ptt = self.ptt
            if ptt is None:  # hear() has not opened the mic yet
                self._cancelled = True
                return
            ptt.discarded = True
            ptt.stop()

    talk.listener = MicListener()

    @app.get("/vibe/talk")
    async def talk_get(request: Request):
        """Conversation mode: on or off, and what it is doing (idle, speaking, listening)."""
        check(request.headers.get("x-airvibe-token"))
        return talk.snapshot()

    @app.post("/vibe/talk")
    async def talk_set(request: Request):
        """Switch conversation mode (the overlay's button); not saved: [vibe] talk is the state at start."""
        check(request.headers.get("x-airvibe-token"))
        talk.set(bool((await request.json()).get("on")))
        return talk.snapshot()

    @app.post("/vibe/talk/stop")
    async def talk_stop(request: Request):
        """Barge-in from the overlay's stop button: the voice stops at once and nothing is listened for."""
        check(request.headers.get("x-airvibe-token"))
        talk.stop("button")
        return talk.snapshot()

    @app.get("/vibe/settings")
    async def vibe_get(request: Request):
        check(request.headers.get("x-airvibe-token"))
        from dataclasses import asdict

        return {**asdict(vstate["settings"]), "modes": list(vibemod.PERMISSION_MODES)}

    @app.post("/vibe/settings")
    async def vibe_set(request: Request):
        check(request.headers.get("x-airvibe-token"))
        body = await request.json()
        s = vstate["settings"]
        if "permission_mode" in body and body["permission_mode"] not in vibemod.PERMISSION_MODES:
            raise HTTPException(400, "unknown permission mode")
        if body.get("workdir") and not Path(body["workdir"]).is_dir():
            raise HTTPException(400, "workdir does not exist")
        if body.get("workdir") and vibemod.unsafe_workdir(str(body["workdir"])):
            raise HTTPException(400, "workdir is the app's own install folder or a system folder")
        for k, v in body.items():
            if k in vibemod.VibeSettings.__dataclass_fields__:
                setattr(s, k, v)
        vibemod.save_settings(cfg.data_dir, s)
        broadcast({"type": "vibe_settings", "permission_mode": s.permission_mode, "workdir": s.cwd})
        return {"ok": True}

    @app.post("/vibe/send")
    async def vibe_send(request: Request):
        check(request.headers.get("x-airvibe-token"))
        body = await request.json()
        if body.get("agent"):
            hub().select(int(body["agent"]))
        n = await hub().command(body.get("text", ""))
        return {"ok": True, "agent": n}

    @app.post("/vibe/select")
    async def vibe_select(request: Request):
        check(request.headers.get("x-airvibe-token"))
        hub().select(int((await request.json()).get("agent", 1)))
        return {"ok": True}

    def begin_talk(until_stopped: bool = False) -> None:
        talk.stop("key")  # barge-in: the talk key always silences a reply being read
        ptt = vstate["ptt"] = vibemod.PushToTalk(vstate["settings"], until_stopped=until_stopped)
        wake_engine()

        async def run():
            broadcast({"type": "vibe_state", "state": "listening"})
            try:
                audio = await asyncio.to_thread(ptt.record)
                text = "" if ptt.discarded else await hear(audio, 0.3)
            except Exception as e:  # noqa: BLE001 - no microphone, a missing model: say so, never hang
                voice_failed(e)
                return
            if not text:
                if not ptt.discarded and not audio.size:
                    nothing_heard(ptt.listened_s)
                broadcast({"type": "vibe_state", "state": "idle"})
                return
            await hub().command(text)

        vstate["listen_task"] = asyncio.ensure_future(run())

    def nothing_heard(seconds: float) -> None:
        """The talk or dictation key was held a while and the VAD heard no speech: say so instead of going back to
        idle without a word (the first words after an install were lost this way)."""
        if seconds >= vibemod.NOTHING_HEARD_MIN_S:
            broadcast({"type": "vibe_error", "code": "no_speech",
                       "error": vibemod.nothing_heard_text(models.ui_lang(cfg.ui_lang), seconds)})

    def voice_failed(e: BaseException) -> None:
        """Recording or transcription failed (no microphone, a speech model missing or broken): one error in the
        UI language with what to do, and the overlay back to idle instead of listening or transcribing forever."""
        log.warning("voice input failed: %r", e)
        broadcast({"type": "vibe_error", "code": "voice_failed",
                   "error": vibemod.voice_failed_text(models.ui_lang(cfg.ui_lang), e)})
        broadcast({"type": "vibe_state", "state": hub().status.get(hub().current, {}).get("state", "idle")})

    async def guarded_voice(coro) -> None:
        try:
            await coro
        except Exception as e:  # noqa: BLE001
            voice_failed(e)

    def end_talk(discard: bool = False) -> None:
        ptt = vstate.get("ptt")
        if ptt and ptt.active:
            ptt.discarded = discard
            ptt.stop()

    @app.post("/vibe/listen")
    async def vibe_listen(request: Request):
        """Toggle push-to-talk: the first request starts listening, the next one (or silence) stops it."""
        check(request.headers.get("x-airvibe-token"))
        if vstate["ptt"] and vstate["ptt"].active:
            vstate["ptt"].stop()
            return {"listening": False}
        begin_talk()
        return {"listening": True}

    @app.post("/keys")
    async def keys_event(request: Request):
        """macOS: a key the app saw, {"name": "alt_r", "down": true}; the engine's hold rule decides."""
        check(request.headers.get("x-airvibe-token"))
        from ..keys import app_event

        body = await request.json()
        app_event(str(body.get("name") or "")[:20], bool(body.get("down")))
        return {"ok": True}

    @app.post("/vibe/active")
    async def vibe_active(request: Request):
        """The overlay is in vibe mode (the hold-to-talk key works only then)."""
        check(request.headers.get("x-airvibe-token"))
        vstate["active"] = bool((await request.json()).get("on"))
        return {"active": vstate["active"]}

    def start_key_hook() -> None:
        """Hold the talk key (right Shift) alone to talk, release to send; only in vibe mode, not with the
        mic always on."""
        if not vibe_stt.ptt_key or "keyhook" in vstate:
            return
        from ..keys import HoldKey

        loop = asyncio.get_running_loop()

        def usable() -> bool:
            return vstate.get("active", False) and not vstate.get("continuous")

        def on_start() -> None:
            loop.call_soon_threadsafe(lambda: begin_talk(until_stopped=True) if usable() else None)

        def on_stop(discard: bool) -> None:
            loop.call_soon_threadsafe(end_talk, discard)

        hook = HoldKey(on_start, on_stop, key=vibe_stt.ptt_key, hold_s=vibe_stt.ptt_hold_s)
        if hook.start():
            vstate["keyhook"] = hook

    def dictation_router():
        if "dictate_router" not in vstate:
            vstate["dictate_router"] = router_factory() if router_factory else None
        return vstate["dictate_router"]

    def correction_watcher():
        if "dictate_watch" not in vstate:
            from ..dictation import CorrectionWatcher

            vstate["dictate_watch"] = CorrectionWatcher(vocab, broadcast, delay_s=vibe_stt.dictate_learn_after_s)
        return vstate["dictate_watch"]

    def arm_escape(callback):
        """Escape cancels a dictation from the release until it is typed (airvibe.dictation); watched only meanwhile."""
        if os.environ.get("AIRVIBE_NO_KEYHOOK") == "1":
            return None
        from ..keys import TapKey

        tap = TapKey(callback, key="esc")
        return tap.stop if tap.start() else None

    def polish_failed(why: str) -> None:
        """The model that cleans up dictation failed (a wrong key, no network): the raw text was typed. Said once
        per run of the engine, so a broken key does not cover every dictation with the same error."""
        if vstate.get("polish_warned"):
            return
        vstate["polish_warned"] = True
        broadcast({"type": "vibe_error", "code": "polish_failed",
                   "error": vibemod.polish_failed_text(models.ui_lang(cfg.ui_lang), why)})

    def begin_dictate(raw: bool = False) -> None:
        """Dictation key held: record until it is released, then type what was said into the focused window
        (airvibe.dictation): partial text while talking, cleaned up by the fast model with the text around the
        cursor (unless ``raw``, "原样输入" or polish is off), or a rewrite of the selected text."""
        if vstate.get("dictate") and vstate["dictate"].active:
            return
        talk.stop("key")  # barge-in: the dictation key silences a reply being read too
        from ..dictation import Dictation

        ptt = vstate["dictate"] = vibemod.PushToTalk(vstate["settings"], until_stopped=True)
        wake_engine()
        stt = stt_now()
        d = Dictation(stt=stt, ptt=ptt, emit=broadcast, get_engine=engine, transcribe=hear_sync,
                      router_get=dictation_router, raw=raw or verbatim_on(), typer=type_text, arm_cancel=arm_escape,
                      watcher=correction_watcher() if stt.dictate_learn else None, data_dir=cfg.data_dir,
                      idle_state=lambda: hub().status.get(hub().current, {}).get("state", "idle"),
                      on_polish_fail=polish_failed, on_nothing_heard=nothing_heard)
        vstate["dictate_task"] = asyncio.ensure_future(guarded_voice(d.run()))

    app.state.begin_dictate = begin_dictate  # for tests: what a press of the dictation key starts

    @app.get("/vibe/vocab")
    async def vocab_get(request: Request):
        """Words learned from the user's corrections of dictated text, and the ones proposed so far."""
        check(request.headers.get("x-airvibe-token"))
        return vocab.snapshot()

    @app.post("/vibe/vocab")
    async def vocab_set(request: Request):
        """{"action": "keep" | "dismiss", "key": ...}: keep a proposed pair, or drop a proposed or learned one."""
        check(request.headers.get("x-airvibe-token"))
        body = await request.json()
        action, key = body.get("action"), str(body.get("key", ""))
        if action not in ("keep", "dismiss"):
            raise HTTPException(400, "action must be keep or dismiss")
        ok = vocab.keep(key) if action == "keep" else vocab.dismiss(key)
        if not ok:
            raise HTTPException(404, "no such word pair")
        broadcast({"type": "vocab_changed", **vocab.snapshot()})
        return {"ok": True}

    def end_dictate(discard: bool = False) -> None:
        ptt = vstate.get("dictate")
        if ptt and ptt.active:
            ptt.discarded = discard
            ptt.stop()

    def start_dictate_hook() -> None:
        """Hold the dictation key alone and talk: the words are typed where the cursor is, in any window
        (not only in vibe mode)."""
        if not vibe_stt.dictate_key or "dictatehook" in vstate:
            return
        from ..keys import HoldKey

        loop = asyncio.get_running_loop()
        hook = HoldKey(lambda: loop.call_soon_threadsafe(begin_dictate),
                       lambda discard: loop.call_soon_threadsafe(end_dictate, discard),
                       key=vibe_stt.dictate_key, hold_s=vibe_stt.ptt_hold_s)
        if hook.start():
            vstate["dictatehook"] = hook
        if vibe_stt.dictate_raw_key:  # a second key that types exactly what was heard, no polish
            raw_hook = HoldKey(lambda: loop.call_soon_threadsafe(begin_dictate, True),
                               lambda discard: loop.call_soon_threadsafe(end_dictate, discard),
                               key=vibe_stt.dictate_raw_key, hold_s=vibe_stt.ptt_hold_s)
            if raw_hook.start():
                vstate["dictaterawhook"] = raw_hook

    async def take_shot(target: str = "vibe") -> dict:
        """A screenshot the user asked for (the overlay's camera button, the screenshot key). ``vibe``: the screen
        under the mouse; it waits for the next command and goes with it. The overlay is told how it went
        (``shot_taken``: ``n`` is which one this is, or ``ok`` false and why), so every press is answered."""
        from .. import screen

        jpeg = await asyncio.to_thread(screen.grab_active_screen)
        if jpeg:
            hub().add_shot(jpeg)
            ev = {"type": "shot_taken", "ok": True, "target": "vibe", "n": len(hub().shots)}
        else:
            ev = {"type": "shot_taken", "ok": False, "target": "vibe", "error": "screenshot failed"}
        broadcast(ev)
        return ev

    def start_shot_hook() -> None:
        """The screenshot key ([vibe] shot_key): in vibe mode the screen under the mouse waits for the next
        command, spoken or typed, and goes with it."""
        if not vibe_stt.shot_key or "shothook" in vstate:
            return
        from ..keys import TapKey

        loop = asyncio.get_running_loop()

        def on_tap() -> None:
            if vstate.get("active", False):
                loop.call_soon_threadsafe(lambda: asyncio.ensure_future(take_shot()))

        hook = TapKey(on_tap, key=vibe_stt.shot_key)
        if hook.start():
            vstate["shothook"] = hook

    def set_keys(keys: dict) -> None:
        """The settings window changed a key of [vibe] (talk, dictation, screenshot): every hook is made again, so
        the new key works at once and the old one is let go ("" = no hook for it)."""
        for name, key in keys.items():
            setattr(vibe_stt, name, key)
        for hook in ("keyhook", "dictatehook", "dictaterawhook", "shothook"):
            old = vstate.pop(hook, None)
            if old:
                old.stop()
        if os.environ.get("AIRVIBE_NO_KEYHOOK") != "1":
            start_key_hook()
            start_shot_hook()
            start_dictate_hook()

    @app.post("/screen/shot")
    async def screen_shot(request: Request):
        """The overlay's camera button: a screenshot to go with the next command."""
        check(request.headers.get("x-airvibe-token"))
        return await take_shot()

    @app.post("/screen/region")
    async def screen_region(request: Request):
        """A rectangle the user dragged (physical pixels): it waits for the next command."""
        check(request.headers.get("x-airvibe-token"))
        body = await request.json()
        from ..screen import grab_region

        jpeg = await asyncio.to_thread(grab_region, body.get("left", 0), body.get("top", 0),
                                       body.get("width", 0), body.get("height", 0))
        if not jpeg:
            raise HTTPException(400, "nothing captured")
        hub().add_shot(jpeg)
        return {"target": "vibe", "count": len(hub().shots)}

    @app.post("/vibe/shot")
    async def vibe_shot(request: Request):
        """Take a screenshot now (same as the screenshot key) to go with the next command."""
        check(request.headers.get("x-airvibe-token"))
        await take_shot()
        return {"count": len(hub().shots)}  # the overlay hears how it went (shot_taken)

    @app.post("/vibe/shots/clear")
    async def vibe_shots_clear(request: Request):
        """Drop the screenshots waiting for the next command."""
        check(request.headers.get("x-airvibe-token"))
        hub().clear_shots()
        return {"count": 0}

    @app.post("/vibe/continuous")
    async def vibe_continuous(request: Request):
        """Always-on mic: every utterance (ended by a pause) is sent as a command until turned off."""
        check(request.headers.get("x-airvibe-token"))
        body = await request.json()
        on = bool(body.get("on"))
        if not on:
            vstate["continuous"] = False
            if vstate["ptt"]:
                vstate["ptt"].stop()
            broadcast({"type": "vibe_continuous", "on": False})
            broadcast({"type": "vibe_state", "state": "idle"})
            return {"on": False}
        if vstate.get("continuous"):
            return {"on": True}
        vstate["continuous"] = True
        broadcast({"type": "vibe_continuous", "on": True})

        def awake() -> bool:
            return time.monotonic() - vstate.get("last_cmd", -1e9) < vibe_stt.wake_window_s

        def back_to_waiting(stamp: float) -> None:
            # nothing said within the window after waking: show "waiting for the wake word" again
            if vstate.get("continuous") and vstate.get("last_cmd") == stamp and not hub().busy:
                broadcast({"type": "vibe_state", "state": "listening"})

        async def loop():
            while vstate.get("continuous"):
                ptt = vstate["ptt"] = vibemod.PushToTalk(vstate["settings"])
                # speaking over a reply being read stops it (talk_barge_voice)
                ptt.on_speech = wake_on_speech(talk.voice_barge if talk.settings.talk_barge_voice else None)
                broadcast({"type": "vibe_state", "state": "awake" if awake() else "listening"})
                since = time.monotonic()
                try:
                    audio = await asyncio.to_thread(ptt.record)
                    if not vstate.get("continuous"):
                        break
                    text = await hear(audio, 0.6)
                except Exception as e:  # noqa: BLE001 - the microphone or the model failed: stop listening, say why
                    vstate["continuous"] = False
                    broadcast({"type": "vibe_continuous", "on": False})
                    voice_failed(e)
                    break
                if text and not talk.settings.talk_barge_voice and talk.heard_itself(since):
                    broadcast({"type": "vibe_ignored", "text": text[:120]})  # AirVibe's own voice, not the user
                    continue
                cmd = wake_gate(text, vibe_stt.wake_words, recent=awake(), known=hub().known) if text else None
                if text and cmd is None:  # heard, but not addressed to us (talking to someone else)
                    broadcast({"type": "vibe_ignored", "text": text[:120]})
                if cmd == "":  # only the wake word: listen for the command for wake_window_s
                    stamp = vstate["last_cmd"] = time.monotonic()
                    broadcast({"type": "vibe_state", "state": "awake"})
                    asyncio.get_running_loop().call_later(vibe_stt.wake_window_s, back_to_waiting, stamp)
                elif cmd:
                    vstate["last_cmd"] = time.monotonic()
                    await hub().command(cmd)
                elif not hub().busy:
                    broadcast({"type": "vibe_state", "state": "awake" if awake() else "listening"})

        vstate["continuous_task"] = asyncio.ensure_future(loop())
        return {"on": True}

    def live_session_ids() -> set[str]:
        return {a.session_id for a in hub().agents.values()
                if a.session_id and a._proc is not None and a._proc.returncode is None}

    @app.get("/vibe/diff")
    async def vibe_diff(request: Request, agent: int):
        """What a parallel session changed in its own git worktree (files, patch), against the main branch."""
        check(request.headers.get("x-airvibe-token"))
        wt = hub().status.get(agent, {}).get("worktree")
        if not wt:
            raise HTTPException(404, "this session has no worktree")
        from ..worktrees import diff

        return await asyncio.to_thread(diff, vstate["settings"].cwd, wt)

    @app.post("/vibe/merge")
    async def vibe_merge(request: Request):
        """Merge a parallel session's worktree into the main checkout (refused when that has uncommitted work;
        a conflict is aborted)."""
        check(request.headers.get("x-airvibe-token"))
        body = await request.json()
        n = int(body.get("agent", 0))
        wt = hub().status.get(n, {}).get("worktree")
        if not wt:
            raise HTTPException(404, "this session has no worktree")
        if hub().agents.get(n) and hub().agents[n].busy:
            raise HTTPException(409, "the session is still working")
        from ..worktrees import merge

        out = await asyncio.to_thread(merge, vstate["settings"].cwd, wt, str(body.get("message", ""))[:200])
        broadcast({"type": "vibe_merged", "agent": n, **out})
        return out

    @app.get("/vibe/summary")
    async def vibe_summary(request: Request):
        """Each session's state in a few lines of text, for a remote channel (a phone chat bot)."""
        check(request.headers.get("x-airvibe-token"))
        return {"text": hub().summary()}

    @app.get("/vibe/history")
    async def vibe_history(request: Request):
        """Every vibe session AirVibe started (newest activity first), to reopen in a terminal."""
        check(request.headers.get("x-airvibe-token"))
        return {"sessions": await asyncio.to_thread(session_log.listing, live_session_ids())}

    @app.post("/vibe/resume")
    async def vibe_resume(request: Request):
        """Continue a past vibe session in a terminal (claude --resume), not one AirVibe still has open."""
        check(request.headers.get("x-airvibe-token"))
        sid = str((await request.json()).get("id", ""))
        rec = next((r for r in await asyncio.to_thread(session_log.listing, live_session_ids()) if r["id"] == sid), None)
        if not rec or not rec["exists"]:
            raise HTTPException(404, "no such session")
        if rec["live"]:
            raise HTTPException(409, "AirVibe still has this session open: close it first (放弃当前会话)")
        await asyncio.to_thread(open_resume, sid, rec["cwd"])
        return {"ok": True, "cwd": rec["cwd"]}

    @app.post("/vibe/reset")
    async def vibe_reset(request: Request):
        """Close one session ({"agent": n}) or all of them."""
        check(request.headers.get("x-airvibe-token"))
        body = await request.json() if await request.body() else {}
        await hub().reset(int(body["agent"]) if body.get("agent") is not None else None)  # 0 = the orchestrator
        broadcast({"type": "vibe_state", "state": "idle"})
        return {"ok": True}


    app.state.airvibe = state
    return app
