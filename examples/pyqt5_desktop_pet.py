import sys
from pathlib import Path

from PyQt5.QtGui import QCursor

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

    def paintGL(self) -> None:
        if self.emote_model.mouse_follow_enabled:
            local = self.mapFromGlobal(QCursor.pos())
            self.emote_model.SetMousePosition(local.x(), local.y())
        super().paintGL()


if __name__ == "__main__":
    sys.exit(_run(DesktopPetEmote, "GeMote 桌面宠物"))
