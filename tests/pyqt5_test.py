from __future__ import annotations

import argparse
import ast
import os
import sys
import time
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

MODELS_DIR = Path(os.environ.get("EMOTE_MODELS_DIR", ROOT / "examples"))

from PyQt5.QtCore import QElapsedTimer, QPoint, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QImage, QOffscreenSurface, QOpenGLContext, QOpenGLFramebufferObject
from PyQt5.QtGui import QSurfaceFormat
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QAction, QApplication, QCheckBox, QComboBox, QFileDialog, QLabel
from PyQt5.QtWidgets import QMainWindow, QMessageBox, QOpenGLWidget, QToolBar

from emote import EmoteModel, EmoteModelError, Model


def _surface_format() -> QSurfaceFormat:
    fmt = QSurfaceFormat()
    fmt.setVersion(3, 3)
    fmt.setProfile(QSurfaceFormat.CoreProfile)
    fmt.setSwapBehavior(QSurfaceFormat.DoubleBuffer)
    fmt.setSamples(4)
    return fmt


def _format_stats(stats: tuple[int, int, int, float] | None) -> str:
    """把 Model 返回的数值统计信息格式化为状态栏文本。"""
    if stats is None:
        return "未加载模型"

    atlases, layers, vertices, evaluation = stats
    return f"图集 {atlases}  ·  图层 {layers}  ·  顶点 {vertices:,}  ·  求值 {evaluation:.1f} ms"


