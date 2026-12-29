from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from OpenGL.GL import GL_RGBA8
from PyQt5.QtCore import QEvent, QRect, Qt
from PyQt5.QtGui import QKeyEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from examples import _qt_transparent_window, pyqt5_desktop_pet, pyqt5_translucent_background


class TransparentWindowTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.app = QApplication.instance() or QApplication(["transparent_test", "-platform", "offscreen"])

    def test_f11_covers_screen_without_switching_away_from_the_alpha_window(self) -> None:
        for module, factory in (
            (pyqt5_translucent_background, pyqt5_translucent_background.EmoteView),
            (pyqt5_desktop_pet, pyqt5_desktop_pet.DesktopPetEmote),
        ):
            with self.subTest(view=factory.__name__), patch.object(module, "EmoteGL"):
                with patch.object(factory, "showFullScreen"):
                    view = factory()
                windowed = QRect(30, 40, 360, 620)
                view.setGeometry(windowed)
                flags = view.windowFlags()
                cover = self.app.primaryScreen().geometry()

                with patch.object(_qt_transparent_window, "sys", SimpleNamespace(platform="linux")):
                    QTest.keyClick(view, Qt.Key_F11)
                self.assertEqual(view.geometry(), cover)
                self.assertFalse(view.isFullScreen())
                self.assertEqual(view.windowFlags(), flags)
                self.assertTrue(view.testAttribute(Qt.WA_TranslucentBackground))
                self.assertEqual(view.format().alphaBufferSize(), 8)
                self.assertEqual(view.textureFormat(), GL_RGBA8)

                repeat = QKeyEvent(QEvent.KeyPress, Qt.Key_F11, Qt.NoModifier, "", True)
                self.app.sendEvent(view, repeat)
                self.assertEqual(view.geometry(), cover)

                QTest.keyClick(view, Qt.Key_F11)
                self.assertEqual(view.geometry(), windowed)

    def test_windows_near_fullscreen_leaves_a_pixel_and_restores_window_bounds(self) -> None:
        with patch.object(pyqt5_translucent_background, "EmoteGL"):
            view = pyqt5_translucent_background.EmoteView()
        windowed = QRect(-900, 100, 360, 620)
        cover = QRect(-1280, 0, 1280, 1024)
        view.setGeometry(windowed)

        screen = SimpleNamespace(geometry=lambda: cover)
        with (
            patch.object(_qt_transparent_window, "sys", SimpleNamespace(platform="win32")),
            patch.object(view, "windowHandle", return_value=SimpleNamespace(screen=lambda: screen)),
            patch.object(view, "show") as show,
        ):
            view.showFullScreen()
            view.SetFullscreen()
        show.assert_called_once_with()
        self.assertEqual(view.geometry(), QRect(-1280, 0, 1280, 1023))
        self.assertFalse(view.isFullScreen())

        view.SetFullscreen(False)
        view.SetFullscreen(False)
        self.assertEqual(view.geometry(), windowed)
