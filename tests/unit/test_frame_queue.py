"""Unit tests for the drop-oldest latest-frame slot (SS-010 T2)."""

import numpy as np

from app.capture.frame import Frame
from app.capture.frame_queue import LatestFrameSlot


def _frame(tag):
    return Frame(image=np.zeros((2, 2, 4), np.uint8), width=2, height=2, timestamp=tag)


def test_put_twice_drops_oldest():
    slot = LatestFrameSlot()
    assert slot.put(_frame(1.0)) is False
    assert slot.put(_frame(2.0)) is True
    assert slot.drop_count == 1
    assert slot.get(timeout=0.1).timestamp == 2.0


def test_get_timeout_returns_none():
    slot = LatestFrameSlot()
    assert slot.get(timeout=0.1) is None


def test_drop_count_counts_replacements():
    slot = LatestFrameSlot()
    for i in range(5):
        slot.put(_frame(float(i)))
    assert slot.drop_count == 4
