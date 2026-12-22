import numpy as np
import pytest
from PIL import Image

from imagen_cli.application import media_ops, postprocess_service


def test_hdr_recovers_clipped_highlights_and_dark_steps():
    short = [0, 0, 60, 125, 210]
    long = [12, 36, 220, 255, 255]
    pair = Image.fromarray(np.array([short + long], dtype=np.uint8)).convert("RGB")
    result = media_ops.OPS["hdr_pair"](pair, stops=4)
    assert result.size == (5, 1)
    tones = np.asarray(result)[0, :, 0].astype(int)
    assert np.all(np.diff(tones) > 0)
    assert postprocess_service.check_budget(pair.size, [{"op": "hdr_pair"}]) == result.size


def test_hdr_ignores_hidden_samples_and_rejects_unpaired_views():
    pair = Image.new("RGBA", (4, 2), (120, 100, 80, 180))
    pair.putpixel((2, 0), (255, 255, 255, 0))
    result = media_ops.OPS["hdr_pair"](pair)
    pair.putpixel((2, 0), (0, 0, 0, 0))
    assert result.tobytes() == media_ops.OPS["hdr_pair"](pair).tobytes()
    assert result.getchannel("A").getextrema() == (180, 180)
    with pytest.raises(ValueError):
        media_ops.OPS["hdr_pair"](Image.new("RGB", (3, 2)))
