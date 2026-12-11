import pytest


@pytest.fixture(autouse=True)
def _no_global_keyboard_hook(monkeypatch):
    """Tests must never install a real system-wide keyboard hook."""
    monkeypatch.setenv("KANPE_NO_KEYHOOK", "1")
    monkeypatch.setenv("KANPE_NO_PREFLIGHT", "1")  # it probes real audio devices and the claude CLI


class _SilentSink:
    def write(self, block):
        pass

    def close(self, drop):
        pass


@pytest.fixture(autouse=True)
def _no_real_speakers(monkeypatch):
    """Tests must never play through the real speakers: an engine made by a test has the ask sound on."""
    from kanpe import talk

    monkeypatch.setattr(talk, "SpeakerSink", _SilentSink)


@pytest.fixture(autouse=True)
def _no_real_documents(monkeypatch, tmp_path_factory):
    """The agent's folder when none is chosen is made under Documents (kanpe.vibe.default_workdir): never the real
    one in tests."""
    from kanpe import vibe

    docs = tmp_path_factory.getbasetemp() / "documents"
    monkeypatch.setattr(vibe, "_documents", lambda: docs)


@pytest.fixture(autouse=True)
def _gpu_recommendation(monkeypatch):
    """Tests check the recommendation by the GPU in both builds; the public build's one small default
    has its own tests that turn it on."""
    from kanpe import models

    monkeypatch.setattr(models, "SMALL_DEFAULT", False)


@pytest.fixture(autouse=True)
def _no_quiet_hours(monkeypatch):
    """Quiet hours are on by default in this build: off in tests, so a test run at night still hears its
    voice; their own tests turn them on."""
    from kanpe import talk

    monkeypatch.setattr(talk, "QUIET_ON", False)
