"""Speech model choice from the GPU and the languages; nvidia-smi parsing; the PyTorch wheel per driver."""

import logging
import subprocess

import pytest

from kanpe import models
from kanpe.models import Gpu, detect_gpu, recommend

MIXED = ["zh", "ja", "en"]


def rec(gpu, languages=MIXED, ram=32.0, cpus=8, platform="win32"):
    return recommend(gpu, languages, platform, cpus, ram)


def test_recommendation_by_gpu_memory_and_languages():
    big, small, tiny = Gpu("RTX 4070", 12, "560", "12.6"), Gpu("RTX 3050", 4, "550", "12.4"), Gpu("MX", 2, "", "")
    assert (rec(big).engine, rec(big).model, rec(big).tier) == ("qwen3_asr_gpu", "Qwen/Qwen3-ASR-1.7B", "gpu")
    assert (rec(small).model, rec(small).tier) == ("Qwen/Qwen3-ASR-0.6B", "gpu-small")
    # no GPU that fits: Fun-ASR-Nano as ONNX on a CPU with 8 threads or more, SenseVoice on a smaller one
    assert rec(tiny, cpus=8).engine == "funasr_nano" and rec(None, cpus=16).engine == "funasr_nano"
    assert rec(None, cpus=4).engine == "sense_voice" and rec(None, cpus=4).tier == "cpu"
    assert (rec(big, ["en"]).engine, rec(big, ["en"]).model) == ("whisper", "large-v3-turbo")
    assert rec(None, ["en"], cpus=4).engine == "sense_voice"  # on a CPU: faster than Whisper, no less accurate
    # one language: Japanese gets Fun-ASR-Nano where it fits, Chinese stays on Qwen3-ASR
    assert (rec(big, ["ja"]).engine, rec(big, ["ja"]).model) == ("funasr_nano_gpu", "FunAudioLLM/Fun-ASR-Nano-2512")
    assert rec(small, ["ja"]).model == "Qwen/Qwen3-ASR-0.6B" and rec(big, ["zh"]).model == "Qwen/Qwen3-ASR-1.7B"
    # a Mac has no CUDA whatever nvidia-smi says; Linux with an NVIDIA GPU is like Windows
    assert rec(big, platform="darwin").engine == "funasr_nano"
    assert rec(big, platform="linux").engine == "qwen3_asr_gpu"
    assert all(rec(g, lang).why for g in (big, small, tiny, None) for lang in models.LANGUAGES)


def test_the_common_languages_list_decides_one_language_or_switching():
    big = Gpu("RTX 4070", 12, "560", "12.6")
    assert models.language_list("mixed") == ["zh", "ja", "en"] and models.language_list("ja,en") == ["ja", "en"]
    assert models.language_list(["en", "zh-Hant"]) == ["zh-Hant", "en"]
    assert rec(big, ["ja", "en"]).engine == "qwen3_asr_gpu"  # two languages: speech that switches language
    assert rec(big, ["zh", "zh-Hant"]).model == "Qwen/Qwen3-ASR-1.7B"  # both are Chinese to a speech engine
    assert rec(big, ["en"]).engine == "whisper" and rec(big, ["ja"]).engine == "funasr_nano_gpu"
    assert rec(big, ["es"]).engine == "qwen3_asr_gpu"  # Qwen3-ASR knows every listed language
    # on the CPU, a language the light models do not know gets Whisper small
    assert (rec(None, ["es", "en"]).engine, rec(None, ["es", "en"]).model) == ("whisper", "small")
    assert rec(None, ["ko"], cpus=16).engine == "sense_voice"  # Fun-ASR-Nano knows no Korean


