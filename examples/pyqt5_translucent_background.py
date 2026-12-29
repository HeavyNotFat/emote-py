import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if __package__:
    from ._qt_transparent_window import _TransparentEmoteWindow, _run
else:
    if str(ROOT) not in sys.path:
        sys.path.insert(0, str(ROOT))
    from _qt_transparent_window import _TransparentEmoteWindow, _run

from emote import EmoteGL

MODEL_PATH = ROOT / "examples" / "chara.psb"


class EmoteView(_TransparentEmoteWindow):
    def __init__(self, parent=None) -> None:
        super().__init__(EmoteGL(MODEL_PATH, background=None, timeline="待機ループ00"), parent)
        self.setWindowTitle("emote-py translucent background")


if __name__ == "__main__":
    sys.exit(_run(EmoteView, "GeMote 透明背景示例", (360, 620)))
