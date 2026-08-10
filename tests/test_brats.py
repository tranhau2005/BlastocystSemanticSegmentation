import numpy as np

from blastocyst_segmentation.data.brats import brats_regions


def test_brats_overlapping_region_conversion():
    labels = np.array([[0, 1, 2, 4]], dtype=np.uint8)
    regions = brats_regions(labels)
    np.testing.assert_array_equal(regions[0], [[0, 1, 1, 1]])
    np.testing.assert_array_equal(regions[1], [[0, 1, 0, 1]])
    np.testing.assert_array_equal(regions[2], [[0, 0, 0, 1]])