class PyQt5EmoteView(QOpenGLWidget):
    """只负责 Qt 生命周期和输入事件的薄适配层，绘制全部交给 Model。"""

    model_loaded = pyqtSignal(str)
    model_error = pyqtSignal(str)
    stats_changed = pyqtSignal(str)
    playback_finished = pyqtSignal()
    file_dropped = pyqtSignal(str)

    def __init__(self, parent=None, *, model_path: str | Path | None = None, mesh_segments: int | None = None):
        super().__init__(parent)
        self.setFormat(_surface_format())
        self.setAcceptDrops(True)
        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self.gl = Model(mesh_segments=mesh_segments)
        self._last_stats = ""
        self._last_stats_update = 0.0
        self._drag_origin: QPoint | None = None
        self._hint = QLabel("打开 .psb 文件\n或把文件拖到这里", self)
        self._hint.setAlignment(Qt.AlignCenter)
        self._hint.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._hint.setStyleSheet("color: #8e98aa; font-size: 21px; background: transparent;")
        self._timer = QTimer(self)
        self._timer.setInterval(15)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.timeout.connect(self._on_tick)
        self._clock = QElapsedTimer()
        self._clock.start()
        if model_path is not None:
            self.load_model(model_path)

    def load_model(self, path: str | Path) -> EmoteModel:
        model = self.gl.LoadModelJson(path)
        self._hint.hide()
        self.setCursor(Qt.OpenHandCursor)
        self._sync_timer()
        self._emit_stats(force=True)
        self.update()
        self.model_loaded.emit(Path(path).name)
        return model

    def clear_model(self) -> None:
        self.gl.ClearModel()
        self._timer.stop()
        self._hint.show()
        self.setCursor(Qt.ArrowCursor)
        self._emit_stats(force=True)
        self.update()

    def set_timeline(self, timeline: int | str | None) -> None:
        if timeline is None:
            self.gl.ResetPose()
        else:
            label = timeline if isinstance(timeline, str) else self.gl.timelines[int(timeline)].label
            self.gl.StartMotion(label, 0)
        self._sync_timer()
        self.update()

    def seek_timeline(self, frame: float) -> None:
        self.gl.SeekTimeline(frame)
        self.update()

    def play_timeline(self, timeline: int | str | None = None, *, restart: bool = True) -> bool:
        if self.gl.model is None:
            return False
        if timeline is not None:
            label = timeline if isinstance(timeline, str) else self.gl.timelines[int(timeline)].label
        elif self.gl.timeline is not None:
            label = self.gl.timeline.label
        else:
            return False
        if restart or timeline is not None:
            self.gl.StartMotion(label, 0)
        else:
            self.gl.SetPlaying(True)
        self._sync_timer()
        self.update()
        return True

    def set_playing(self, playing: bool) -> None:
        self.gl.SetPlaying(playing)
        self._sync_timer()
        self.update()

    def set_speed(self, speed: float) -> None:
        self.gl.SetSpeed(speed)

    def set_variable(self, name: str, value: float) -> None:
        self.gl.SetParameterValue(name, value)
        self.update()

    def clear_variables(self) -> None:
        self.gl.ResetAllParameters()
        self.update()

    def fit_view(self) -> None:
        self.gl.FitView()
        self.update()

    def set_background(self, color: QColor) -> None:
        self.gl.SetBackground(color.getRgb())
        self.update()

    def _emit_stats(self, force: bool = False) -> None:
        now = time.perf_counter()
        if not force and now - self._last_stats_update < 0.25:
            return
        self._last_stats_update = now
        text = _format_stats(self.gl.Stats())
        if text != self._last_stats:
            self._last_stats = text
            self.stats_changed.emit(text)

    def _sync_timer(self) -> None:
        timeline = self.gl.timeline
        active = self.gl.is_playing and timeline is not None and timeline.duration > 0
        if active:
            self._clock.restart()
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()

    def _on_tick(self) -> None:
        elapsed = self._clock.nsecsElapsed() / 1_000_000_000.0
        self._clock.restart()
        changed = self.gl.UpdateMotion(min(max(elapsed, 0.0), 0.1))
        if changed:
            self.update()
        if not self.gl.is_playing and self._timer.isActive():
            self._timer.stop()
            self.playback_finished.emit()

    def initializeGL(self) -> None:
        context = self.context()
        if context is not None:
            context.aboutToBeDestroyed.connect(self._release_gl)
        self.gl.Initialize()

    def _release_gl(self) -> None:
        self.makeCurrent()
        try:
            self.gl.Release()
        finally:
            self.doneCurrent()

    def resizeGL(self, width: int, height: int) -> None:
        self.gl.Resize(self.width(), self.height(), self.devicePixelRatioF())
        self._reposition_hint()

    def paintGL(self) -> None:
        self.gl.Draw()
        self._emit_stats()

    def _reposition_hint(self) -> None:
        self._hint.setGeometry(self.rect())

    @property
    def hint_visible(self) -> bool:
        return self._hint.isVisible()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._reposition_hint()
        self.gl.Resize(self.width(), self.height(), self.devicePixelRatioF())

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton and self.gl.model is not None:
            self._drag_origin = event.pos()
            self.setCursor(Qt.ClosedHandCursor)
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event) -> None:
        if self._drag_origin is not None:
            delta = event.pos() - self._drag_origin
            self._drag_origin = event.pos()
            self.gl.PanBy(delta.x(), delta.y())
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._drag_origin = None
            if self.gl.model is not None:
                self.setCursor(Qt.OpenHandCursor)
        super().mouseReleaseEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.fit_view()
        super().mouseDoubleClickEvent(event)

    def wheelEvent(self, event) -> None:
        if self.gl.model is None:
            return
        steps = event.angleDelta().y() / 120.0
        self.gl.ZoomBy(1.12 ** steps)
        self.update()
        event.accept()

    def dragEnterEvent(self, event) -> None:
        if any(url.toLocalFile().lower().endswith(".psb") for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        for url in event.mimeData().urls():
            path = url.toLocalFile()
            if path.lower().endswith(".psb"):
                event.acceptProposedAction()
                try:
                    self.load_model(path)
                except (EmoteModelError, OSError, ValueError) as exc:
                    self.model_error.emit(str(exc))
                self.file_dropped.emit(path)
                return


class DemoWindow(QMainWindow):
    def __init__(self, model_path: str | None = None, *, timeline: str | None = None):
        super().__init__()
        self.setWindowTitle("emote-py · PyQt5 OpenGL")
        self.resize(940, 1000)
        self.canvas = PyQt5EmoteView(self)
        self.setCentralWidget(self.canvas)
        toolbar = QToolBar(self)
        toolbar.setMovable(False)
        self.addToolBar(toolbar)
        open_action = QAction("打开模型…", self)
        open_action.setShortcut("Ctrl+O")
        open_action.triggered.connect(self._open_dialog)
        toolbar.addAction(open_action)
        toolbar.addSeparator()
        toolbar.addWidget(QLabel(" 时间轴 "))
        self.timeline_combo = QComboBox(self)
        self.timeline_combo.setMinimumWidth(240)
        self.timeline_combo.addItem("默认姿态（不选时间轴）", -1)
        self.timeline_combo.currentIndexChanged.connect(self._timeline_changed)
        toolbar.addWidget(self.timeline_combo)
        toolbar.addSeparator()
        self.play_check = QCheckBox("播放", self)
        self.play_check.setChecked(True)
        self.play_check.toggled.connect(self.canvas.set_playing)
        toolbar.addWidget(self.play_check)
        reset_action = QAction("复位视图", self)
        reset_action.triggered.connect(self.canvas.fit_view)
        toolbar.addAction(reset_action)
        self.stats_label = QLabel("未加载模型")
        self.statusBar().addPermanentWidget(self.stats_label)
        self.statusBar().showMessage("滚轮缩放 · 拖动平移 · 双击复位")
        self.canvas.stats_changed.connect(self.stats_label.setText)
        self.canvas.model_error.connect(self._show_error)
        self.canvas.playback_finished.connect(lambda: self.play_check.setChecked(False))
        self.canvas.model_loaded.connect(self._model_loaded)
        self._default_dir = MODELS_DIR
        self._initial_timeline = timeline
        if model_path is None and (MODELS_DIR / "chara.psb").is_file():
            model_path = str(MODELS_DIR / "chara.psb")
        if model_path:
            QTimer.singleShot(0, lambda: self.load_model(model_path))

    def _open_dialog(self) -> None:
        start_dir = self._default_dir if self._default_dir.exists() else Path.cwd()
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 E-mote 模型", str(start_dir), "PSB 模型 (*.psb);;所有文件 (*)"
        )
        if path:
            self.load_model(path)

    def load_model(self, path: str) -> None:
        try:
            self.canvas.load_model(path)
        except (EmoteModelError, OSError, ValueError) as exc:
            self._show_error(str(exc))

    def _show_error(self, message: str) -> None:
        self.statusBar().showMessage(message)
        QMessageBox.critical(self, "模型加载失败", message)

    def _model_loaded(self, name: str) -> None:
        model = self.canvas.gl.model
        if model is None:
            return
        self.setWindowTitle(f"emote-py · {name}")
        self.timeline_combo.blockSignals(True)
        self.timeline_combo.clear()
        self.timeline_combo.addItem("默认姿态（不选时间轴）", -1)
        initial_index = 0
        for index, timeline in enumerate(model.timelines):
            suffix = "  [差分]" if timeline.diff else ""
            self.timeline_combo.addItem(timeline.label + suffix, index)
            if self._initial_timeline is not None and timeline.label == self._initial_timeline:
                initial_index = index + 1
        self.timeline_combo.setCurrentIndex(initial_index)
        self.timeline_combo.blockSignals(False)
        self._initial_timeline = None
        self._timeline_changed(initial_index)
        self.play_check.setChecked(True)
        self.canvas.set_playing(True)

    def _timeline_changed(self, combo_index: int) -> None:
        index = self.timeline_combo.itemData(combo_index)
        if index is None:
            return
        self.canvas.set_timeline(None if index < 0 else int(index))