def test_tiers_by_ram_and_gpu_memory():
    """An ordinary laptop: 8 GB without a GPU, 16 GB with a 4-6 GB GPU; and below the minimum."""
    laptop_gpu, big = Gpu("RTX 4050 Laptop", 6, "", ""), Gpu("RTX 4070", 12, "", "")
    eight = rec(None, ram=7.7, cpus=4)
    assert (eight.tier, eight.engine) == ("cpu-8gb", "sense_voice") and "7.7 GB of RAM" in eight.why
    assert rec(None, ["ja"], ram=7.7, cpus=8).engine == "sense_voice"  # the light one, whatever the threads
    assert rec(None, ["es"], ram=7.7).model == "small"  # a language SenseVoice does not know: Whisper small
    assert rec(big, ram=7.7).tier == "cpu-8gb"  # PyTorch does not fit next to Windows and a chat app
    sixteen = rec(laptop_gpu, ram=15.7)
    assert sixteen.tier == "gpu-small" and sixteen.engine in ("qwen3_asr_gpu", "whisper")
    assert models.memguard.need(sixteen.engine, sixteen.model).vram_gb + models.memguard.GPU_MARGIN_GB <= 6
    assert rec(big, ram=15.7).tier == "gpu" and rec(big, ram=15.7).model == "Qwen/Qwen3-ASR-1.7B"
    # Qwen3-ASR-1.7B peaked at 4.97 GB of RAM (bench/footprint.py, RTX 5070 Ti): 10 GB of RAM is too little for it
    ten = rec(big, ram=10.0)
    assert ten.engine != "qwen3_asr_gpu" and ten.reason["extra"] == "x_gpu_ram"
    assert "about 11 GB of RAM" in ten.why and rec(big, ram=11.5).model == "Qwen/Qwen3-ASR-1.7B"
    four = rec(None, ram=3.8)
    assert four.tier == "unsupported" and not four.supported and "not supported" in four.why
    assert models.min_ram_gb() < 7.4  # every "8 GB" laptop is supported
    assert rec(None, ram=models.min_ram_gb()).supported
    # an "8 GB" laptop whose integrated GPU takes 2 GB reads 5.9 GB: the smallest engine, a warning
    tight = rec(None, ram=5.9)
    assert (tight.supported, tight.tier, tight.engine) == (True, "cpu-8gb", "sense_voice")
    assert "RAM is tight" in tight.why and str(models.min_ram_gb()) in tight.why
    assert "内存比较紧" in models.reason_text(tight.reason, "zh")
    assert not rec(None, ram=5.4).supported and "at least 5.5 GB" in rec(None, ram=5.4).why


def test_the_reason_is_one_sentence_in_each_ui_language():
    c = rec(Gpu("RTX 3050", 4, "", ""), ["zh", "ja"], ram=15.7)
    texts = {lang: models.reason_text(c.reason, lang) for lang in ("en", "zh", "zh-Hant", "ja")}
    assert "RTX 3050" in texts["zh"] and "15.7" in texts["ja"] and "Qwen3-ASR-0.6B" in texts["zh-Hant"]
    assert texts["en"] == c.why and len(set(texts.values())) == 4
    assert "不支持" in models.reason_text(rec(None, ram=3.8).reason, "zh")


def test_advice_marks_every_engine_for_this_computer():
    small = Gpu("RTX 3050", 4, "", "")
    a = models.advise(["zh", "ja"], "zh", small, "win32", 8, 15.7, is_installed=lambda e: e != "funasr_nano")
    by = {e["engine"]: e for e in a["engines"]}
    assert a["recommended"] == "qwen3_asr_gpu" and by["qwen3_asr_gpu"]["status"] == "recommended"
    assert by["funasr_nano_gpu"]["status"] == "too_heavy" and "显存" in by["funasr_nano_gpu"]["warn"]["text"]
    assert by["funasr_nano"]["status"] == "not_installed"
    assert by["sense_voice"]["status"] == "ok" and "更适合" in by["sense_voice"]["warn"]["text"]
    assert a["reason"]["text"].startswith("这台电脑有 15.7 GB 内存")
    eight = models.advise(["ko"], "en", None, "win32", 4, 7.7, is_installed=lambda e: True)
    by = {e["engine"]: e for e in eight["engines"]}
    assert eight["tier"] == "cpu-8gb" and by["qwen3_asr_gpu"]["warn"]["code"] == "needs_gpu"
    assert by["funasr_nano"]["warn"]["code"] == "too_heavy_ram"  # 1.9 GB does not fit next to the chat apps
    korean = {e["engine"]: e for e in models.advise(["ko"], "en", None, "win32", 8, 15.7, lambda e: True)["engines"]}
    assert korean["funasr_nano"]["warn"]["code"] == "langs" and "한국어" in korean["funasr_nano"]["warn"]["text"]


