from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PyQt5.QtCore import QIODevice, QSaveFile, QTimer, Qt, pyqtSlot
from PyQt5.QtGui import QCloseEvent, QDragEnterEvent, QDropEvent, QKeySequence
from PyQt5.QtWidgets import (
    QAction, QFileDialog, QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox,
    QPushButton, QScrollArea, QSizePolicy, QSplitter, QStackedWidget, QTabWidget,
    QVBoxLayout, QWidget,
)

from emote import Model

from .appearance import AppearancePanel, PartsPanel
from .audio import AudioPanel
from .effects import EffectsPanel
from .jobs import FileJob, write_psb
from .parameters import ParameterPanel
from .playback import MotionPanel, TimelineBar
from .viewport import PREVIEW_BACKGROUND, ModelViewport

SAMPLE_MODEL = Path(__file__).resolve().parent.parent / "examples" / "chara.psb"


class ViewerWindow(QMainWindow):
    def __init__(self) -> None:
        """创建查看器主窗口并启动预览和检查器的刷新定时器。"""
        super().__init__()
        self.setWindowTitle("EmoteViewer · emote-py")
        self.resize(1240, 820)
        self.setMinimumSize(760, 570)
        self.setAcceptDrops(True)
        self._job: FileJob | None = None
        self._job_success: Callable[[object], None] | None = None

        self.viewport = ModelViewport()
        self.parameters = ParameterPanel()
        self.motions = MotionPanel()
        self.effects = EffectsPanel()
        self.appearance = AppearancePanel()
        self.parts = PartsPanel()
        self.audio = AudioPanel()
        self.transport = TimelineBar()
        self._file_label = QLabel("未加载模型")
        self._file_label.setTextFormat(Qt.PlainText)
        self._file_label.setObjectName("fileLabel")
        self._file_label.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self._pointer = QLabel("单击预览可检测命中")
        self._pointer.setObjectName("viewportHint")
        self._stats = QLabel("未加载")
        self.statusBar().addPermanentWidget(self._stats)
        self._file_actions: list[QAction] = []

        self.tabs = QTabWidget()
        self.tabs.setObjectName("inspectorTabs")
        self.tabs.setMinimumWidth(335)
        self.tabs.setDocumentMode(True)
        for title, panel in (
            ("参数", self.parameters), ("动作", self.motions), ("效果", self.effects),
            ("外观", self._scroll(self.appearance)), ("部件", self.parts), ("口型", self._scroll(self.audio)),
        ):
            self.tabs.addTab(panel, title)

        self._canvas = QStackedWidget()
        self._canvas.setObjectName("canvas")
        self._empty_canvas = self._make_empty()
        self._canvas.addWidget(self._empty_canvas)
        self._canvas.addWidget(self.viewport)
        work = QSplitter(Qt.Horizontal)
        work.setChildrenCollapsible(False)
        work.addWidget(self._make_stage())
        work.addWidget(self.tabs)
        work.setStretchFactor(0, 2)
        work.setStretchFactor(1, 1)
        work.setSizes((820, 420))

        body = QWidget()
        layout = QVBoxLayout(body)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._make_header())
        layout.addWidget(work, 1)
        self.setCentralWidget(body)
        self._make_menus()

        self.viewport.pointer_text.connect(self._pointer.setText)
        self.viewport.view_changed.connect(self.appearance.refresh_view)
        self.viewport.render_failed.connect(self._report)
        self.transport.play_requested.connect(self.motions.play_selected)
        self.motions.changed.connect(self.transport.refresh)
        self.effects.hover_probe_changed.connect(self._enable_probe)
        self.effects.touch_changed.connect(self._enable_touch)
        for changed in (self.parameters.parameter_changed, self.motions.changed, self.effects.changed,
                        self.appearance.changed, self.parts.changed, self.transport.changed):
            changed.connect(self.viewport.update)
        for panel in (self.parameters, self.appearance, self.parts, self.audio):
            panel.message.connect(self._report)

        self._timer = QTimer(self)
        self._timer.setTimerType(Qt.PreciseTimer)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self._timer.start()
        self._inspector_timer = QTimer(self)
        self._inspector_timer.setInterval(120)
        self._inspector_timer.timeout.connect(self._refresh_inspector)
        self._inspector_timer.start()
        self._sync_actions()

    @property
    def model(self) -> Model | None:
        """获取视口当前绑定的模型。

        :returns: 当前模型运行时；尚未加载时为 ``None``。
        """
        return self.viewport.emote

    @property
    def busy(self) -> bool:
        """提供用于限制文件操作和窗口关闭的任务状态。

        :returns: 后台文件任务尚未清理时为 ``True``。
        """
        return self._job is not None

    def open_model(self, path: str | Path) -> bool:
        """在后台准备 CPU 侧模型，成功后才切换正在查看的模型。

        加载失败由窗口报告，不会卸载当前模型。

        :param path: 要打开的本地 PSB 路径，支持展开开头的 ``~``。
        :returns: 成功启动后台任务时为 ``True``；窗口已有文件任务时为 ``False``。
        :raises RuntimeError: 无法展开路径中的用户主目录时。
        """
        path = Path(path).expanduser()
        previous = self.model
        settings = {} if previous is None else {
            "physics": previous.physics_enabled,
            "physics_precision": previous.physics_precision,
            "physics_depth": previous.physics_depth,
            "blink": previous.blink_enabled,
            "mouse_follow": previous.mouse_follow_enabled,
        }
        breathe = previous is not None and previous.auto_breath_enabled

        def prepare() -> Model:
            model = Model(path, background=PREVIEW_BACKGROUND, **settings)
            model.SetAutoBreathEnable(breathe)
            model.StopAllMotions()
            return model

        return self._start_job(f"正在打开 {path.name}…", prepare, self._load_ready)

    def clear_model(self) -> None:
        """卸载当前模型；后台文件任务尚未结束时保留现有模型。"""
        if not self.busy:
            self._replace_model(None)
            self._report("已卸载模型")

    def _report(self, message: str) -> None:
        self.statusBar().showMessage(message, 8000)

    @staticmethod
    def _scroll(panel: QWidget) -> QScrollArea:
        scroll = QScrollArea()
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidgetResizable(True)
        scroll.setWidget(panel)
        return scroll

    def _make_header(self) -> QWidget:
        header = QFrame()
        header.setObjectName("masthead")
        brand = QLabel("EM")
        brand.setObjectName("brandMark")
        wordmark = QLabel("EmoteViewer")
        wordmark.setObjectName("wordmark")
        self._open_button = QPushButton("打开 PSB…")
        self._open_button.setObjectName("accent")
        self._open_button.clicked.connect(self._choose_model)
        self._fit_button = QPushButton("适应窗口")
        self._fit_button.clicked.connect(self.viewport.fit)
        self._capture_button = QPushButton("保存截图…")
        self._capture_button.clicked.connect(self._capture)
        row = QHBoxLayout(header)
        row.setContentsMargins(12, 8, 12, 8)
        row.setSpacing(9)
        for widget in (brand, wordmark):
            row.addWidget(widget)
        row.addWidget(self._file_label, 1)
        for widget in (self._open_button, self._fit_button, self._capture_button):
            row.addWidget(widget)
        return header

    def _make_empty(self) -> QWidget:
        panel = QFrame()
        panel.setObjectName("emptyCanvas")
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(30, 22, 30, 22)
        layout.setSpacing(12)
        layout.addStretch(1)
        title = QLabel("打开 E-mote 模型")
        title.setObjectName("emptyTitle")
        detail = QLabel("选择本地 PSB 文件，或把文件拖进此窗口。")
        detail.setObjectName("emptyDetail")
        detail.setWordWrap(True)
        self._empty_button = QPushButton("选择 PSB…")
        self._empty_button.setObjectName("accent")
        self._empty_button.clicked.connect(self._choose_model)
        for widget in (title, detail, self._empty_button):
            layout.addWidget(widget, 0, Qt.AlignHCenter)
        layout.addStretch(1)
        return panel

    def _make_stage(self) -> QWidget:
        stage = QWidget()
        footer = QFrame()
        footer.setObjectName("viewportFooter")
        row = QHBoxLayout(footer)
        row.setContentsMargins(12, 4, 12, 4)
        row.addWidget(self._pointer, 1)
        hint = QLabel("滚轮缩放   ·   左键拖动   ·   双击复位")
        hint.setObjectName("viewportHint")
        row.addWidget(hint)

        layout = QVBoxLayout(stage)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self._canvas, 1)
        layout.addWidget(footer)
        layout.addWidget(self.transport)
        return stage

    def _action(self, title: str, callback: Callable[[], None], shortcut: str = "") -> QAction:
        action = QAction(title, self)
        action.triggered.connect(callback)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
        return action

    def _make_menus(self) -> None:
        file = self.menuBar().addMenu("文件(&F)")
        self._open_action = self._action("打开模型…", self._choose_model, "Ctrl+O")
        self._sample_action = self._action("打开附带示例", lambda: self.open_model(SAMPLE_MODEL))
        self._reload_action = self._action("重新加载模型", self._reload, "Ctrl+R")
        self._clear_action = self._action("卸载模型", self.clear_model, "Ctrl+Shift+W")
        self._capture_action = self._action("保存预览截图…", self._capture, "Ctrl+Shift+S")
        file.addActions([self._open_action, self._sample_action, self._reload_action, self._clear_action])
        file.addSeparator()
        file.addAction(self._capture_action)
        file.addSeparator()
        file.addAction(self._action("退出", self.close, "Ctrl+Q"))

        view = self.menuBar().addMenu("预览(&V)")
        self._fit_action = self._action("适应窗口", self.viewport.fit, "F")
        self._info_action = self._action("模型信息…", self._model_info)
        view.addActions([self._fit_action, self._action("切换全屏", self._fullscreen, "F11"), self._info_action])

        tools = self.menuBar().addMenu("PSB 工具(&T)")
        self._file_actions.extend([
            self._action("压缩资源…", lambda: self._transform_psb(True)),
            self._action("还原压缩…", lambda: self._transform_psb(False)),
        ])
        tools.addActions(self._file_actions)

    def _start_job(self, message: str, operation: Callable[[], object], done: Callable[[object], None]) -> bool:
        if self.busy:
            return False
        self._job = FileJob(operation, self)
        self._job_success = done
        self._job.succeeded.connect(self._job_done)
        self._job.failed.connect(self._job_failed)
        self._job.finished.connect(self._job_finished)
        self._sync_actions()
        self.statusBar().showMessage(message)
        self._job.start()
        return True

    @pyqtSlot(object)
    def _job_done(self, result: object) -> None:
        if self._job_success is not None:
            self._job_success(result)

    @pyqtSlot(str)
    def _job_failed(self, error: str) -> None:
        self._report(f"文件操作失败：{error}")

    @pyqtSlot()
    def _job_finished(self) -> None:
        if self._job is not None:
            self._job.deleteLater()
        self._job = self._job_success = None
        self._sync_actions()

    def _load_ready(self, result: object) -> None:
        if isinstance(result, Model):
            self._replace_model(result)
            self._report("模型已打开；请选择一个参数或动作开始调试。")

    def _replace_model(self, model: Model | None) -> None:
        self.audio.set_model(None)
        self.viewport.set_model(model)
        self._canvas.setCurrentWidget(self.viewport if model is not None else self._empty_canvas)
        for panel in (self.parameters, self.motions, self.effects, self.appearance, self.parts, self.transport):
            panel.set_model(model)
        if model is not None:
            self.audio.set_model(model)
        path = self._current_path()
        self._file_label.setText(path.name if path is not None else "未加载模型")
        self._file_label.setToolTip(str(path) if path is not None else "")
        self._pointer.setText("单击预览可检测命中")
        self._sync_actions()
        self._refresh_inspector()

    def _sync_actions(self) -> None:
        has_model = self.model is not None
        for control in (self._open_action, self._open_button, self._empty_button, *self._file_actions):
            control.setEnabled(not self.busy)
        self._sample_action.setEnabled(not self.busy and SAMPLE_MODEL.is_file())
        self._reload_action.setEnabled(has_model and not self.busy)
        self._clear_action.setEnabled(has_model and not self.busy)
        for control in (self._fit_action, self._fit_button, self._info_action,
                        self._capture_button, self._capture_action, self.tabs):
            control.setEnabled(has_model)

    def _current_path(self) -> Path | None:
        model = self.model
        return model.model.path if model is not None and model.model is not None else None

    def _choose_model(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "打开 PSB 模型", str(self._current_path() or SAMPLE_MODEL.parent), "PSB 模型 (*.psb);;所有文件 (*)",
        )
        if path:
            self.open_model(path)

    def _reload(self) -> None:
        if (path := self._current_path()) is not None:
            self.open_model(path)

    def _tick(self) -> None:
        model = self.model
        if model is None or not self.isVisible() or self.isMinimized():
            return
        was_playing = model.is_playing
        model.Update()
        if was_playing and not model.is_playing and self.motions.repeat_finished:
            model.SetPlaying(True)
        self.transport.refresh()
        self.viewport.update()

    def _refresh_inspector(self) -> None:
        if self.model is None:
            self._stats.setText("未加载")
            return
        if self.parameters.isVisible():
            self.parameters.refresh()
        if self.effects.isVisible():
            self.effects.refresh()
        if self.parts.isVisible():
            self.parts.refresh()
        if (stats := self.model.Stats()) is not None:
            atlases, batches, vertices, elapsed = stats
            self._stats.setText(f"{atlases} 图集   ·   {batches} 批次   ·   {vertices:,} 顶点   ·   CPU {elapsed:.1f} ms")

    def _enable_probe(self, value: bool) -> None:
        self.viewport.hover_hit_test = value

    def _enable_touch(self, value: bool) -> None:
        self.viewport.touch_motion = value

    def _fullscreen(self) -> None:
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def _model_info(self) -> None:
        if self.model is None or self.model.model is None:
            return
        asset = self.model.model
        text = [str(asset.path), "", f"规范：{asset.spec or '未声明'}",
                f"基础运动：{asset.base_chara} / {asset.base_motion}", f"时间轴：{len(asset.timelines)} 条"]
        text.extend(f"图集 {index}：{atlas.width} × {atlas.height}" for index, atlas in enumerate(asset.atlases, 1))
        dialog = QMessageBox(self)
        dialog.setWindowTitle("模型信息")
        dialog.setTextFormat(Qt.PlainText)
        dialog.setText("\n".join(text))
        dialog.exec_()

    def _capture(self) -> None:
        image = self.viewport.capture()
        if image.isNull():
            self._report("没有可保存的预览；请检查模型和 OpenGL 上下文。")
            return
        source = self._current_path()
        path, _ = QFileDialog.getSaveFileName(
            self, "保存预览截图", str(source.with_suffix(".png")) if source is not None else "preview.png", "PNG 图片 (*.png)",
        )
        if not path:
            return
        output = QSaveFile(path)
        if output.open(QIODevice.WriteOnly):
            if image.save(output, "PNG") and output.commit():
                self._report(f"截图已保存：{Path(path).name}")
                return
            output.cancelWriting()
        self._report(f"无法保存截图：{Path(path).name}")

    def _transform_psb(self, compress: bool) -> None:
        if self.busy:
            return
        title = "压缩 PSB" if compress else "还原 PSB"
        src, _ = QFileDialog.getOpenFileName(
            self, f"{title} · 选择源文件", str(self._current_path() or SAMPLE_MODEL.parent), "PSB 文件 (*.psb)",
        )
        if not src:
            return
        source = Path(src)
        suffix = ".packed.psb" if compress else ".restored.psb"
        dst, _ = QFileDialog.getSaveFileName(
            self, f"{title} · 另存为新文件", str(source.with_suffix(suffix)), "PSB 文件 (*.psb)",
            options=QFileDialog.DontConfirmOverwrite,
        )
        if dst:
            self._start_job(f"正在处理 {source.name}…", lambda: write_psb(source, Path(dst), compress=compress),
                            lambda result: self._report(f"处理完成：{result}"))

    @staticmethod
    def _dropped_path(event: QDragEnterEvent | QDropEvent) -> Path | None:
        urls = event.mimeData().urls()
        if len(urls) == 1 and urls[0].isLocalFile():
            path = Path(urls[0].toLocalFile())
            if path.suffix.lower() == ".psb":
                return path
        return None

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:
        """仅在窗口空闲且拖入单个本地 PSB 文件时接受拖放。

        :param event: Qt 提供的拖入事件，用于读取所拖文件的地址。
        """
        if not self.busy and self._dropped_path(event) is not None:
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def dropEvent(self, event: QDropEvent) -> None:
        """尝试在后台打开拖入的 PSB，并仅在任务启动后接受放下操作。

        :param event: Qt 提供的放下事件，用于读取所拖文件的地址。
        """
        if (path := self._dropped_path(event)) is not None and self.open_model(path):
            event.setDropAction(Qt.CopyAction)
            event.accept()

    def closeEvent(self, event: QCloseEvent) -> None:
        """文件任务尚未结束时拒绝关闭，否则停止刷新并清理音频和渲染资源。

        :param event: Qt 提供的关闭事件；窗口忙时将忽略该事件。
        """
        if self.busy:
            self._report("文件任务正在运行，请等待完成后再关闭。")
            event.ignore()
            return
        self._timer.stop()
        self._inspector_timer.stop()
        self.audio.shutdown()
        self.viewport.release_gl()
        super().closeEvent(event)
