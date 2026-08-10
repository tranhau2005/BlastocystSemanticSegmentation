import pytest

torch = pytest.importorskip("torch")

from blastocyst_segmentation.models import inflate_input_weight


def test_rgb_weight_inflation():
    weight = torch.arange(6, dtype=torch.float32).reshape(2, 3, 1, 1)
    result = inflate_input_weight(weight, 4)
    assert result.shape == (2, 4, 1, 1)
    torch.testing.assert_close(result[:, 3], weight.mean(1) * 0.75)
