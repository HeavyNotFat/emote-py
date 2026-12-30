from __future__ import annotations

import unittest

import numpy as np

from emote.asset.atlas import Atlas
from emote.operation.sensor.hit_test import _hit_test


_TRIANGLE = np.array(((0, 0, 0, 1), (8, 0, 1, 1), (0, 8, 0, 0)), dtype=np.float32)
_BATCH = [(0, 0, 3, 1.0)]


def _atlas(alpha: list[list[int]]) -> Atlas:
    height, width = len(alpha), len(alpha[0])
    pixels = np.full((height, width, 4), 255, dtype=np.uint8)
    pixels[..., 3] = alpha
    return Atlas("synthetic", width, height, pixels, {})


class HitTests(unittest.TestCase):
    def test_triangle_edges_are_inclusive_in_either_winding(self) -> None:
        atlases = [_atlas([[255]])]
        for vertices in (_TRIANGLE, _TRIANGLE[::-1]):
            self.assertTrue(_hit_test(3.0, 3.0, vertices, _BATCH, atlases))
            self.assertTrue(_hit_test(4.0, 4.0, vertices, _BATCH, atlases))
            self.assertFalse(_hit_test(4.0, 4.01, vertices, _BATCH, atlases))
            self.assertFalse(_hit_test(-0.01, 4.0, vertices, _BATCH, atlases))

    def test_degenerate_triangles_and_trailing_vertices_are_ignored(self) -> None:
        vertices = np.array(((0, 0, 0, 1), (1, 3, 0, 1), (2, 6, 0, 1)), dtype=np.float32)
        vertices = np.concatenate((vertices, _TRIANGLE[:2]))
        self.assertFalse(_hit_test(0.1, 0.1 * 3.0, vertices, [(0, 0, 5, 1.0)], [_atlas([[255]])]))

    def test_gl_v_axis_maps_to_top_to_bottom_atlas_rows(self) -> None:
        atlases = [_atlas([[255], [0]])]
        self.assertTrue(_hit_test(1.0, 2.0, _TRIANGLE, _BATCH, atlases))
        self.assertFalse(_hit_test(1.0, 6.0, _TRIANGLE, _BATCH, atlases))

    def test_uv_interpolation_uses_linear_filtering_in_both_axes(self) -> None:
        atlases = [_atlas([[0, 0], [0, 255]])]
        self.assertFalse(_hit_test(2.0, 2.0, _TRIANGLE, _BATCH, atlases))
        self.assertTrue(_hit_test(3.0, 3.0, _TRIANGLE, _BATCH, atlases, alpha=0.02))
        self.assertFalse(_hit_test(3.0, 3.0, _TRIANGLE, _BATCH, atlases, alpha=0.01))

    def test_sampling_clamps_to_texture_edge(self) -> None:
        atlases = [_atlas([[255, 0], [0, 0]])]
        vertices = _TRIANGLE.copy()
        vertices[:, 2:] = (-0.75, 1.25)
        self.assertTrue(_hit_test(2.0, 2.0, vertices, _BATCH, atlases))
        vertices[:, 2:] = (1.25, -0.75)
        self.assertFalse(_hit_test(2.0, 2.0, vertices, _BATCH, atlases))

    def test_overlapping_triangles_in_one_batch_can_sample_different_texels(self) -> None:
        atlases = [_atlas([[0, 255]])]
        vertices = np.concatenate((_TRIANGLE, _TRIANGLE))
        vertices[:3, 2] = 0.25
        vertices[3:, 2] = 0.75
        self.assertTrue(_hit_test(2.0, 2.0, vertices, [(0, 0, 6, 1.0)], atlases))

    def test_visible_layer_behind_transparency_uses_final_alpha_cutoff(self) -> None:
        shifted = _TRIANGLE.copy()
        shifted[:, 0] += 16.0
        vertices = np.concatenate((shifted, _TRIANGLE, _TRIANGLE))
        batches = [(1, 0, 3, 1.0), (1, 3, 3, 0.004), (0, 6, 3, 1.0)]
        atlases = [_atlas([[0]]), _atlas([[255]])]
        self.assertTrue(_hit_test(2.0, 2.0, vertices, batches, atlases, alpha=0.5))
        self.assertFalse(_hit_test(2.0, 2.0, vertices, batches, atlases, alpha=0.25))
        self.assertFalse(_hit_test(2.0, 2.0, vertices, batches, atlases, alpha=0.0))


if __name__ == "__main__":
    unittest.main()
