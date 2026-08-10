import numpy as np

from blastocyst_segmentation.data.transforms import normalize_channels, pad_resize


def test_pad_resize_preserves_binary_masks():
    mask = np.array([[0, 255], [255, 0]], dtype=np.uint8)
    result = pad_resize(mask, 8, nearest=True)
    assert result.shape == (8, 8)
    assert set(np.unique(result)) == {0, 255}


def test_nonzero_normalization_leaves_background_zero():
    image = np.zeros((2, 2, 1), dtype=np.float32)
    image[0, :, 0] = [1, 3]
    result = normalize_channels(image, nonzero=True)
    assert np.all(result[1, :, 0] == 0)
    np.testing.assert_allclose(result[0, :, 0], [-1, 1])
