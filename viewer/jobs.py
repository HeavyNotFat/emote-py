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
        super().__init__(parent)
        self._operation = operation

    def run(self) -> None:
        try:
            result = self._operation()
        except Exception as exc:
            self.failed.emit(str(exc))
        else:
            self.succeeded.emit(result)


def write_psb(source: Path, destination: Path, *, compress: bool) -> str:
    """压缩或还原到新文件，不覆盖源文件或已有结果。

    :param source: 输入 PSB
    :param destination: 新建的输出文件
    :param compress: True 压缩，False 还原
    :returns: 输出路径和处理前后的字节数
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
