from __future__ import annotations

from PyQt5.QtGui import QColor, QPalette
from PyQt5.QtWidgets import QApplication

STYLE = """
QMainWindow, QDialog { background: #141922; color: #e4eaf2; }
QFrame#masthead { background: #1a202b; border-bottom: 1px solid #303949; }
QLabel#wordmark { color: #ecf3f7; font-size: 19px; font-weight: 700; }
QLabel#brandMark { color: #122825; background: #85e0cb; border-radius: 6px;
                  font-size: 14px; font-weight: 700; padding: 6px; }
QLabel#fileLabel, QLabel#viewportHint { color: #a4b2c5; }
QLabel#emptyTitle { color: #eef4f7; font-size: 25px; font-weight: 700; }
QLabel#emptyDetail { color: #b4c2d2; }
QFrame#canvas, QWidget#emptyCanvas { background: #1a232f; }
QFrame#transport, QFrame#viewportFooter { background: #1a202b; border-top: 1px solid #303949; }
QLabel#sectionTitle { font-size: 14px; font-weight: 700; color: #edf3f8; }
QLabel#hint { color: #a4b2c5; }
QLabel#timecode { color: #c3d0dd; }
QPushButton, QToolButton { background: #232d3b; border: 1px solid #38465b; border-radius: 5px;
                          color: #e9eff7; padding: 5px 9px; min-height: 18px; }
QPushButton:hover, QToolButton:hover { background: #303d50; }
QPushButton:pressed, QToolButton:pressed { background: #394b60; }
QPushButton:focus, QToolButton:focus { border-color: #85e0cb; }
QPushButton#accent { color: #102b27; background: #85e0cb; border-color: #85e0cb; font-weight: 700; }
QPushButton#accent:hover { background: #9defdc; }
QPushButton:disabled, QToolButton:disabled { color: #7c899a; border-color: #313c4d; background: #222a37; }
QTabWidget::pane { border: 1px solid #303949; background: #1a202b; }
QTabBar::tab { color: #b7c4d3; padding: 8px 10px; border-bottom: 2px solid transparent;
               background: #1a202b; }
QTabBar::tab:selected { color: #99ebd8; border-bottom-color: #85e0cb; }
QTabBar::tab:disabled { color: #7c899a; }
QSplitter::handle { background: #303949; width: 5px; }
QLineEdit { padding: 4px 6px; border: 1px solid #38465b; border-radius: 4px; }
QLineEdit:focus { border-color: #85e0cb; }
QGroupBox { margin-top: 9px; padding: 9px 6px 5px; border: 1px solid #323d4e; border-radius: 5px; }
QGroupBox::title { subcontrol-origin: margin; left: 8px; padding: 0 4px; }
QListView, QTableView { selection-background-color: #284d49; selection-color: #f2faf8; }
QHeaderView::section { background: #242c3a; color: #d4deeb; padding: 5px; border: none;
                       border-bottom: 1px solid #38465b; }
QStatusBar { color: #b6c3d4; background: #141922; border-top: 1px solid #303949; }
"""


def configure_application(app: QApplication) -> None:
    """为查看器应用统一的 Fusion 样式、深色调色板和控件样式表。

    :param app: 已创建且要应用主题的 Qt 应用程序。
    """
    app.setStyle("Fusion")
    palette = app.palette()
    for role, color in (
        (QPalette.Window, "#1a202b"), (QPalette.WindowText, "#e4eaf2"),
        (QPalette.Base, "#161d27"), (QPalette.AlternateBase, "#1e2734"),
        (QPalette.Text, "#e4eaf2"), (QPalette.Button, "#232d3b"),
        (QPalette.ButtonText, "#e4eaf2"), (QPalette.Highlight, "#347767"),
        (QPalette.HighlightedText, "#ffffff"), (QPalette.PlaceholderText, "#a4b2c5"),
        (QPalette.ToolTipBase, "#ecf3f7"), (QPalette.ToolTipText, "#17222f"),
    ):
        palette.setColor(role, QColor(color))
    for role in (QPalette.WindowText, QPalette.Text, QPalette.ButtonText):
        palette.setColor(QPalette.Disabled, role, QColor("#7c899a"))
    app.setPalette(palette)
    app.setStyleSheet(STYLE)

