import threading
import time

from app.ai.ai_engine import AIEngine
from app.capture.capture import ScreenCapture
from app.capture.frame_queue import LatestFrameSlot
from app.capture.metrics import CaptureMetrics
from app.device.protocol import FIRMWARE_MAX_DURATION_S
from app.device.serial_controller import SerialController
from app.events.event_bus import EventBus
from app.logger.crash_reporter import crash_dir, get_crash_reporter
from app.logger.logger import Logger, setup_file_logging
from config.loader import ConfigLoader


class Bootstrap:
    def __init__(self, log_level: str | None = None):
        self.log_level = log_level
        self.logger = None
        self.config = None
        self.event_bus = None

        self.ai = None
        self.capture = None
        self.device = None
        self.crash_reporter = None
        self.stabilizer = None  # SceneStabilizer instance (optional module)
        self.decision = None  # DecisionEngine instance (SS-007)
        self.sem = None  # ScentExperienceManager instance (#135, Phase A)
        self._stop_event = None
        self._capture_thread = None
        self._ai_thread = None
        self._frame_slot = None
        # Created in __init__ (not start()): initialize_capture() hands it to
        # ScreenCapture before the thread block runs.
        self._metrics = CaptureMetrics()
        self._metrics_interval = 5.0
        self._last_metrics_emit = 0.0

    def start(self):

        print("=" * 60)
        print("SceneSense Starting...")
        print("=" * 60)

        self.load_configuration()  # Load config first so log level can be read from it

        self.initialize_logger(
            self.log_level
        )  # Now initialize logger with config-level or CLI arg
        self.logger.info(
            "Configuration loaded"
        )  # D3: log after logger exists (was in load_configuration)
        self._warn_device_bound_config()

        self.initialize_event_bus()
        self.initialize_crash_reporter()  # Initialize crash reporter after logger

        self.initialize_ai()
        self.initialize_stabilizer()  # After AI, before capture diagnostics
        self.initialize_decision_engine()  # SS-007: after stabilizer
        # DEV-6: SEM subscribes after the decision engine and before any
        # thread starts, so the engine's nested ScentTriggered publish
        # reaches SEM before SEM's own StableSceneDetectedEvent handler.
        self.initialize_sem()

        self.initialize_capture()

        self.run_capture_diagnostics()

        self.initialize_device()

        self._stop_event = threading.Event()
        self._frame_slot = LatestFrameSlot()
        # perf_counter, not monotonic: _capture_loop compares perf_counter();
        # on Windows the two clocks have different epochs and the first metrics
        # line fires at boot instead of after one interval (#69).
        self._last_metrics_emit = time.perf_counter()
        # Window starts at the loop, not __init__: startup time (config load,
        # AI model init) would otherwise deflate the first metrics line's fps.
        self._metrics.reset_window()
        self._capture_thread = threading.Thread(
            target=self._capture_loop, name="capture", daemon=True
        )
        self._ai_thread = threading.Thread(target=self._ai_loop, name="ai", daemon=True)
        self._capture_thread.start()
        self._ai_thread.start()

        degraded = []
        if self.stabilizer is None:
            degraded.append("stabilizer")
        if self.decision is None:
            degraded.append("decision engine")
        if self.sem is None:
            degraded.append("sem")
        if degraded:
            print(
                f"\nSceneSense is ready (DEGRADED: {', '.join(degraded)} unavailable).\n"
            )
        else:
            print("\nSceneSense is ready.\n")

    def initialize_logger(self, log_level: str | None = None):

        # Map config level string to logging module constant
        import logging

        level_map = {
            "DEBUG": logging.DEBUG,
            "INFO": logging.INFO,
            "WARNING": logging.WARNING,
            "ERROR": logging.ERROR,
            "CRITICAL": logging.CRITICAL,
        }

        # Determine log level: CLI arg > config file > default config value > default INFO
        if log_level:
            effective_level = log_level
        elif self.config and "logging_config" in self.config:
            effective_level = self.config["logging_config"].get("level", "INFO")
        else:
            effective_level = "INFO"

        level_num = level_map.get(effective_level.upper(), logging.INFO)

        # file_output routes the single shared file handler; every logger's
        # records reach it by propagation, so exactly one handler owns app.log
        log_dir = self.config.get("logging_config", {}).get(
            "file_output", "logs/scenesense"
        )
        self.logger = Logger(level=level_num)
        setup_file_logging(log_dir)

        self.logger.info("Logger initialized with level: %s", effective_level)

    def load_configuration(self):

        self.config = ConfigLoader().load()

    def _warn_device_bound_config(self):
        """Warn when configured durations exceed what the firmware accepts.

        The loader cannot know the device bound (layering: config imports
        nothing from app/); an over-cap duration would otherwise mean no
        scent fires while boot looks healthy."""
        decision = self.config["decision"]  # load() validated the shape
        offenders = []
        default_duration = decision["default_duration"]
        if default_duration > FIRMWARE_MAX_DURATION_S:
            offenders.append(f"decision.default_duration={default_duration}")
        for scene, entry in decision["scene_mappings"].items():
            duration = entry.get("duration")  # optional; falls back to the default
            if duration is not None and duration > FIRMWARE_MAX_DURATION_S:
                offenders.append(f"decision.scene_mappings.{scene}.duration={duration}")
        if offenders:
            self.logger.warning(
                "configured duration(s) above the firmware cap "
                "(MAX_DURATION_S=%d): the device nacks invalid_duration and "
                "scents using these durations will never fire — %s",
                FIRMWARE_MAX_DURATION_S,
                ", ".join(offenders),
            )

    def initialize_event_bus(self):

        self.event_bus = EventBus(logger=self.logger)

        # Placeholder subscriber: v1 has no SceneChangedEvent consumer yet;
        # without it every transition logs a "No subscribers" warning (SS-007 D11).
        # Remove when SceneChangedEvent gets a real consumer (UI, #28).
        try:
            self.event_bus.subscribe("SceneChangedEvent", lambda data: None)
            self.logger.debug("Subscribed to SceneChangedEvent placeholder")
        except Exception as e:  # noqa: BLE001 — boot net: one subscriber failure must not abort startup
            self.logger.error(f"Failed to subscribe SceneChangedEvent placeholder: {e}")

        self.logger.info(
            "Event Bus initialized with %d subscribers",
            sum(m.subscribers_count for m in self.event_bus.metrics.values()),
        )

    def initialize_crash_reporter(self):
        """Initialize crash reporter for unhandled exceptions."""

        try:
            # Wire crash reporter into modules
            self.crash_reporter = get_crash_reporter(logger=self.logger)

            # Ensure crash directory exists (created lazily when needed);
            # same repo-root seam the CrashReporter writes through.
            import os

            try:
                os.makedirs(crash_dir(), exist_ok=True)
                self.logger.debug(f"Crash reports directory ready: {crash_dir()}")
            except PermissionError as e:
                self.logger.error(f"Cannot create crash reports directory: {e}")

            self.logger.info("Crash Reporter initialized")

        except Exception as e:  # noqa: BLE001 — boot net: crash-reporter wiring must not abort startup
            self.logger.error(f"Failed to initialize crash reporter: {e}")

    def initialize_ai(self):
        # D6: the label vocabulary IS the scene_mappings keys — adding a mapping
        # makes the label recognizable with no code change.
        ai_config = {
            "ai_model": self.config.get("ai_model"),
            "scene_labels": sorted(self.config["decision"]["scene_mappings"].keys()),
            # load() guarantees the key (D-010/#79)
            "sink_labels": self.config["sink_labels"],
        }
        self.ai = AIEngine(self.event_bus, config=ai_config, logger=self.logger)

        self.logger.info("AI Engine initialized")

    def initialize_stabilizer(self):
        """Initialize scene stabilizer after AI engine."""
        try:
            from app.stabilizer.scene_stabilizer import SceneStabilizer

            # DEFAULT_CONFIG already merges every stabilizer key in
            # (ConfigLoader.load validates before we get here); re-declaring
            # them here would be a second source of truth that could never contribute.
            stabilizer_config = self.config.get("stabilizer", {})

            # Subscribe unconditionally so degraded boots (stabilizer=None)
            # ignore scene events instead of spamming "no subscribers" warnings.
            self.event_bus.subscribe("SceneDetectedEvent", self._handle_scene_detected)

            self.stabilizer = SceneStabilizer(
                event_bus=self.event_bus,
                logger=self.logger,
                config=stabilizer_config,
            )

            # D5: the bus subscriber IS the logging callback; passing
            # on_stable_change too would double-log every stable scene.
            self.event_bus.subscribe("StableSceneDetectedEvent", self._log_stable_scene)

            self.logger.info("Scene Stabilizer initialized")

        except ImportError as e:
            self.logger.error(f"Could not import SceneStabilizer: {e}")
            self.stabilizer = None
        except Exception:
            self.logger.exception("Failed to initialize stabilizer")
            self.stabilizer = None

    def _handle_scene_detected(self, data: dict) -> None:
        """Feed raw AI detections into the stabilizer (no-op when degraded)."""
        scores = data.get("scores")
        if scores and self.stabilizer is not None:
            self.stabilizer.process(scores)

    def _log_stable_scene(self, data: dict) -> None:
        scene = data.get("scene")
        if scene is None:
            self.logger.info("Scene set emptied (menu/loading frame)")
            return
        # SS-012: drift rides the same event type as set-change; mark it so the
        # operator-facing log distinguishes a bounded re-announcement.
        kind = "Dominance drift" if data.get("dominance_shift") else "Stable scene"
        self.logger.info(
            f"{kind}: {scene} (confidence={data.get('confidence', 0.0):.2f}, "
            f"entered={data.get('entered') or []}, exited={data.get('exited') or []})"
        )

    def initialize_decision_engine(self):
        """Initialize decision engine after stabilizer (SS-007 FR7)."""
        try:
            from app.decision.decision_engine import DecisionEngine

            # Subscribe unconditionally so degraded boots (decision=None)
            # ignore stable scene events instead of spamming "no subscribers"
            # warnings (same rationale as the SceneDetectedEvent subscription
            # in initialize_stabilizer).
            self.event_bus.subscribe(
                "StableSceneDetectedEvent", self._handle_stable_scene
            )

            self.decision = DecisionEngine(
                event_bus=self.event_bus,
                logger=self.logger,
                config=self.config.get("decision", {}),
            )

            self.logger.info("Decision engine initialized")

        except ImportError as e:
            self.logger.error(f"Could not import DecisionEngine: {e}")
            self.decision = None
        except Exception:
            self.logger.exception("Failed to initialize decision engine")
            self.decision = None

    def _handle_stable_scene(self, data: dict) -> None:
        """Route stable scenes to the decision engine (no-op when degraded)."""
        if self.decision is not None:
            self.decision.on_stable_scene(data)

    def initialize_sem(self):
        """Initialize the Scent Experience Manager after the decision engine
        (#135). SEM subscribes to its events in its own constructor — even
        when disabled (DEV-7/QA-7) — so no placeholder subscription is
        needed here."""
        try:
            from app.sem.scent_experience_manager import ScentExperienceManager

            self.sem = ScentExperienceManager(
                event_bus=self.event_bus,
                logger=self.logger,
                config=self.config.get("scent_experience", {}),
            )
            self.sem.start()

            self.logger.info("Scent Experience Manager initialized")

        except ImportError as e:
            self.logger.error(f"Could not import ScentExperienceManager: {e}")
            self.sem = None
        except Exception:
            self.logger.exception("Failed to initialize scent experience manager")
            self.sem = None

    def initialize_capture(self):

        # capture_max_side, monitor_index and capture_backend reach
        # ScreenCapture only through here (SS-010, issue #28; #74).
        self.capture = ScreenCapture(
            logger=self.logger,
            capture_max_side=self.config.get("capture_max_side", 1280),
            metrics=self._metrics,
            monitor_index=self.config.get("monitor_index"),
            backend=self.config.get("capture_backend", "mss"),
        )

        self.logger.info("Screen Capture initialized")

    def initialize_device(self):

        self.device = SerialController(
            self.event_bus, config=self.config, logger=self.logger
        )
        self.device.start()

        self.logger.info("Device Controller initialized")

    def run_capture_diagnostics(self):

        self.logger.info("Running screen capture diagnostics...")

        self.capture.print_monitor_info()

        # Time the capture operation using logger's timing context
        try:
            with self.logger.timeit("capture_once_diagnostics"):
                frame = self.capture.capture_once(save_debug_image=False)

            self.logger.info(
                f"Captured frame: {frame.width}x{frame.height}", method="capture_once"
            )
        except Exception as e:
            # Report crash if capture fails
            try:
                self.crash_reporter.report_exception(e)
            except Exception as crash_error:  # noqa: BLE001 — a failed crash report must not mask the original exception (re-raised below)
                self.logger.error(f"Crash report generation failed: {crash_error}")

            raise

        self.logger.info("Screen capture diagnostics completed.")

    def _capture_loop(self) -> None:
        """Grab + resize at capture_fps into the drop-oldest slot (SS-010)."""
        interval = 1.0 / max(1, self.config.get("capture_fps", 10))
        deadline = time.perf_counter() + interval
        # Tier 2 anti-spam: a sustained capture failure (monitor gone, backend
        # dead) would log at capture rate; log once per failure episode and
        # re-arm on the next successful grab.
        failure_logged = False
        while not self._stop_event.is_set():
            try:
                frame = self.capture.capture_once()
                failure_logged = False
                # stop landing mid-grab can still stray; stop-aware put keeps
                # a stopped pipeline from feeding the AI thread (SS-005 I-1).
                if (
                    frame is not None
                    and not self._stop_event.is_set()
                    and self._frame_slot.put(frame)
                ):
                    self._metrics.record_drop()
            except Exception:
                if not failure_logged:
                    failure_logged = True
                    self.logger.exception("Pipeline iteration failed")
            self._metrics.record_loop()
            now = time.perf_counter()
            if now - self._last_metrics_emit >= self._metrics_interval:
                self._log_metrics()
                self._last_metrics_emit = now
            if now < deadline:
                self._stop_event.wait(deadline - now)
            else:
                # overrun during work: skip missed deadlines (never replay
                # them as a burst) and sleep the interval too, so a saturated
                # capture never spins with zero pause between iterations.
                self._stop_event.wait(interval)
            deadline = time.perf_counter() + interval

    def _ai_loop(self) -> None:
        """Consume the newest frame; stale ones are dropped by the slot."""
        while not self._stop_event.is_set():
            frame = self._frame_slot.get(timeout=0.25)
            if frame is None:
                continue
            inference_start = time.perf_counter()
            try:
                self.ai.on_frame_captured(frame)
            except Exception:
                self.logger.exception("AI iteration failed")
            self._metrics.record_inference(
                (time.perf_counter() - inference_start) * 1000
            )

    def _log_metrics(self) -> None:
        s = self._metrics.summary()
        self.logger.info(
            "Capture metrics: fps=%.1f capture p50=%.1fms max=%.1fms "
            "resize p50=%.1fms max=%.1fms inference p50=%.1fms max=%.1fms drops=%d",
            s["fps"],
            s["capture_ms_p50"],
            s["capture_ms_max"],
            s["resize_ms_p50"],
            s["resize_ms_max"],
            s["inference_ms_p50"],
            s["inference_ms_max"],
            s["drops"],
        )
        # Reset so the next line describes only the new interval ("one line
        # every 5 s" = per-window fps/drops/p50, not a run average).
        self._metrics.reset_window()

    def run_forever(self) -> None:
        if self._stop_event is None:
            raise RuntimeError("start() has not been called")
        # Sliced so Ctrl+C is deliverable: Windows raises KeyboardInterrupt
        # only at bytecode boundaries; an untimed wait() would swallow it.
        while not self._stop_event.wait(0.2):
            pass

    def stop(self) -> None:
        """Signal the pipeline thread to stop and wait for it (idempotent)."""
        if self._stop_event is not None:
            self._stop_event.set()
        for thread in (self._capture_thread, self._ai_thread):
            if thread is not None:
                thread.join(timeout=5.0)
        # After the pipeline threads: no producer emits commands mid-teardown.
        # SEM stops before the device: its handlers must not react to
        # port-thread outcomes landing during controller teardown (DEV-8).
        if self.sem is not None:
            self.sem.stop()
        if self.device is not None:
            self.device.stop()
