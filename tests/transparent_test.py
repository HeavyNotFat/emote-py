from __future__ import annotations

import unittest
from types import SimpleNamespace
from unittest.mock import patch

from OpenGL.GL import GL_RGBA8
from PyQt5.QtCore import QEvent, QRect, Qt
from PyQt5.QtGui import QKeyEvent
from PyQt5.QtTest import QTest
from PyQt5.QtWidgets import QApplication

from examples import pyqt5_desktop_pet, pyqt5_translucent_background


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
                view = factory()
                windowed = QRect(30, 40, 360, 620)
                view.setGeometry(windowed)
                flags = view.windowFlags()
                cover = self.app.primaryScreen().geometry()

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

    def test_uses_window_screen_and_repeated_fullscreen_does_not_lose_windowed_geometry(self) -> None:
        with patch.object(pyqt5_translucent_background, "EmoteGL"):
            view = pyqt5_translucent_background.EmoteView()
        windowed = QRect(-900, 100, 360, 620)
        cover = QRect(-1280, 0, 1280, 1024)
        view.setGeometry(windowed)

        screen = SimpleNamespace(geometry=lambda: cover)
        with patch.object(view, "windowHandle", return_value=SimpleNamespace(screen=lambda: screen)):
            view.SetFullscreen()
            view.SetFullscreen()
        self.assertEqual(view.geometry(), cover)

        view.SetFullscreen(False)
        view.SetFullscreen(False)
        self.assertEqual(view.geometry(), windowed)
