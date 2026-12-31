from __future__ import annotations

import unittest
from unittest.mock import patch

from PyQt5.QtCore import Qt
from PyQt5.QtTest import QSignalSpy, QTest
from PyQt5.QtWidgets import QApplication, QDoubleSpinBox, QLabel, QLineEdit, QPushButton, QSlider, QTableView

from emote import EmoteModel, Model, Timeline
from viewer import parameters


_EXACT_ID = "  角度 & <id>  "


class _SyntheticAsset(EmoteModel):
    def __init__(self, *, replacement: bool = False) -> None:
        # 复用库的时间轴和姿态求值，不读取 PSB 文件或创建 OpenGL 上下文。
        if replacement:
            self.metadata = {"variableList": [{"label": "Fresh"}, {"label": "Angle"}]}
            self.objects = {}
            self.timelines = []
            return
        self.metadata = {
            "parameterList": [
                {"label": "Angle", "frameList": [{"frame": -2}, {"frame": 3}]},
                {"label": "EndpointOnly", "minValue": "-1.25", "maxValue": "2.75"},
            ],
            "variableList": [{"label": _EXACT_ID}, {"label": "angle"}, {"label": ""}],
            "instantVariableList": [{"label": "Instant", "frameList": [{"frame": "inf"}]}, "InstantLabel"],
            "bustControl": [{"baseLayer": "top", "var_lr": "PhysicsOnly", "spring": 0.02, "param": {}}],
        }
        self.objects = {
            "base": {"motion": {"idle": {"parameter": [
                {"id": "Angle", "rangeBegin": 10, "rangeEnd": -8},
            ]}}},
            "other": {"motion": {"idle": {"parameter": [
                {"id": "MotionOnly", "rangeBegin": 12, "rangeEnd": -4},
                {"id": "DisabledMotion", "enabled": 0},
            ]}}},
        }
        self.timelines = [Timeline("Clip", 12, -1, -1, False, {
            "Angle": [(0, 2, 0, 0), (6, 4, 0, 0)],
            "TimelineOnly": [(0, -100, 0, 0), (6, 100, 0, 0)],
        }, end_frame=12)]

    def Evaluate(self, *args, **kwargs) -> list:
        return []


class ParameterPanelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["viewer_parameters_test", "-platform", "offscreen"])

    def setUp(self) -> None:
        self.runtime = Model()
        self.runtime._reset_model_state(_SyntheticAsset())
        self.runtime.StartMotion("Clip")
        self.runtime.SetPlaying(False)
        self.runtime.SeekTimeline(5)
        self.runtime.RebuildGeometry()
        self.panel = parameters.ParameterPanel()
        self.panel.resize(340, 460)
        self.panel.set_model(self.runtime)
        self.panel.show()
        self.panel.activateWindow()
        self.app.processEvents()
        self.table = self.panel.findChild(QTableView, "parameterTable")
        self.search = self.panel.findChild(QLineEdit, "parameterSearch")
        self.target = self.panel.findChild(QLineEdit, "parameterValue")
        self.weight = self.panel.findChild(QDoubleSpinBox, "parameterWeight")
        self.slider = self.panel.findChild(QSlider, "parameterSlider")
        self.offset = self.panel.findChild(QLineEdit, "parameterOffset")

    def tearDown(self) -> None:
        self.panel.close()
        self.panel.deleteLater()
        self.app.processEvents()

    def _ids(self) -> list[str]:
        data = self.table.model()
        return [data.index(row, 0).data(Qt.UserRole) for row in range(data.rowCount())]

    def _cell(self, label: str, column: int, role: int = Qt.DisplayRole) -> str:
        return self.table.model().index(self._ids().index(label), column).data(role)

    def _select(self, label: str) -> None:
        self.table.setCurrentIndex(self.table.model().index(self._ids().index(label), 0))

    def _type(self, field: QLineEdit, text: str, *, commit: bool = True) -> None:
        field.setFocus()
        field.selectAll()
        QTest.keyClicks(field, text)
        if commit:
            QTest.keyClick(field, Qt.Key_Return)

    def _click(self, name: str) -> None:
        QTest.mouseClick(self.panel.findChild(QPushButton, name), Qt.LeftButton)

    def _evaluate(self) -> dict[str, float]:
        self.runtime.RebuildGeometry()
        self.panel.refresh()
        return self.runtime.pose_parameters

    def test_exact_ids_search_and_declared_ranges(self) -> None:
        self.runtime.SetParameterValue("RuntimeOnly", 9)
        self._evaluate()
        self.assertCountEqual(self._ids(), [_EXACT_ID, "Angle", "angle", "Instant", "InstantLabel",
                                            "PhysicsOnly", "MotionOnly", "DisabledMotion", "TimelineOnly",
                                            "EndpointOnly"])
        self.assertEqual(self._cell(_EXACT_ID, 0), _EXACT_ID)
        self.assertIn("&lt;id&gt;", self._cell(_EXACT_ID, 0, Qt.ToolTipRole))
        self.assertEqual(self._cell("Angle", 1), "2")
        self.assertEqual(self._cell("Angle", 2), "-8 … 10")
        self.assertEqual(self._cell("EndpointOnly", 2), "-1.25 … 2.75")
        self._select("EndpointOnly")
        self.assertFalse(self.slider.isHidden())
        self.assertEqual(self._cell("InstantLabel", 2), "瞬时变量")
        self._select(_EXACT_ID)
        self._type(self.target, "0.123456789123")
        self.assertEqual(self._evaluate()[_EXACT_ID], 0.123456789123)
        self.search.setText("物理")
        self.assertEqual(self._ids(), ["PhysicsOnly"])
        self.assertFalse(self.target.isEnabled())
        self._select("PhysicsOnly")
        self.assertTrue(self.slider.isHidden())
        self.search.setText("tImElInE")
        self._select("TimelineOnly")
        self.assertEqual(self._cell("TimelineOnly", 2), "时间轴")
        self.assertTrue(self.slider.isHidden())
        self.search.setText("找不到")
        self.assertEqual(self.panel.findChild(QLabel, "parameterEmpty").text(), "没有匹配的参数")

    def test_target_weight_offset_slider_and_single_reset(self) -> None:
        updates = QSignalSpy(self.panel.parameter_changed)
        self._select("Angle")
        self.weight.setValue(0.25)
        self.assertEqual(len(updates), 0)
        self._type(self.target, "10.125")
        self.assertEqual(self.runtime.pose_parameters["Angle"], 2.0)
        self.assertEqual(self._evaluate()["Angle"], 4.03125)
        self._type(self.offset, "3")
        self._type(self.offset, "-1.25")
        self.assertEqual(self._evaluate()["Angle"], 2.78125)
        self.slider.setValue(self.slider.maximum() - 1)
        self.assertAlmostEqual(self._evaluate()["Angle"], 2.7455)
        self.assertEqual(len(updates), 4)

        self._select("MotionOnly")
        self._type(self.target, "2")
        self._select("Angle")
        self._click("parameterReset")
        pose = self._evaluate()
        self.assertEqual(pose["Angle"], 2.0)
        self.assertEqual(pose["MotionOnly"], 2.0)
        self.assertEqual((self.target.text(), self.weight.value(), self.offset.text()), ("2", 1, "0"))

    def test_refresh_preserves_input_and_does_not_rebuild(self) -> None:
        with patch.object(parameters, "_collect_specs", wraps=parameters._collect_specs) as collect:
            self.panel.set_model(self.runtime)
            self._select("Angle")
            self._type(self.target, "1.234e-6", commit=False)
            self.runtime.SeekTimeline(11)
            self.runtime.RebuildGeometry()
            with patch.object(self.runtime, "RebuildGeometry") as rebuild:
                for _ in range(8):
                    self.panel.refresh()
                rebuild.assert_not_called()
            collect.assert_called_once()
        self.assertEqual(self._cell("Angle", 1), "4")
        self.assertEqual(self.target.text(), "1.234e-6")
        QTest.keyClick(self.target, Qt.Key_Return)
        self.assertEqual(self._evaluate()["Angle"], 1.234e-6)
        notes = QSignalSpy(self.panel.message)
        self._type(self.target, "nan")
        self.assertTrue(notes)
        self.assertEqual(float(self.target.text()), 1.234e-6)

    def test_snapshot_and_switch_on_same_model_instance(self) -> None:
        load = self.panel.findChild(QPushButton, "parameterLoad")
        self.assertFalse(load.isEnabled())
        self._select("Angle")
        self._type(self.target, "8")
        self.weight.setValue(0.5)
        self._type(self.offset, "2")
        self._click("parameterSave")
        self._click("parameterResetAll")
        self.assertEqual(self._evaluate()["Angle"], 2.0)
        self._click("parameterLoad")
        self.assertEqual(self._evaluate()["Angle"], 7.0)
        self.assertEqual((self.target.text(), self.weight.value(), self.offset.text()), ("8", 0.5, "2"))

        self.search.setText("angle")
        self.assertEqual(self.table.currentIndex().data(Qt.UserRole), "Angle")
        self._type(self.target, "999", commit=False)
        self.runtime._reset_model_state(_SyntheticAsset(replacement=True))
        QTest.keyClick(self.target, Qt.Key_Return)
        self.assertNotIn("Angle", self._evaluate())
        self.assertCountEqual(self._ids(), ["Angle", "Fresh"])
        self.assertFalse(self.target.isEnabled())
        self.assertEqual((self.search.text(), self.target.text()), ("", ""))
        self.assertFalse(load.isEnabled())
        self.panel.set_model(None)
        self.assertEqual(self._ids(), [])
        self.assertFalse(self.panel.findChild(QPushButton, "parameterSave").isEnabled())


if __name__ == "__main__":
    unittest.main()