def test_each_choice_names_the_package_extra_it_needs():
    big = Gpu("RTX 4070", 12, "560", "12.6")
    assert [rec(big, lang).extra for lang in (MIXED, ["ja"], ["en"])] == ["qwen", "funasr", "gpu"]
    assert rec(None, cpus=4).extra == "cpu" and rec(None, cpus=8).extra == "cpu"
    assert models.choose("whisper", None, MIXED, "win32", 8, 32.0).extra == "whisper"  # faster-whisper alone
    # a GPU model brings SenseVoice along, the engine the memory guard drops to; a CPU model does not
    assert models.fallback_for(rec(big)).engine == "sense_voice" and models.fallback_for(rec(None)) is None
    assert models.fallback_for(rec(big, ["es"])) is None  # SenseVoice does not know Spanish


def test_the_cpu_models_live_in_folders_under_the_data_directory(tmp_path):
    nano = rec(None, cpus=8)
    assert not models.is_downloaded(nano, tmp_path)
    d = models.local_dir("funasr_nano", tmp_path)
    for f in models.LOCAL["funasr_nano"][1]:
        (d / f).parent.mkdir(parents=True, exist_ok=True)
        (d / f).write_bytes(b"x")
    assert models.is_downloaded(nano, tmp_path) and nano.size_gb == 1.0


def test_torch_wheel_follows_the_driver():
    assert Gpu("", 16, "", "13.4").torch_index == "cu128"
    assert Gpu("", 16, "", "12.8").torch_index == "cu128"
    assert Gpu("", 16, "", "12.6").torch_index == "cu126"
    assert Gpu("", 16, "", "12.2").torch_index == "cu118"


def test_nvidia_smi_old_and_new_headers(monkeypatch):
    monkeypatch.setattr(models.shutil, "which", lambda name: "nvidia-smi")
    for header, cuda in (("| NVIDIA-SMI 616.56   KMD Version: 616.56   CUDA UMD Version: 13.4 |", "13.4"),
                         ("| NVIDIA-SMI 572.16   Driver Version: 572.16   CUDA Version: 12.8 |", "12.8")):
        def run(cmd, header=header, **kw):
            out = "NVIDIA GeForce RTX 5070 Ti, 16303, 616.56, 9617\n" if len(cmd) > 1 else header
            return subprocess.CompletedProcess(cmd, 0, out, "")

        gpu = detect_gpu(run)
        assert gpu.name == "NVIDIA GeForce RTX 5070 Ti" and gpu.vram_gb == 15.9 and gpu.cuda == cuda
        assert gpu.free_gb == 6.5


def test_no_nvidia_smi_means_no_gpu(monkeypatch):
    monkeypatch.setattr(models.shutil, "which", lambda name: None)
    assert detect_gpu() is None


def test_sense_voice_is_found_in_its_folder(tmp_path):
    choice = rec(None, cpus=4)
    assert not models.is_downloaded(choice, tmp_path)
    d = models.sense_voice_dir(tmp_path)
    d.mkdir(parents=True)
    for f in models.SENSE_VOICE_FILES:
        (d / f).write_text("x", encoding="utf-8")
    assert models.is_downloaded(choice, tmp_path)


