import time
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from mss import mss

from app.capture.frame import Frame
from app.capture.monitor import MonitorManager


class ScreenCapture:
    def __init__(
        self, logger=None, capture_max_side=1280, metrics=None, monitor_index=None
    ):
        self.capture_max_side = capture_max_side
        self.metrics = metrics
        self.sct = mss()
        self.monitor_manager = MonitorManager()
        self.monitor = self.monitor_manager.get_monitor(monitor_index)
        # Accept passed logger or create module-level fallback
        if logger is not None:
            self.logger = logger
        else:
            from app.logger.logger import Logger

            self.logger = Logger("app.capture.capture")

    def print_monitor_info(self):
        print("\nPrimary Monitor")
        print("-" * 30)
        print(f"Left   : {self.monitor['left']}")
        print(f"Top    : {self.monitor['top']}")
        print(f"Width  : {self.monitor['width']}")
        print(f"Height : {self.monitor['height']}")
        print()

    def capture_once(self, save_debug_image: bool = False) -> Frame:
        """
        Capture a single frame from the primary monitor.

        Args:
            save_debug_image: Save the captured frame as an image.

        Returns:
            Frame object containing the captured image.
        """

        start = time.perf_counter()

        self.logger.debug("Starting capture operation", method="capture_once")

        # Capture screen
        screenshot = self.sct.grab(self.monitor)

        # Convert to NumPy array
        image = np.array(screenshot)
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
        Save a captured frame for debugging.
        """

        output_dir = Path("output/captures")
        output_dir.mkdir(parents=True, exist_ok=True)

        filename = datetime.now().strftime("%Y%m%d_%H%M%S.png")

        output_file = output_dir / filename

        cv2.imwrite(
            str(output_file),
            cv2.cvtColor(image, cv2.COLOR_BGRA2BGR),
        )

        print(f"Debug image saved: {output_file}")
