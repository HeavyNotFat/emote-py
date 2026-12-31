from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from emote import AtlasCollection, EmoteModel, EmoteModelError, PsbResourceRef


class AssetEvaluationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.document = SimpleNamespace(
            root={
                "source": {"sheet": {
                    "texture": {
                        "type": "RGBA8", "width": 2, "height": 2,
                        "pixel": PsbResourceRef(0),
                    },
                    "icon": {"tile": {"width": 2, "height": 2}},
                }},
            },
            spec=None,
            chunks=(bytes(range(16)) + b"padding",),
            extra_chunks=(),
            strings=(),
        )

    def test_atlas_pixels_keep_rgba_order_and_contiguous_storage(self) -> None:
        for spec, order in ((None, (0, 1, 2, 3)), ("win", (2, 1, 0, 3))):
            with self.subTest(spec=spec):
                self.document.spec = spec
                pixels = AtlasCollection(self.document).atlases[0].pixels
                expected = [[base + channel for channel in order] for base in range(0, 16, 4)]
                self.assertEqual(pixels.shape, (2, 2, 4))
                self.assertEqual(pixels.dtype.name, "uint8")
                self.assertEqual(pixels.reshape(-1, 4).tolist(), expected)
                self.assertTrue(pixels.flags.c_contiguous and pixels.flags.owndata and pixels.flags.writeable)

    def test_nested_priority_keeps_depth_and_empty_layers(self) -> None:
        def sprite(label: str, depth: float = 0.0) -> dict:
            return {"label": label, "frameList": [{
                "content": {"src": "sheet", "icon": "tile", "coord": [1.0, 0.0, depth]},
            }]}

        self.document.root.update(
            metadata={"base": {"chara": "actor", "motion": "base"}},
            object={"actor": {"motion": {
                "base": {
                    "layer": [
                        sprite("a"),
                        {"children": [{"children": [sprite("b")]}]},
                        {"type": 3, "frameList": [{"content": {
                            "src": "actor", "icon": "nested", "coord": [2.0, 3.0],
                        }}]},
                        sprite("front", 1.0),
                    ],
                    "priority": [
                        {"content": [0, 1, 2, 3, 4, 5]},
                        {"time": 1, "content": [0, 0, 2, 3, 4, 5]},
                    ],
                },
                "nested": {
                    "layer": [sprite("c"), sprite("d")],
                    "priority": [{"content": [0, 1]}],
                },
            }}},
        )
        with patch("emote.asset.mesh.ReadPsb", return_value=self.document):
            model = EmoteModel("model.psb")
            shallow = EmoteModel("model.psb", max_depth=1)

        anchors: dict[str, tuple[float, float, float]] = {}
        self.assertEqual(
            [item.label for item in model.Evaluate(0.0, anchors=anchors)],
            ["d", "c", "b", "a", "front"],
        )
        self.assertEqual(anchors["c"], (3.0, 3.0, 0.0))
        self.assertEqual(
            [item.label for item in model.Evaluate(1.0)],
            ["a", "b", "d", "c", "front"],
        )
        with self.assertRaisesRegex(EmoteModelError, "layer nesting is too deep: 2 > 1"):
            shallow.Evaluate(0.0)

    def test_fast_surface_anchors_include_dynamically_selected_subtree(self) -> None:
        self.document.root.update(
            metadata={"base": {"chara": "actor", "motion": "base"}},
            object={"actor": {"motion": {
                "base": {"layer": [
                    {"type": 3, "frameList": [
                        {"content": {"src": "actor", "icon": "idle"}},
                        {"time": 2, "content": {"src": "actor", "icon": "moving", "coord": [4, 5, 3]}},
                    ]},
                    {"type": 1, "label": "point", "frameList": [{"content": {"coord": [2, 7]}}]},
                ]},
                "idle": {"layer": [{"frameList": [{"content": {"src": "sheet", "icon": "tile"}}]}]},
                "moving": {"layer": [{
                    "type": 1, "label": "group", "frameList": [{"content": {}}],
                    "children": [
                        {"frameList": [{"content": {"src": "sheet", "icon": "tile", "coord": [2, 3]}}]},
                        {"frameList": [{"content": {"src": "sheet", "icon": "tile", "coord": [10, 9]}}]},
                    ],
                }]},
            }}},
        )
        with patch("emote.asset.mesh.ReadPsb", return_value=self.document):
            model = EmoteModel("model.psb")

        for frame, labels in ((0, {"group", "point"}), (2, {"group", "point"}), (3, {"group"})):
            with self.subTest(frame=frame, labels=labels):
                full = {}
                model.Evaluate(frame, surface_anchors=full, surface_anchor_labels=labels)
                with patch("emote.asset.mesh.DrawItem", side_effect=AssertionError("draw item built")):
                    self.assertEqual(model.SampleSurfaceAnchors(frame, labels), full)
                self.assertEqual("group" in full, frame >= 2)
                if "point" in labels:
                    self.assertEqual(full["point"], (2.0, 7.0, 0.0))
                if frame >= 2:
                    self.assertEqual(full["group"], (11.0, 12.0, 3.0))
