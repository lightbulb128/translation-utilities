import json
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

sys.path.insert(0, str(Path(__file__).parent))
import color_matcher as cm


def test_inverse_cdf_skips_empty_bins():
    cdf, edges = cm._histogram_cdf(np.array([0.75, 0.85]), 0, 1, 10)
    result = cm._inverse_cdf(np.array([0.0, 0.25, 1.0]), cdf, edges)
    assert result[0] == pytest.approx(0.7)
    assert result[1] == pytest.approx(0.75)
    assert result[-1] == pytest.approx(0.9)


def test_match_and_apply_preserves_alpha_and_improves_match(tmp_path):
    source = tmp_path / 'source.png'
    reference = tmp_path / 'reference.png'
    src = np.full((16, 16, 4), [50, 80, 100, 255], dtype=np.uint8)
    src[:4, :, :] = [255, 0, 0, 0]
    ref = np.full((16, 16, 4), [150, 180, 200, 255], dtype=np.uint8)
    ref[:4, :, :] = [0, 255, 0, 0]
    Image.fromarray(src).save(source)
    Image.fromarray(ref).save(reference)
    assert cm.main(['match', str(source), str(reference), '--space', 'rgb']) == 0
    descriptor = source.with_suffix('.color.json')
    data = json.loads(descriptor.read_text(encoding='utf-8'))
    assert data['stats']['cdf_distance_after'] < data['stats']['cdf_distance_before']
    output = tmp_path / 'result.png'
    assert cm.main(['apply', str(source), str(descriptor), str(output)]) == 0
    with Image.open(output) as image:
        result = np.array(image)
    assert np.array_equal(result[..., 3], src[..., 3])
    assert np.abs(result[8, 8, :3].astype(int) - [150, 180, 200]).max() < 8
    assert cm.main(['apply', str(source), str(descriptor), str(output)]) == 1
    assert cm.main(['apply', str(source), str(descriptor), str(source), '--overwrite']) == 1


def test_transparent_and_sample_limits(tmp_path):
    path = tmp_path / 'image.png'
    Image.new('RGBA', (1, 100), (0, 0, 0, 0)).save(path)
    with pytest.raises(cm.ColorMatcherError, match='no visible pixels'):
        cm._load_image_for_matching(path, 1)
    Image.new('RGB', (1, 100), 'white').save(path)
    samples, _ = cm._load_image_for_matching(path, 1)
    assert len(samples) == 1


def test_rejects_invalid_descriptor_knots():
    channels = [dict(spec, input=[[0], [1]], output=[[0], [1]])
                for spec in cm._channel_specs('rgb')]
    with pytest.raises(cm.ColorMatcherError, match='flat lists'):
        cm._prepare_descriptor({'schema': cm.SCHEMA, 'color_space': 'rgb', 'channels': channels})


@pytest.mark.parametrize('space', ['rgb', 'lab', 'ycbcr'])
def test_zero_strength_is_identity(space, tmp_path):
    source = tmp_path / 'source.png'
    reference = tmp_path / 'ref.png'
    pixels = np.array([[[255, 255, 255], [17, 90, 200], [0, 0, 0]]], dtype=np.uint8)
    Image.fromarray(pixels).save(source)
    Image.new('RGB', (3, 1), (200, 40, 100)).save(reference)
    descriptor = cm._match_images(source, reference, space, 256, 65, 0, 100)
    selected, luts = cm._prepare_descriptor(descriptor)
    result = cm._apply_descriptor_to_rgb(pixels.astype(float) / 255, selected, luts)
    assert np.max(np.abs(result * 255 - pixels)) < 0.01
