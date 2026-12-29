import sys
from pathlib import Path

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QCursor, QWheelEvent, QKeyEvent

ROOT = Path(__file__).resolve().parent.parent
if __package__:
    from ._qt_transparent_window import _TransparentEmoteWindow, _run
else:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from _qt_transparent_window import _TransparentEmoteWindow, _run

from emote import EmoteGL

MODEL_PATH = ROOT / "examples" / "chara.psb"


class DesktopPetEmote(_TransparentEmoteWindow):
    def __init__(self, parent=None) -> None:
        emote = EmoteGL(
            MODEL_PATH, timeline="待機ループ00", mouse_follow=True, blink=True, physics=True, background=None,
        )
        super().__init__(emote, parent)
        self.setWindowTitle("emote-py for desktop pet")
        self.showFullScreen()

        self.is_ctrl_pressed = False

    def paintGL(self) -> None:
        if self.emote_model.mouse_follow_enabled:
            local = self.mapFromGlobal(QCursor.pos())
            self.emote_model.SetMousePosition(local.x(), local.y())
        super().paintGL()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Left:
            self.is_ctrl_pressed = True
        super().keyPressEvent(event)

    def keyReleaseEvent(self, event, /):
        if self.is_ctrl_pressed and event.key() == Qt.Key_Left:
            self.is_ctrl_pressed = False
        super().keyReleaseEvent(event)

    def wheelEvent(self, event: QWheelEvent) -> None:
        if event.angleDelta().y() > 0:
            self.emote_model.SetScale(self.emote_model.scale + 0.01)
        else:
            self.emote_model.SetScale(self.emote_model.scale - 0.01)
        super().wheelEvent(event)


if __name__ == "__main__":
    sys.exit(_run(DesktopPetEmote, "GeMote 桌面宠物"))
