import os
os.environ['QT_QPA_PLATFORM'] = 'offscreen'
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

from PyQt5.QtCore import Qt, QPoint, QRect
from PyQt5.QtTest import QTest
from ui import QApplication, Store, Window, now
from overlay import place, BUBBLE, CARD
from window_target import Target, matches_player, screen_rect, MonitorInfo, W, Foreground
from test_desktop import sample, track


class GeometryTests(unittest.TestCase):
    def test_locations(self):
        for width, height in [(152, 58), (352, 500), (372, 468), (800, 640), (1280, 960), (3840, 2160)]:
            a = QRect(-width, 25, width, height)
            for x in [None, 0, .2, .5, 1]:
                for y in [None, 0, .5, .99, 1]:
                    b, p = place(a, x, y)
                    self.assertTrue(a.contains(b))
                    if width >= CARD[0]+16 and height >= CARD[1]+16:
                        self.assertTrue(a.contains(p))
                        if width > 800:
                            self.assertFalse(b.intersects(p))
                    else:
                        self.assertIsNone(p)

    def test_dpi_and_work_area(self):
        m = MonitorInfo()
        m.device = 'DISPLAY2'
        m.monitor = W.RECT(-1920, 0, 0, 1080)
        screen = Mock()
        screen.name.return_value = 'DISPLAY2'
        screen.devicePixelRatio.return_value = 1.5
        screen.geometry.return_value = QRect(-1920, 0, 1280, 720)
        screen.availableGeometry.return_value = QRect(-1920, 0, 1280, 690)
        client = W.RECT(-1770, 150, 100, 1080)
        self.assertEqual(screen_rect(client, m, [screen]), QRect(-1820, 100, 1180, 590))
        self.assertEqual(screen_rect(client, m, []), QRect())

    def test_process_match(self):
        for name in ['Яндекс Музыка.exe', 'Yandex_Music.EXE', 'YandexMusic.exe', 'Yandex Music.exe']:
            self.assertTrue(matches_player('D:/Приложения/'+name))
        for name in ['Yandex.exe', 'Music.exe', 'YandexMusicHelper.exe', 'firefox.exe', '']:
            self.assertFalse(matches_player(name))
        self.assertTrue(matches_player(r'D:\A\custom.exe', 'd:/a/Custom.exe'))
        self.assertFalse(matches_player('YandexMusic.exe', 'D:/A/Custom.exe'))

    def test_foreground_logic_with_simulated_win32(self):
        fg = Foreground.__new__(Foreground)
        fg.active = lambda: 2**38
        fg.visible = lambda h: True
        fg.minimized = lambda h: False
        fg.owner = lambda h, p: setattr(p._obj, 'value', 12345)
        fg.executable = lambda h, pid: 'Яндекс Музыка.exe'
        def client(h, r):
            r._obj.right, r._obj.bottom = 1000, 800
            return True
        def pos(h, p):
            p._obj.x, p._obj.y = 25, 30
            return True
        def info(h, m):
            m._obj.device = 'screen1'
            return True
        fg.client, fg.to_screen, fg.info = client, pos, info
        fg.monitor = lambda h, mode: 4
        s = Mock()
        s.name.return_value = 'screen1'
        s.geometry.return_value = s.availableGeometry.return_value = QRect(0, 0, 1600, 900)
        s.devicePixelRatio.return_value = 1
        self.assertEqual(fg.read([s]).area, QRect(25, 30, 1000, 800))
        self.assertIsNone(fg.read([s], 'Example.exe'))
        fg.minimized = lambda h: True
        self.assertIsNone(fg.read([s]))


class OverlayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setStyle('Fusion')

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/'db.sqlite3'
        self.window = Window(Store(self.path), False)
        self.addCleanup(self.window.close)
        self.o = self.window.overlay
        self.source = self.o.source = Mock()
        self.target = Target(10, 'YandexMusic.exe', QRect(0, 0, 1280, 900))
        self.source.read.return_value = self.target
        self.o.tick()
        self.app.processEvents()

    def click(self, widget):
        QTest.mouseClick(widget, Qt.LeftButton)
        self.app.processEvents()

    def test_year_current_and_favorite(self):
        w = self.window
        start = now() - timedelta(seconds=45)
        for i in range(0, 45, 5):
            w.agent.observe(track(), start + timedelta(seconds=i))
        w.reload()
        self.click(self.o.bubble)
        panel = self.o.panel
        self.click(panel.period_buttons[3])
        self.click(panel.tabs[2])
        self.assertEqual(panel.period, 'year')
        self.assertEqual(panel.stats['current']['track_rank'], 1)
        self.assertEqual(panel.stats['current']['artist_rank'], 1)
        self.click(panel.like)
        self.assertTrue(panel.stats['liked'])
        self.click(panel.like)
        self.assertFalse(panel.stats['liked'])

    def test_mouse_activation(self):
        import ctypes
        from PyQt5.QtCore import QByteArray
        msg = W.MSG()
        msg.message = 0x0021
        with patch('overlay.sys.platform', 'win32'):
            for widget in (self.o.panel, self.o.bubble):
                result = widget.nativeEvent(QByteArray(b'windows_generic_MSG'), ctypes.addressof(msg))
                self.assertEqual(result, (True, 3))

    def test_toggle_and_hide(self):
        b, p = self.o.bubble, self.o.panel
        self.assertTrue(b.isVisible())
        self.assertFalse(p.isVisible())
        self.assertTrue(p.windowFlags() & Qt.WindowDoesNotAcceptFocus)
        self.click(b)
        self.assertTrue(p.isVisible())
        self.assertEqual(p.stats['listens'], 0)
        self.click(p.close_btn)
        self.assertFalse(p.isVisible())
        self.click(b)
        self.click(b)
        self.assertFalse(p.isVisible())
        self.click(b)
        self.source.read.return_value = None
        self.o.tick()
        self.assertFalse(b.isVisible() or p.isVisible())
        self.source.read.return_value = self.target
        self.o.tick()
        self.assertTrue(b.isVisible())
        self.assertFalse(p.isVisible())

    def test_click_survives_windows_focus_gap(self):
        o = self.o
        fg = o.source = Foreground.__new__(Foreground)
        fg.active = Mock(return_value=None)
        fg.visible = Mock(return_value=True)
        fg.minimized = Mock(return_value=False)
        fg.owner = lambda h, p: setattr(p._obj, 'value', 12345)
        fg.executable = lambda h, pid: 'YandexMusic.exe' if h == self.target.hwnd else 'Other.exe'
        fg.client = fg.to_screen = fg.info = Mock(return_value=True)
        fg.monitor = Mock(return_value=1)
        with patch('window_target.screen_rect', return_value=self.target.area):
            QTest.mousePress(o.bubble, Qt.LeftButton)
            o.tick()
            self.assertTrue(o.bubble.isVisible())
            QTest.mouseRelease(o.bubble, Qt.LeftButton)
            o.tick()
            self.assertTrue(o.panel.isVisible())
            fg.active.return_value = int(o.panel.winId())
            o.tick()
            self.assertTrue(o.panel.isVisible())
            fg.active.return_value = 918273
            o.tick()
            self.assertFalse(o.panel.isVisible() or o.bubble.isVisible())
            fg.active.return_value = None
            o.tick()
            self.assertIsNone(o.target)
            fg.active.return_value = self.target.hwnd
            o.tick()
            self.assertTrue(o.bubble.isVisible())
            fg.active.return_value = None
            fg.minimized.return_value = True
            o.tick()
            self.assertFalse(o.bubble.isVisible())

    def test_stats_and_full_view(self):
        w = self.window
        w.db.ingest(sample())
        w.reload()
        self.click(self.o.bubble)
        self.click(self.o.panel.period_buttons[-1])
        self.click(self.o.panel.tabs[1])
        self.assertEqual(self.o.panel.stats['top_tracks'][0]['title'], 'Море')
        self.assertEqual(self.o.panel.stats['listens'], 1)
        w.device.setCurrentIndex(1)
        w.period.setCurrentIndex(0)
        self.assertEqual(self.o.panel.period, 'all')
        self.click(self.o.panel.link)
        self.assertEqual(w.device.currentIndex(), 0)
        self.assertEqual(w.period.currentText(), 'Всё время')
        self.assertEqual(w.kpis[1].text(), '1')
        self.assertFalse(self.o.panel.isVisible())

    def test_playing_updates_and_pause(self):
        w = self.window
        self.click(self.o.bubble)
        self.o.select('all', 0)
        t = now()-timedelta(seconds=80)
        for i in range(0, 30, 5):
            w.agent.observe(track(), t+timedelta(seconds=i))
        w.pending = True
        w.pulse()
        self.assertEqual(self.o.panel.stats['listens'], 0)
        w.agent.observe(track(), t+timedelta(seconds=30))
        w.pulse()
        self.assertEqual(self.o.panel.stats['listens'], 1)
        w.agent.observe(track(state='PAUSED'), t+timedelta(seconds=32))
        w.pending = True
        w.pulse()
        self.assertEqual(self.o.panel.stats['listened_ms'], 32000)
        self.assertEqual(len(list(w.db.rows())), 2)

    def test_drag_persistence_and_reset(self):
        b = self.o.bubble
        QTest.mousePress(b, Qt.LeftButton, pos=QPoint(10, 10))
        from PyQt5.QtGui import QMouseEvent
        from PyQt5.QtCore import QEvent, QPointF
        event = QMouseEvent(QEvent.MouseMove, QPointF(10, 10), QPointF(130, 180),
                            Qt.NoButton, Qt.LeftButton, Qt.NoModifier)
        QApplication.sendEvent(b, event)
        QTest.mouseRelease(b, Qt.LeftButton, pos=QPoint(10, 10))
        self.assertEqual(b.pos(), QPoint(120, 170))
        self.assertFalse(self.o.panel.isVisible())
        self.o.select('month', 1)
        self.o.settings.sync()
        other = Window(Store(self.path), False)
        self.addCleanup(other.close)
        other.overlay.source = self.source
        other.overlay.tick()
        self.assertEqual(other.overlay.bubble.pos(), b.pos())
        self.assertEqual((other.overlay.period, other.overlay.rank), ('month', 1))
        other.overlay.reset()
        other.overlay.tick()
        self.assertNotEqual(other.overlay.bubble.pos(), b.pos())

    def test_resize_and_manual_binding(self):
        o = self.o
        self.click(o.bubble)
        self.source.read.return_value = Target(10, 'YandexMusic.exe', QRect(50, 0, 300, 180))
        o.tick()
        self.assertFalse(o.panel.isVisible())
        self.assertTrue(o.target.area.contains(o.bubble.geometry()))
        self.click(o.bubble)
        self.assertTrue(self.window.isVisible())
        with patch('overlay.time.monotonic', return_value=100):
            o.capture()
            self.assertFalse(o.bubble.isVisible())
        self.source.read.return_value = Target(20, 'X:/Player.exe', self.target.area)
        with patch('overlay.time.monotonic', return_value=106):
            o.tick()
        self.assertEqual(o.bound, 'X:/Player.exe')
        self.assertTrue(o.bubble.isVisible())
        o.switch.click()
        self.assertFalse(o.bubble.isVisible() or o.timer.isActive())

    def test_preview_follows_period(self):
        w = self.window
        w.show()
        w.navigate(5)
        self.app.processEvents()
        self.assertTrue(self.o.preview.isVisible())
        self.click(self.o.preview.period_buttons[1])
        self.assertEqual(self.o.preview.period, 'week')
        self.click(self.o.bubble)
        self.assertEqual(self.o.panel.period, 'week')
        self.click(self.o.preview.link)
        self.assertEqual(w.stack.currentIndex(), 0)
        self.assertEqual(w.period.currentText(), 'Неделя')
