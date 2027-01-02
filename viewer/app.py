from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    """启动查看器并运行 Qt 事件循环。

    :param argv: 不含程序名的命令行参数；为 ``None`` 时读取进程参数。
    :returns: Qt 事件循环的退出状态；缺少查看器依赖时返回 1。
    :raises SystemExit: 命令行参数无效或请求显示帮助时由参数解析器抛出。
    """
    parser = argparse.ArgumentParser(prog="EmoteViewer", description="emote-py 的独立 PSB 模型工作台")
    parser.add_argument("model", nargs="?", type=Path, help="要打开的本地 PSB 模型")
    parser.add_argument("--empty", action="store_true", help="启动时不打开附带示例")
    args = parser.parse_args(argv)

    try:
        from PyQt5.QtGui import QSurfaceFormat
        from PyQt5.QtWidgets import QApplication

        from .style import configure_application
        from .viewport import surface_format
        from .window import SAMPLE_MODEL, ViewerWindow
    except ImportError as exc:
        print(f"EmoteViewer 无法启动：{exc}\n请先安装 emote-py 的 viewer 依赖。", file=sys.stderr)
        return 1

    QSurfaceFormat.setDefaultFormat(surface_format())
    app = QApplication(["EmoteViewer"])
    app.setApplicationName("EmoteViewer")
    configure_application(app)
    window = ViewerWindow()
    window.show()
    if args.model is not None:
        window.open_model(args.model)
    elif not args.empty and SAMPLE_MODEL.is_file():
        window.open_model(SAMPLE_MODEL)
    return app.exec_()
