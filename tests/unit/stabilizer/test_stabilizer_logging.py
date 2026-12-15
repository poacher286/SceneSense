"""Unit tests for SceneStabilizer logger injection (SS-005 T6/D4)."""

from app.stabilizer.scene_stabilizer import SceneStabilizer


class _Recorder:
    def __init__(self):
        self.debug_calls = []
        self.info_calls = []
        self.warning_calls = []

    def debug(self, message, *args, **extra):
        self.debug_calls.append((message, args))

    def info(self, message, *args, **extra):
        self.info_calls.append((message, args))

    def warning(self, message, *args, **extra):
        self.warning_calls.append((message, args))


class _StubBus:
    @staticmethod
    def subscribe(event_name, callback):
        pass


CONFIG = {"buffer_size": 3, "scene_enter_threshold": 0.35, "scene_exit_threshold": 0.20}


def test_injected_logger_receives_init_message():
    recorder = _Recorder()
    SceneStabilizer(event_bus=_StubBus(), config=CONFIG, logger=recorder)
    assert any("initialized" in msg for msg, _ in recorder.info_calls)


def test_injected_logger_receives_warning():
    recorder = _Recorder()
    stabilizer = SceneStabilizer(event_bus=_StubBus(), config=CONFIG, logger=recorder)
    stabilizer.process(None)
    assert any("Skipping invalid scores" in msg for msg, _ in recorder.warning_calls)


def test_construction_without_logger_works():
    stabilizer = SceneStabilizer(event_bus=_StubBus(), config=CONFIG)
    assert stabilizer.logger is not None
