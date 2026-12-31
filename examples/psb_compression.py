from __future__ import annotations

import sys
from pathlib import Path

from PyQt5.QtCore import QThread, Qt, pyqtSignal
from PyQt5.QtWidgets import (
    QApplication,
    QFileDialog,
    QGridLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

if not __package__:
    root = Path(__file__).resolve().parent.parent
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))

from emote import Compress, Uncompress


def process(source: Path, destination: Path, *, compress: bool) -> str:
    """处理一个 PSB，并返回输出文件路径。

    :param source: 输入 PSB 文件路径
    :param destination: 新输出文件路径
    :param compress: 是否压缩资源块
    :returns: 输出文件路径字符串
    :raises FileExistsError: 输出路径已存在
    :raises FileNotFoundError: 输入路径不是文件
    :raises OSError: 文件操作失败
    :raises PsbError: PSB 不受支持、损坏或无法处理
    """
    source = Path(source)
    destination = Path(destination)
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"输出文件已存在：{destination}")
    if not source.is_file():
        raise FileNotFoundError(f"源文件不存在：{source}")

    output = Compress(source, destination) if compress else Uncompress(source, destination)
    return str(output)


class _ProcessThread(QThread):
    succeeded = pyqtSignal(str, int, int)
    failed = pyqtSignal(str)

    def __init__(self, source: Path, destination: Path, *, compress: bool, parent=None) -> None:
        super().__init__(parent)
        self._source = source
        self._destination = destination
        self._compress = compress

    def run(self) -> None:
        try:
            before = self._source.stat().st_size
            output = process(self._source, self._destination, compress=self._compress)
            after = self._destination.stat().st_size
        except Exception as exc:
            self.failed.emit(f"{type(exc).__name__}: {exc}")
            return
        self.succeeded.emit(output, before, after)


class CompressionWindow(QWidget):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("emote-py PSB 压缩")
        self.resize(560, 260)

        self._source: Path | None = None
        self._thread: _ProcessThread | None = None

        select_source = QPushButton("选择源 PSB")
        select_source.clicked.connect(self._select_source)
        self._source_label = QLabel("未选择")
        self._source_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._source_label.setWordWrap(True)

        self._compress_button = QPushButton("压缩")
        self._compress_button.clicked.connect(lambda: self._start(True))
        self._uncompress_button = QPushButton("还原")
        self._uncompress_button.clicked.connect(lambda: self._start(False))
        self._set_action_enabled(False)

        self._before_value = QLabel("—")
        self._after_value = QLabel("—")
        self._saved_value = QLabel("—")
        self._status = QLabel("请选择源 PSB 文件。")
        self._status.setWordWrap(True)

        sizes = QGridLayout()
        sizes.addWidget(QLabel("处理前"), 0, 0)
        sizes.addWidget(self._before_value, 0, 1)
        sizes.addWidget(QLabel("处理后"), 1, 0)
        sizes.addWidget(self._after_value, 1, 1)
        sizes.addWidget(QLabel("体积变化"), 2, 0)
        sizes.addWidget(self._saved_value, 2, 1)

        actions = QGridLayout()
        actions.addWidget(select_source, 0, 0, 1, 2)
        actions.addWidget(self._source_label, 1, 0, 1, 2)
        actions.addWidget(self._compress_button, 2, 0)
        actions.addWidget(self._uncompress_button, 2, 1)

        layout = QVBoxLayout(self)
        layout.addLayout(actions)
        layout.addLayout(sizes)
        layout.addWidget(self._status)

        self._select_source_button = select_source

    def _set_action_enabled(self, enabled: bool) -> None:
        self._compress_button.setEnabled(enabled)
        self._uncompress_button.setEnabled(enabled)

    def _select_source(self) -> None:
        filename, _ = QFileDialog.getOpenFileName(
            self,
            "选择源 PSB",
            "",
            "PSB 文件 (*.psb);;所有文件 (*)",
        )
        if not filename:
            return
        source = Path(filename)
        if not source.is_file():
            self._show_error(f"源文件不存在：{source}")
            return
        self._source = source
        self._source_label.setText(str(source))
        self._source_label.setToolTip(str(source))
        self._status.setText("已选择源文件，请选择压缩或还原。")
        self._set_action_enabled(True)

    def _start(self, compress: bool) -> None:
        if self._thread is not None:
            return
        if self._source is None:
            self._show_error("请先选择源 PSB 文件。")
            return

        suffix = "_compressed.psb" if compress else "_restored.psb"
        default_name = self._source.with_name(self._source.stem + suffix)
        filename, _ = QFileDialog.getSaveFileName(
            self,
            "选择输出 PSB",
            str(default_name),
            "PSB 文件 (*.psb);;所有文件 (*)",
        )
        if not filename:
            return
        destination = Path(filename)
        if destination.exists() or destination.is_symlink():
            self._show_error(f"输出文件已存在，请选择新文件：{destination}")
            return

        self._set_busy(True)
        self._status.setText("正在压缩…" if compress else "正在还原…")
        thread = _ProcessThread(self._source, destination, compress=compress, parent=self)
        thread.succeeded.connect(self._operation_succeeded)
        thread.failed.connect(self._operation_failed)
        thread.finished.connect(self._operation_finished)
        thread.finished.connect(thread.deleteLater)
        self._thread = thread
        thread.start()

    def _set_busy(self, busy: bool) -> None:
        self._select_source_button.setEnabled(not busy)
        self._set_action_enabled(not busy and self._source is not None)

    def _operation_succeeded(self, output: str, before: int, after: int) -> None:
        self._before_value.setText(f"{before:,} 字节")
        self._after_value.setText(f"{after:,} 字节")
        change = f"减少 {before - after:,} 字节" if before > after else f"增加 {after - before:,} 字节"
        self._saved_value.setText(change if before != after else "未变化")
        self._status.setText(f"成功：已写入 {output}")

    def _operation_failed(self, message: str) -> None:
        self._show_error(f"处理失败：{message}")

    def _operation_finished(self) -> None:
        thread = self.sender()
        if thread is self._thread:
            self._thread = None
        self._set_busy(False)

    def _show_error(self, message: str) -> None:
        self._status.setText(f"错误：{message}")
        QMessageBox.critical(self, "PSB 处理错误", message)

    def closeEvent(self, event) -> None:
        if self._thread is not None:
            self._status.setText("正在处理，请等待完成后再关闭窗口。")
            event.ignore()
            return
        super().closeEvent(event)


def _main() -> int:
    app = QApplication([])
    window = CompressionWindow()
    window.show()
    return app.exec_()


if __name__ == "__main__":
    raise SystemExit(_main())