def demo_main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="emote-py 的 PyQt5 OpenGL 示例")
    parser.add_argument("model", nargs="?", help="要加载的 .psb 文件（默认 examples/chara.psb）")
    parser.add_argument("--timeline", help="启动时选择的时间轴名称")
    parser.add_argument("--width", type=int, default=940)
    parser.add_argument("--height", type=int, default=1000)
    args = parser.parse_args(argv)
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling, True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps, True)
    QSurfaceFormat.setDefaultFormat(_surface_format())
    app = QApplication(sys.argv[:1])
    window = DemoWindow(args.model, timeline=args.timeline)
    window.resize(args.width, args.height)
    window.show()
    return app.exec_()


def _model_path() -> Path:
    configured = os.environ.get("EMOTE_TEST_MODEL")
    candidates = [Path(configured)] if configured else []
    candidates.append(MODELS_DIR / "chara.psb")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"未找到测试模型 {MODELS_DIR / 'chara.psb'}；可设置 EMOTE_TEST_MODEL 或 EMOTE_MODELS_DIR"
    )


class AssetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.model = EmoteModel(_model_path())

    def test_default_pose(self) -> None:
        draws = self.model.Evaluate(0.0)
        self.assertEqual(len(draws), 34)
        self.assertTrue(np.isfinite(np.concatenate([item.vertices for item in draws])).all())
        self.assertEqual(draws[0].icon_name, "0072")
        bounds = self.model.UnscaledBounds(draws)
        self.assertAlmostEqual(bounds[0], -394.0, places=3)
        self.assertAlmostEqual(bounds[3], 1089.0, places=3)

    def test_timeline_keys_and_tilt(self) -> None:
        index = self.model.TimelineIndex("sample_00")
        at_24 = self.model.ComputeParameters(index, 24.0)
        at_48 = self.model.ComputeParameters(index, 48.0)
        self.assertAlmostEqual(at_24["head_UD"], 8.571428, places=4)
        self.assertAlmostEqual(at_24["body_UD"], -8.571428, places=4)
        self.assertAlmostEqual(at_24["face_eye_open"], 5.714286, places=4)
        self.assertAlmostEqual(at_48["head_UD"], 9.473684, places=4)
        self.assertAlmostEqual(at_48["move_UD"], -1.6076, places=4)
        self.assertAlmostEqual(
            self.model.ComputeParameters(index, 71.0)["move_UD"], -4.3611, places=4
        )
        draws = self.model.Evaluate(0.0, parameters={"head_UD": 30.0})
        self.assertEqual(len(draws), 34)
        self.assertTrue(all(np.isfinite(item.vertices).all() for item in draws))

    def test_all_timelines_have_finite_geometry(self) -> None:
        for index, timeline in enumerate(self.model.timelines):
            with self.subTest(timeline=timeline.label):
                for frame in (0.0, timeline.duration / 2.0, timeline.duration):
                    draws = self.model.Evaluate(
                        0.0, timeline_index=index, timeline_frame=frame
                    )
                    self.assertTrue(draws)
                    self.assertTrue(all(np.isfinite(item.vertices).all() for item in draws))

    def test_all_sample_models_load(self) -> None:
        for path in sorted(MODELS_DIR.glob("*.psb")):
            with self.subTest(model=path.name):
                model = EmoteModel(path)
                draws = model.Evaluate(0.0)
                self.assertTrue(draws)
                self.assertTrue(all(np.isfinite(item.vertices).all() for item in draws))

    def test_deep_model_respects_default_and_custom_max_depth(self) -> None:
        path = ROOT / "Resources" / "models" / "chocola-lolita.pure.psb"
        if not path.is_file():
            self.skipTest(f"missing deep-nesting test model: {path}")
        with self.assertRaises(EmoteModelError):
            EmoteModel(path, max_depth=48).Evaluate(0.0)

        model = EmoteModel(path)
        self.assertEqual(model.max_depth, 256)
        self.assertTrue(model.Evaluate(0.0))
        self.assertTrue(EmoteModel(path, max_depth=64).Evaluate(0.0))

        gl = Model(max_depth=64)
        self.assertEqual(gl.max_depth, 64)
        gl.LoadModelJson(path)
        self.assertGreater(gl.draw_calls, 0)