def test_a_chosen_engine_gets_a_model_that_fits():
    from kanpe.models import choose

    big = Gpu("RTX 4070", 12, "560", "12.6")
    def ch(engine, gpu):
        return choose(engine, gpu, MIXED, "win32", 8, 32.0)

    assert (ch("whisper", big).model, ch("whisper", None).model) == ("large-v3-turbo", "small")
    assert ch("qwen3_asr_gpu", Gpu("RTX 3050", 4, "", "")).model == "Qwen/Qwen3-ASR-0.6B"
    assert ch("sense_voice", big).model == "" and ch("auto", big).engine == "qwen3_asr_gpu"


class FakeHub:
    """snapshot_download into a folder under tmp_path: the first ``fail`` calls raise, local_files_only only
    finds what an earlier call left."""

    def __init__(self, root, files, fail=()):
        self.snap, self.files, self.fail, self.calls = root / "snapshots" / "abc", files, list(fail), []

    def __call__(self, repo, local_files_only=False, **kw):
        self.calls.append("local" if local_files_only else "online")
        if local_files_only:
            if not self.snap.is_dir():
                raise FileNotFoundError(repo)
            return str(self.snap)
        self.snap.mkdir(parents=True, exist_ok=True)
        for i, f in enumerate(self.files):
            if self.fail and i == len(self.files) - 1:  # the last file is lost, as in the race
                raise self.fail.pop(0)
            (self.snap / f).write_bytes(b"x")
        return str(self.snap)


def _privilege_error():
    e = OSError(22, "A required privilege is not held by the client")
    e.winerror = 1314
    return e


def _fake_hub(monkeypatch, tmp_path, fail=()):
    import huggingface_hub
    import huggingface_hub.file_download as fd

    hub = FakeHub(tmp_path / "hub", ["config.json", "chat_template.json", "model.safetensors"], fail)
    checked = []
    monkeypatch.setattr(huggingface_hub, "snapshot_download", hub)
    monkeypatch.setattr(fd, "are_symlinks_supported", lambda d: checked.append((str(d), list(hub.calls))) or False)
    return hub, checked


def test_the_symlink_check_is_made_before_the_download_threads_and_1314_is_retried(monkeypatch, tmp_path):
    hub, checked = _fake_hub(monkeypatch, tmp_path, fail=[_privilege_error()])
    qwen = models.Choice("qwen3_asr_gpu", "Qwen/Qwen3-ASR-1.7B", "", True)
    models.download(qwen, tmp_path)
    # decided on this thread for the folder the threads ask about, before any download started
    assert checked[0][0].endswith("models--Qwen--Qwen3-ASR-1.7B") and checked[0][1] == []
    assert hub.calls[:2] == ["online", "online"]  # the 1314 came through once: one retry
    assert models.is_downloaded(qwen, tmp_path, legacy=False)


def test_a_download_that_stopped_half_way_is_not_downloaded(monkeypatch, tmp_path):
    hub, _ = _fake_hub(monkeypatch, tmp_path, fail=[ConnectionError("reset"), ConnectionError("reset")])
    qwen = models.Choice("qwen3_asr_gpu", "Qwen/Qwen3-ASR-1.7B", "", True)
    try:
        models.download(qwen, tmp_path)
    except ConnectionError:
        pass
    (hub.snap / "model.safetensors").write_bytes(b"x" * 11_000_000)  # big enough for the old test
    assert not models.is_downloaded(qwen, tmp_path)  # recorded as started, never finished
    hub.fail.clear()
    models.download(qwen, tmp_path)  # setup again: it finishes
    assert models.is_downloaded(qwen, tmp_path)
    (hub.snap / "chat_template.json").unlink()  # a file of the listing gone: not downloaded any more
    assert not models.is_downloaded(qwen, tmp_path)


