"""Crops for the intake re-read: a bad box from the model must never fail the job."""
import pytest
from PIL import Image

from certiflow.agents.steps import _bbox
from certiflow.ocr import crop_norm


@pytest.mark.parametrize("box", [
    [100, 500, 900, 400],       # bottom above top
    [900, 100, 100, 300],       # right before left
    [100, 1200, 900, 1300],     # below the page
    [-50, -50, -10, -10],       # above and left of the page
    [500, 500, 500, 500],       # empty
])
def test_crop_norm_accepts_bad_boxes(box):
    c = crop_norm(Image.new("RGB", (1000, 1400)), box)
    assert c.width >= 1 and c.height >= 1


def test_crop_norm_keeps_good_box():
    c = crop_norm(Image.new("RGB", (1000, 1000)), [100, 100, 300, 200], pad=0, scale=1.0)
    assert c.size == (200, 100)


def test_bbox_rejects_unusable_boxes():
    assert _bbox([100, 500, 900, 400]) is None
    assert _bbox([100, 1200, 900, 1300]) is None
    assert _bbox([100, 100, 300, 200]) == [100.0, 100.0, 300.0, 200.0]
