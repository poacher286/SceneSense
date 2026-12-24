import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from mss import MSS

from app.capture.frame import Frame
from app.capture.monitor import MonitorManager

# Repo root: debug output resolves against the repo, never the CWD (loader convention).
_REPO_ROOT = Path(__file__).resolve().parents[2]


class ScreenCapture:
    def __init__(
        self,
        logger=None,
        capture_max_side=1280,
        metrics=None,
        monitor_index=None,
        backend="mss",
    ):
        self.capture_max_side = capture_max_side
        self.metrics = metrics
        self.sct = MSS()
        self.monitor_manager = MonitorManager()
        self.monitor = self.monitor_manager.get_monitor(monitor_index)
        # Accept passed logger or create module-level fallback
        if logger is not None:
            self.logger = logger
        else:
            from app.logger.logger import Logger

            self.logger = Logger("app.capture.capture")

        self._dxcam = None
        self._dxcam_none_count = 0
        if backend == "dxcam":
            self._init_dxcam(monitor_index)

    def _init_dxcam(self, monitor_index) -> None:
        """Opt-in dxcam (DXGI) backend; any failure warns and keeps mss for
        the run (FR7). The dxcam import is function-level only (FR11: it
        enumerates DXGI adapters and mutates logging config at import)."""
        if monitor_index is not None:
            self.logger.warning(
                "dxcam captures the primary monitor only; monitor_index requires mss"
                " — using mss (monitor_index=%r)",
                monitor_index,
            )
            return
        try:
            import dxcam

            # sct is constructed above, before dxcam.create: both request the
            # same process DPI awareness, so mss-first keeps the monitor dict
            # and the dxcam region in one coordinate space.
            m = self.monitor
            self._dxcam = dxcam.create(
                region=(
                    m["left"],
                    m["top"],
                    m["left"] + m["width"],
                    m["top"] + m["height"],
                ),
                output_color="BGRA",
            )
        except Exception as e:  # noqa: BLE001 — spec FR7: any import/create failure falls back to mss, never aborts boot
            self.logger.warning(
                "Capture backend dxcam unavailable (%s: %s) — using mss for this run",
                type(e).__name__,
                e,
            )
            self._dxcam = None
            return
        if self._dxcam is None:
            # A create() that returns None is a creation failure too (DEV-10
            # ruling): never log "dxcam active" while mss actually serves.
            self.logger.warning(
                "Capture backend dxcam unavailable (create() returned None)"
                " — using mss for this run"
            )
            return
        self.logger.info(
            "Capture backend: dxcam (DXGI, primary monitor)", method="capture"
        )

    def _grab_image(self) -> np.ndarray:
        """Grab one frame as a 4-channel BGRA NumPy array (both backends)."""
        if self._dxcam is not None:
            try:
                image = self._dxcam.grab(new_frame_only=False)
            except Exception as e:  # noqa: BLE001 — spec FR7: catch scope pinned to the grab() call only; any raise latches to mss
                # Latch: one ERROR, then mss serves the rest of the run (FR7).
                self.logger.error(
                    "dxcam grab failed (%s) — falling back to mss for this run", e
                )
                self._dxcam = None
            else:
                if image is not None:
                    self._dxcam_none_count = 0
                    return image
                # None is legitimate right after boot (one-shot grab returns
                # the cached frame or None before the first success) — grace
                # ticks serve mss; more than 3 consecutive latch (FR7).
                self._dxcam_none_count += 1
                if self._dxcam_none_count > 3:
                    self.logger.error(
                        "dxcam returned None %d times consecutively — falling back"
                        " to mss for this run",
                        self._dxcam_none_count,
                    )
                    self._dxcam = None
                else:
                    self.logger.debug(
                        "dxcam returned None (%d/3) — using mss for this tick",
                        self._dxcam_none_count,
                    )
        return np.array(self.sct.grab(self.monitor))

    def print_monitor_info(self):
        print("\nConfigured Monitor")
        print("-" * 30)
        print(f"Left   : {self.monitor['left']}")
        print(f"Top    : {self.monitor['top']}")
        print(f"Width  : {self.monitor['width']}")
        print(f"Height : {self.monitor['height']}")
        print()

    def capture_once(self, save_debug_image: bool = False) -> Frame:
        """
        Capture a single frame from the configured monitor (monitor_index;
        primary by default).

        Args:
            save_debug_image: Save the captured frame as an image.

        Returns:
            Frame object containing the captured image.
        """

        start = time.perf_counter()

        self.logger.debug("Starting capture operation", method="capture_once")

        # Capture screen (dxcam if latched-active, mss otherwise)
        image = self._grab_image()
        if self.metrics is not None:
            self.metrics.record_capture((time.perf_counter() - start) * 1000)

        # Resize at capture: downstream stages (AI at <=512, future UI) should
        # not carry 4K arrays. Never upscale a smaller source.
        max_side = max(image.shape[0], image.shape[1])
        if max_side > self.capture_max_side:
            resize_start = time.perf_counter()
            scale = self.capture_max_side / max_side
            image = cv2.resize(
                image,
                (round(image.shape[1] * scale), round(image.shape[0] * scale)),
                interpolation=cv2.INTER_AREA,
            )
            if self.metrics is not None:
                self.metrics.record_resize((time.perf_counter() - resize_start) * 1000)

        # Save debug image only if requested
        if save_debug_image:
            self._save_debug_image(image)

        elapsed = (time.perf_counter() - start) * 1000
        # SS-010 T4: per-frame line at DEBUG; the periodic metrics line at
        # INFO carries the aggregate (one JSON line per frame was ~40/s).
        self.logger.debug(
            "Frame captured successfully",
            duration_ms=round(elapsed, 2),
            width=image.shape[1],
            height=image.shape[0],
            method="capture_once",
        )

        return Frame(
            image=image,
            width=image.shape[1],
            height=image.shape[0],
            timestamp=time.time(),
        )

    def _save_debug_image(self, image: np.ndarray) -> None:
        """
        Save a captured frame for debugging (repo-root output/, gitignored).
        """

        output_dir = _REPO_ROOT / "output" / "captures"
        output_dir.mkdir(parents=True, exist_ok=True)

        # Scan T3-9: second-resolution filenames overwrote each other at 10 fps.
        filename = datetime.now().strftime("%Y%m%d_%H%M%S_%f.png")

        output_file = output_dir / filename

        saved = cv2.imwrite(
            str(output_file),
            cv2.cvtColor(image, cv2.COLOR_BGRA2BGR),
        )

        print(f"Debug image {'saved' if saved else 'FAILED to save'}: {output_file}")
