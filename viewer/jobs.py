from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory

from PyQt5.QtCore import QObject, QThread, pyqtSignal

from emote import Compress, Uncompress


class FileJob(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, operation: Callable[[], object], parent: QObject) -> None:
        """创建一个可在后台执行文件操作的 Qt 线程。

        :param operation: 在线程中执行的无参操作，其结果将通过信号传递。
        :param parent: 管理该线程对象生命周期的 Qt 父对象。
        """
        super().__init__(parent)
        self._operation = operation

    def run(self) -> None:
        """执行文件操作，通过 ``succeeded`` 发送结果或通过 ``failed`` 报告异常。"""
        try:
            result = self._operation()
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit(result)


def write_psb(source: Path, destination: Path, *, compress: bool) -> str:
    """压缩或还原到新文件，不覆盖源文件或已有结果。

    :param source: 待压缩或还原的 PSB 文件路径。
    :param destination: 待新建的输出文件路径，父目录须已存在。
    :param compress: 为 ``True`` 时压缩，为 ``False`` 时还原。
    :returns: 包含输出文件名和处理前后字节数的摘要。
    :raises FileExistsError: 目标位置已有文件、目录或符号链接时。
    :raises OSError: 无法读取源文件、在输出目录暂存结果或写入目标文件时。
    :raises PsbError: 输入的 PSB 损坏或不受支持时。
    """
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(f"输出文件已存在，请选择新文件名：{destination}")
    original_size = source.stat().st_size
    with TemporaryDirectory(prefix=".emote-viewer-", dir=destination.parent) as directory:
        staged = Path(directory) / "output.psb"
        (Compress if compress else Uncompress)(source, staged)
        # 库允许覆盖指定目标；Viewer 用独占创建，避免选择目标后同名文件恰好出现时覆盖它。
        with staged.open("rb") as reader:
            writer = destination.open("xb")
            try:
                with writer:
                    copyfileobj(reader, writer, length=1 << 20)
            except OSError:
                destination.unlink(missing_ok=True)
                raise
    return f"{destination.name}   ·   {original_size:,} → {destination.stat().st_size:,} 字节"
