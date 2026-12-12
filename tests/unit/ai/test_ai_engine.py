"""SS-009 engine core: constructor contract, vocabulary derivation, preprocessing."""

import numpy as np
import pytest

from app.ai.ai_engine import PROMPT_TEMPLATE, AIEngine


def test_unsupported_ai_model_rejected():
    with pytest.raises(ValueError, match="ai_model"):
        AIEngine(None, config={"ai_model": "onnx", "scene_labels": ["Forest"]})


def test_clip_config_accepted():
    ai = AIEngine(None, config={"ai_model": "clip", "scene_labels": ["Forest", "Ocean"]})
    assert ai.scene_labels == ["Forest", "Ocean"]
    assert ai._prompts == [PROMPT_TEMPLATE.format("Forest"), PROMPT_TEMPLATE.format("Ocean")]


def test_3channel_frame_passes_through():
    img = np.zeros((2, 3, 3), dtype=np.uint8)
    img[0, 0] = (10, 20, 30)
    assert AIEngine(None)._preprocess(img)[0, 0].tolist() == [10, 20, 30]


def test_bgra_to_rgb_known_array():
    img = np.zeros((2, 3, 4), dtype=np.uint8)
    img[:, :, 0], img[:, :, 1], img[:, :, 2], img[:, :, 3] = 11, 22, 33, 44  # B G R A
    out = AIEngine(None)._preprocess(img)
    assert out.shape == (2, 3, 3)
    np.testing.assert_array_equal(out, img[:, :, [2, 1, 0]])  # RGB order, alpha dropped


def test_downscale_only_above_512():
    small = np.zeros((4, 4, 4), dtype=np.uint8)
    assert AIEngine(None)._preprocess(small).shape == (4, 4, 3)
    big = np.zeros((1080, 1920, 4), dtype=np.uint8)
    assert max(AIEngine(None)._preprocess(big).shape[:2]) == 512


def test_rejects_bad_shapes():
    ai = AIEngine(None)
    with pytest.raises(ValueError):
        ai._preprocess(np.zeros((4, 4), dtype=np.uint8))       # 2D
    with pytest.raises(ValueError):
        ai._preprocess(np.zeros((4, 4, 1), dtype=np.uint8))    # 1 channel