class ArchitectureTests(unittest.TestCase):
    def test_core_does_not_import_ui_frameworks(self) -> None:
        core_files = [
            ROOT / "main.py",
            ROOT / "emote" / "__init__.py",
            *sorted((ROOT / "emote" / "asset").glob("*.py")),
            *sorted((ROOT / "emote" / "shader").glob("*.py")),
            *sorted((ROOT / "emote" / "operation").rglob("*.py")),
        ]
        forbidden = ("PyQt", "PySide", "QOpenGLWidget", "QWidget", "QApplication")
        for path in core_files:
            source = path.read_text(encoding="utf-8")
            tree = ast.parse(source)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        self.assertFalse(alias.name.startswith(("PyQt", "PySide")), path)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    self.assertFalse(node.module.startswith(("PyQt", "PySide")), path)
            for token in forbidden:
                self.assertNotIn(token, source, f"{path} 不应依赖 UI 框架符号 {token}")

    def test_emote_gl_inherits_the_graphics_base(self) -> None:
        from emote import Model
        from emote.shader import GLBase

        self.assertTrue(issubclass(Model, GLBase))
        for name in ("Initialize", "Draw", "Release", "Resize", "SetBackground"):
            self.assertIs(getattr(Model, name), getattr(GLBase, name))


def _content_fraction(image: QImage, background: tuple[int, int, int] = (24, 28, 38)) -> float:
    width, height = image.width(), image.height()
    step = max(4, min(width, height) // 80)
    drawn = 0
    total = 0
    for y in range(0, height, step):
        for x in range(0, width, step):
            color = image.pixelColor(x, y)
            total += 1
            if color.alpha() > 0 and (color.red(), color.green(), color.blue()) != background:
                drawn += 1
    return drawn / max(1, total)


def _changed_fraction(first: QImage, second: QImage, threshold: int = 2) -> float:
    if first.size() != second.size():
        return 1.0
    step = max(2, min(first.width(), first.height()) // 140)
    changed = 0
    total = 0
    for y in range(0, first.height(), step):
        for x in range(0, first.width(), step):
            a = first.pixelColor(x, y)
            b = second.pixelColor(x, y)
            total += 1
            difference = max(
                abs(a.red() - b.red()),
                abs(a.green() - b.green()),
                abs(a.blue() - b.blue()),
                abs(a.alpha() - b.alpha()),
            )
            if difference > threshold:
                changed += 1
    return changed / max(1, total)


class PyQt5ViewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(sys.argv[:1])
        QSurfaceFormat.setDefaultFormat(_surface_format())
        cls.view = PyQt5EmoteView()
        cls.view.resize(640, 720)
        cls.view.show()
        QTest.qWait(150)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.view.close()
        cls.app.processEvents()

    def setUp(self) -> None:
        self.view.set_playing(False)
        self.view.load_model(_model_path())
        self.view.set_timeline(None)
        self.view.gl.ResetAllParameters()
        self.view.gl.FitView()
        self.view.set_playing(False)
        self.view.update()
        QTest.qWait(40)

    def _grab(self) -> QImage:
        QTest.qWait(25)
        self.view.update()
        self.app.processEvents()
        image = self.view.grabFramebuffer()
        self.assertFalse(image.isNull())
        return image

    def test_initialize_and_render_default_pose(self) -> None:
        image = self._grab()
        self.assertTrue(self.view.gl.is_initialized)
        self.assertEqual(self.view.gl.draw_calls, 34)
        self.assertGreater(self.view.gl.vertex_count, 0)
        self.assertGreater(_content_fraction(image), 0.05)
        self.assertGreater(self.view.width(), 100)

    def test_timeline_label_and_seek_change_the_frame(self) -> None:
        default_image = self._grab()
        self.view.set_timeline("sample_00")
        self.view.seek_timeline(24.0)
        self.assertEqual(self.view.gl.timeline.label, "sample_00")
        self.assertEqual(self.view.gl.timeline_position, 24.0)
        timeline_image = self._grab()
        self.assertGreater(_changed_fraction(default_image, timeline_image), 0.01)
        self.assertGreater(_content_fraction(timeline_image), 0.05)

    def test_playback_advances_and_reports_finished(self) -> None:
        finished = []
        on_finished = lambda: finished.append(True)
        self.view.playback_finished.connect(on_finished)
        self.view.play_timeline("sample_全自動_test2", restart=True)
        self.assertTrue(self.view.gl.is_playing)
        QTest.qWait(260)
        self.assertGreater(self.view.gl.timeline_position, 0.0)
        self.view.set_playing(False)
        position = self.view.gl.timeline_position
        QTest.qWait(80)
        self.assertAlmostEqual(self.view.gl.timeline_position, position)

        self.view.set_timeline("sample_00")
        self.view.seek_timeline(95.5)
        self.view.set_playing(True)
        QTest.qWait(180)
        self.assertFalse(self.view.gl.is_playing)
        self.assertTrue(finished)
        self.view.playback_finished.disconnect(on_finished)

    def test_variables_affect_rendering_and_clear(self) -> None:
        default_image = self._grab()
        self.view.set_variable("head_UD", 30.0)
        tilted_image = self._grab()
        self.assertGreater(_changed_fraction(default_image, tilted_image), 0.01)
        self.view.clear_variables()
        restored_image = self._grab()
        self.assertLess(_changed_fraction(default_image, restored_image, threshold=0), 0.001)

    def test_clear_model_restores_hint(self) -> None:
        self.view.clear_model()
        self.assertEqual(self.view.gl.vertex_count, 0)
        self.assertEqual(self.view.gl.draw_calls, 0)
        self.assertTrue(self.view.gl.is_initialized)
        self.assertTrue(self.view.hint_visible)
        self.view.load_model(_model_path())
        self.assertFalse(self.view.hint_visible)


class RawOpenGLTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(sys.argv[:1])

    def test_backend_works_without_a_qwidget(self) -> None:
        surface = QOffscreenSurface()
        surface.setFormat(_surface_format())
        surface.create()
        context = QOpenGLContext()
        context.setFormat(_surface_format())
        self.assertTrue(context.create())
        self.assertTrue(context.makeCurrent(surface))
        framebuffer = QOpenGLFramebufferObject(320, 360)
        self.assertTrue(framebuffer.isValid())
        framebuffer.bind()
        gl = Model()
        try:
            gl.Initialize()
            gl.Resize(320, 360, 1.0)
            gl.LoadModelJson(_model_path())
            gl.SetPlaying(False)
            gl.Draw()
            image = framebuffer.toImage()
            self.assertTrue(gl.is_initialized)
            self.assertEqual(gl.draw_calls, 34)
            self.assertGreater(gl.vertex_count, 0)
            self.assertFalse(image.isNull())
            self.assertGreater(_content_fraction(image), 0.05)

            gl.SetColor((255, 0, 0))
            gl.Draw()
            tinted = framebuffer.toImage()
            self.assertGreater(_changed_fraction(image, tinted), 0.01)

            gl.SetMask(np.array([[True, False]], dtype=bool), rect=(0, 0, 320, 360))
            gl.Draw()
            masked = framebuffer.toImage()
            self.assertEqual(_content_fraction(masked.copy(250, 0, 70, 360)), 0.0)
            gl.SetMask()
            gl.SetColor()
            gl.Draw()
            self.assertLess(_changed_fraction(image, framebuffer.toImage(), threshold=0), 0.001)
        finally:
            gl.Release()
            framebuffer.release()
            context.doneCurrent()


if __name__ == "__main__":
    if "--test" in sys.argv:
        sys.argv.remove("--test")
        result = unittest.main(module=__name__, exit=False)
        raise SystemExit(0 if result.result.wasSuccessful() else 1)
    raise SystemExit(demo_main())
