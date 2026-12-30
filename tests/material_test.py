from __future__ import annotations

import unittest
from unittest.mock import Mock, patch

import numpy as np

from emote import Atlas, DrawItem, EmoteGL
from emote.shader.material import _Material


class ModelAreaTests(unittest.TestCase):
    def setUp(self) -> None:
        vertices = np.array([[0, 0, 0, 1], [100, 0, 1, 1], [0, 100, 0, 0]], dtype=float)
        model = Mock()
        model.metadata = {}
        model.chara_bounds = (0.0, 0.0, 100.0, 100.0)
        model.atlases = [Atlas("white", 1, 1, np.full((1, 1, 4), 255, dtype=np.uint8), {})]
        model._compute_parameters.return_value = {}
        model._evaluate.return_value = [DrawItem(0, vertices, 1.0)]

        self.view = EmoteGL()
        self.view.Resize(100, 100, 2.0)
        self.view.SetViewportOrigin(-350, 210)
        with patch("emote.shader.emote_gl.EmoteModel", return_value=model):
            self.view.LoadModel("model.psb")

    def test_global_hits_follow_rotation_and_ignore_the_background(self) -> None:
        self.assertTrue(self.view.IsInModelArea(-330, 230))
        self.assertFalse(self.view.IsInModelArea(-270, 290))
        self.assertFalse(self.view.IsInModelArea(20, 20))
        self.view.SetRotation(180)
        self.assertFalse(self.view.IsInModelArea(-330, 230))
        self.assertTrue(self.view.IsInModelArea(-270, 290))
        self.view.ClearModel()
        self.assertFalse(self.view.IsInModelArea(-270, 290))

    def test_color_alpha_and_mask_change_the_detectable_area(self) -> None:
        self.view.SetColor((200, 120, 100, 0))
        self.assertFalse(self.view.IsInModelArea(-330, 230))
        self.view.SetColor((0, 0, 0))
        self.assertTrue(self.view.IsInModelArea(-330, 230))

        mask = np.array([[True, False]], dtype=bool)
        self.view.SetMask(mask, rect=(10, 10, 40, 20))
        mask[:] = False
        self.assertTrue(self.view.IsInModelArea(-330, 230))
        self.assertFalse(self.view.IsInModelArea(-310, 230))
        self.assertFalse(self.view.IsInModelArea(-330, 245))
        self.view.SetMask()
        self.assertTrue(self.view.IsInModelArea(-310, 230))

    def test_invalid_appearance_does_not_replace_the_previous_mask(self) -> None:
        self.view.SetMask(np.zeros((1, 1), dtype=np.uint8))
        with self.assertRaises(ValueError):
            self.view.SetMask(np.zeros((2, 2, 3), dtype=np.uint8))
        with self.assertRaises(ValueError):
            self.view.SetColor((400, 0, 0))
        self.assertFalse(self.view.IsInModelArea(-330, 230))


class MaterialUploadTests(unittest.TestCase):
    def test_mask_upload_is_cached_and_preserves_pixel_alignment(self) -> None:
        material = _Material()
        gl = Mock()
        gl.glGetUniformLocation.side_effect = (5, 6, 7)
        gl.glGenTextures.return_value = 30
        gl.glGetIntegerv.return_value = 4

        rgba = np.array([[[10, 20, 30, 0], [40, 50, 60, 127], [1, 2, 3, 255]]], dtype=np.uint8)
        material._set_color((255, 100, 50, 128))
        material._set_mask(rgba, None)
        with patch("emote.shader.material.GL", gl):
            material._initialize(12)
            material._bind(100, 200)
            material._unbind()
            material._bind(200, 200)
            self.assertEqual(gl.glTexImage2D.call_count, 1)
            np.testing.assert_array_equal(gl.glTexImage2D.call_args.args[-1], [[0, 127, 255]])
            self.assertEqual(
                [call.args[-1] for call in gl.glPixelStorei.call_args_list], [1, 0, 0, 0, 4, 4, 4, 4],
            )
            gl.glUniform4f.assert_any_call(5, 1.0, 100 / 255, 50 / 255, 128 / 255)
            gl.glUniform4f.assert_any_call(7, 0.0, 0.0, 200.0, 200.0)
            material._set_mask(None, None)
            material._bind(200, 200)
            gl.glDeleteTextures.assert_called_once_with([30])