def test_a_model_fetched_before_the_record_counts_except_for_setup(monkeypatch, tmp_path):
    hub, _ = _fake_hub(monkeypatch, tmp_path)
    qwen = models.Choice("qwen3_asr_gpu", "Qwen/Qwen3-ASR-1.7B", "", True)
    assert not models.is_downloaded(qwen, tmp_path)  # nothing in the cache
    hub.snap.mkdir(parents=True)
    (hub.snap / "model.safetensors").write_bytes(b"x" * 11_000_000)
    assert models.is_downloaded(qwen, tmp_path)  # doctor and the memory guard: as before
    assert not models.is_downloaded(qwen, tmp_path, legacy=False)  # setup fetches it again to be sure


def test_a_failed_download_says_two_plain_lines_and_logs_the_traceback(tmp_path):
    try:
        raise _privilege_error()
    except OSError as e:
        lines = models.download_failed(e, tmp_path, "Qwen/Qwen3-ASR-1.7B")
    assert len(lines) == 2 and "run setup again" in lines[1] and "Traceback" not in "".join(lines)
    assert "--china" in lines[1]  # the installers' own mirror switch
    log = (tmp_path / "setup.log").read_text(encoding="utf-8")
    assert "Traceback" in log and "downloading Qwen/Qwen3-ASR-1.7B failed" in log


def test_the_public_build_recommends_one_small_cpu_engine(monkeypatch):
    """AirVibe recommends SenseVoice-Small on every PC that runs it, also with a big GPU (no PyTorch download),
    and says a GPU engine would fit; other languages still get the CPU engine that knows them."""
    monkeypatch.setattr(models, "SMALL_DEFAULT", True)
    big = models.Gpu("NVIDIA GeForce RTX 5070 Ti", 16.0, "580", "12.8")
    c = models.recommend(big, MIXED, "win32", 16, 32.0)
    assert (c.engine, c.gpu, c.extra) == ("sense_voice", False, "cpu")
    assert c.reason["extra"] == "x_small_default" and "PyTorch" in c.why
    c = models.recommend(None, MIXED, "win32", 16, 32.0)  # 16 threads: the private build picks Fun-ASR-Nano here
    assert c.engine == "sense_voice" and "PyTorch" not in c.why
    assert models.recommend(None, ["fr"], "win32", 16, 32.0).engine == "whisper"
    rows = {r["engine"]: r["status"] for r in models.advise(MIXED, "en", big, "win32", 16, 32.0, is_installed=lambda e: True)["engines"]}
    assert rows["sense_voice"] == "recommended" and rows["qwen3_asr_gpu"] != "too_heavy"


# hf-mirror.com passes on Hugging Face's notice about its own download quota; the install keeps it off the console and
# writes one short line to setup.log (cn-laptop test, 2026-12-11)
NOTICE = ("You have used a large amount of egress over the last 30 days. To protect our platform health, once you "
          "reach your account's max quota, your downloads will be throttled or blocked.")


def test_the_quota_notice_is_one_short_line_in_setup_log_and_nothing_on_the_console(tmp_path, caplog):
    hub_http = logging.getLogger("huggingface_hub.utils._http")
    before = list(hub_http.filters)
    hub_http.filters[:] = [f for f in before if not isinstance(f, models._QuotaNotice)]
    try:
        models.quiet_quota_notice(tmp_path / "other")
        models.quiet_quota_notice(tmp_path)  # a second download in the same process: one filter, this folder's log
        assert [type(f) for f in hub_http.filters].count(models._QuotaNotice) == 1
        with caplog.at_level(logging.WARNING):
            hub_http.warning(NOTICE)
            hub_http.warning(NOTICE)
            hub_http.warning("Retrying in 1s [Retry 1/5].")  # other warnings still reach the console
        assert [r.getMessage() for r in caplog.records] == ["Retrying in 1s [Retry 1/5]."]
        lines = (tmp_path / "setup.log").read_text(encoding="utf-8").splitlines()
        assert len(lines) == 1 and "not an error" in lines[0] and len(lines[0]) < 200
    finally:
        hub_http.filters[:] = before


def test_a_missing_cpu_model_is_downloaded_at_start_with_retries(tmp_path, capsys):
    said, waits, tries = [], [], []

    def flaky(choice, data_dir):
        tries.append(choice.engine)
        if len(tries) < 3:
            raise OSError("Connection reset by peer")

    choice = models.Choice("sense_voice", "", "", False)
    got = models.fetch_missing(choice, tmp_path, lambda c, p: said.append((c, p)), fetch=flaky, sleep=waits.append)
    assert got is True and len(tries) == 3 and waits == [5.0, 20.0]
    assert [c for c, _ in said] == ["model_download", "model_retry", "model_retry", "model_ready"]
    assert said[0][1] == {"engine": "SenseVoice-Small (CPU)", "size": "0.24 GB"} and said[2][1]["n"] == 3
    assert "Connection reset by peer" in capsys.readouterr().out  # the engine's log has the reason


def test_a_download_that_keeps_failing_says_so_in_words(tmp_path):
    def down(choice, data_dir):
        raise OSError("Name or service not known")

    with pytest.raises(RuntimeError) as e:
        models.fetch_missing(models.Choice("sense_voice", "", "", False), tmp_path, fetch=down, sleep=lambda s: None)
    assert str(e.value) == "SenseVoice-Small (CPU) could not be downloaded (OSError: Name or service not known)"


def test_a_model_on_disk_or_a_gpu_model_is_not_fetched_at_start(tmp_path):
    d = models.local_dir("sense_voice", tmp_path)
    d.mkdir(parents=True)
    for f in models.SENSE_VOICE_FILES:
        (d / f).write_bytes(b"x")
    never = lambda choice, data_dir: pytest.fail("fetched")
    assert models.fetch_missing(models.Choice("sense_voice", "", "", False), tmp_path, fetch=never) is False
    assert models.fetch_missing(models.Choice("whisper", "small", "", False), tmp_path, fetch=never) is False


def test_the_download_progress_is_told_in_steps(tmp_path, monkeypatch):
    import threading

    sizes = iter([0.05e9, 0.13e9, 0.2e9])  # of 0.24 GB: 20 %, 40 % (54 %), 80 % (83 %)
    monkeypatch.setattr(models, "_folder_bytes", lambda d: next(sizes, 0.2e9))
    said, seen = [], threading.Event()

    def note(code, params):
        said.append((code, params.get("pct")))
        if params.get("pct") == 80:
            seen.set()

    def slow(choice, data_dir):
        assert seen.wait(30)  # the watcher's notices come while the download runs

    models.fetch_missing(models.Choice("sense_voice", "", "", False), tmp_path, note, fetch=slow, every_s=0.01)
    assert [p for c, p in said if c == "model_progress"] == [20, 40, 80]


def test_the_engine_start_fetches_a_missing_cpu_model_before_loading_it(tmp_path, monkeypatch):
    from kanpe import engines, memguard
    from kanpe.config import Config, SttConfig

    order = []
    monkeypatch.setattr(memguard, "_listeners", [])
    monkeypatch.setattr(models, "fetch_missing", lambda choice, data_dir, notify=None: order.append(
        ("fetch", choice.engine, choice.model, data_dir)))
    cfg = Config(data_dir=tmp_path, stt=SttConfig(engine="sense_voice", model=""))
    monkeypatch.setattr(engines, "resolved", lambda cfg: ("sense_voice", ""))

    class Fake:
        name = "sense_voice-cpu"

    engines.build_guarded(cfg, mem=memguard.Memory(16, 9), build=lambda e, m: order.append(("build", e)) or Fake(),
                          download=True)
    assert order == [("fetch", "sense_voice", "", tmp_path), ("build", "sense_voice")]


def test_a_missing_model_file_is_named_in_words(tmp_path):
    from kanpe.stt.sherpa import _find

    with pytest.raises(FileNotFoundError) as e:
        _find(tmp_path, "model.int8.onnx", "model.onnx")
    assert str(e.value).startswith("model.int8.onnx or model.onnx not found in ") and "(" not in str(e.value)
