"""Non-activating player overlay and a reusable inline preview."""
import ctypes
from ctypes import wintypes
import math
import ntpath
import sys
import time

from PyQt5.QtCore import Qt, QPoint, QRect, QRectF, QSettings, QTimer, QObject, pyqtSignal
from PyQt5.QtGui import QPainter, QColor, QFont, QPen, QLinearGradient
from PyQt5.QtWidgets import QApplication, QWidget, QPushButton

from window_target import Foreground

MINT = '#64e6bb'
LIGHT = '#f6f7fc'
GRAY = '#a4afc4'
DARK = '#12151f'
LINE = '#2c3343'
PERIODS = [('Сегодня', 'day'), ('Неделя', 'week'), ('Месяц', 'month'), ('Год', 'year'), ('Всё', 'all')]
BUBBLE = (136, 42)
CARD = (356, 452)
FLAGS = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus


def clamp(x, low, high):
    return min(max(low, x), high)


def place(area, x, y):
    """Use a normalized saved anchor or a default above the playback controls."""
    left, top = area.left() + 8, area.top() + 8
    dx = max(0, area.width() - 16 - BUBBLE[0])
    dy = max(0, area.height() - 16 - BUBBLE[1])
    px = left + round(dx * x) if x is not None else left + max(0, dx - 16)
    py = top + round(dy * y) if y is not None else top + max(0, dy - 98)
    b = QRect(px, py, *BUBBLE)
    w, h = CARD
    if area.width() < w + 16 or area.height() < h + 16:
        return b, None
    cx = clamp(b.right() + 1 - w, left, area.right() - w - 7)
    cy = clamp(b.bottom() + 1 - h, top, area.bottom() - h - 7)
    if py - 10 - h >= top:
        cy = py - 10 - h
    elif b.bottom() + 11 + h <= area.bottom() - 7:
        cy = b.bottom() + 11
    elif px - 10 - w >= left:
        cx = px - 10 - w
    elif b.right() + 11 + w <= area.right() - 7:
        cx = b.right() + 11
    # In a narrow window the close button in the card replaces the covered bubble.
    return b, QRect(cx, cy, w, h)


def draw_mark(p, x, y, color):
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(color))
    for i, height in enumerate([8, 15, 21, 13, 7]):
        p.drawRoundedRect(QRectF(x + i * 4.5, y - height / 2, 2.8, height), 1.4, 1.4)


def draw_text(p, box, text, size, color=LIGHT, bold=False, align=Qt.AlignLeft):
    font = QFont('Segoe UI')
    font.setPixelSize(size)
    font.setWeight(QFont.DemiBold if bold else QFont.Normal)
    p.setFont(font)
    p.setPen(QColor(color))
    clean = ' '.join(str(text).split())
    p.drawText(QRect(*box), align | Qt.AlignVCenter,
               p.fontMetrics().elidedText(clean, Qt.ElideRight, box[2]))


def painter(widget):
    p = QPainter(widget)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.TextAntialiasing)
    return p


class Floating(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent, FLAGS if parent is None else Qt.Widget)
        if parent is None:
            self.setAttribute(Qt.WA_TranslucentBackground)
            self.setAttribute(Qt.WA_ShowWithoutActivating)
            self.setAttribute(Qt.WA_QuitOnClose, False)
        self.setFocusPolicy(Qt.NoFocus)

    def showEvent(self, event):
        super().showEvent(event)
        if sys.platform == 'win32' and self.isWindow() and QApplication.platformName() == 'windows':
            # Qt 5 can omit WS_EX_NOACTIVATE on layered tool windows.
            user = ctypes.windll.user32
            hwnd = wintypes.HWND(int(self.winId()))
            style = user.GetWindowLongW(hwnd, -20)  # GWL_EXSTYLE
            if not style & 0x08000000:
                user.SetWindowLongW(hwnd, -20, style | 0x08000000)

    def nativeEvent(self, event_type, message):
        if sys.platform == 'win32' and event_type in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            if wintypes.MSG.from_address(int(message)).message == 0x0021:
                return True, 3  # WM_MOUSEACTIVATE / MA_NOACTIVATE, still deliver the click
        return super().nativeEvent(event_type, message)


class Bubble(Floating):
    clicked = pyqtSignal()
    moved = pyqtSignal(QPoint)
    dropped = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(*BUBBLE)
        self.setAccessibleName('Статистика MusicStats')
        self.setCursor(Qt.PointingHandCursor)
        self.down = None
        self.dragging = False

    def paintEvent(self, event):
        p = painter(self)
        p.setPen(QPen(QColor('#b1ffe2'), 1))
        p.setBrush(QColor('#89f3ce' if self.underMouse() else MINT))
        p.drawRoundedRect(QRectF(1, 1, 134, 40), 20, 20)
        draw_mark(p, 14, 21, '#0f302a')
        draw_text(p, (40, 0, 89, 42), 'Статистика', 13, '#0b2b26', True, Qt.AlignCenter)
        p.end()

    def enterEvent(self, event):
        self.update()

    def leaveEvent(self, event):
        self.update()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.down = e.globalPos()
            self.offset = e.pos()
            self.dragging = False

    def mouseMoveEvent(self, e):
        if self.down is None:
            return
        if (e.globalPos() - self.down).manhattanLength() >= QApplication.startDragDistance():
            self.dragging = True
        if self.dragging:
            self.setCursor(Qt.ClosedHandCursor)
            self.moved.emit(e.globalPos() - self.offset)

    def mouseReleaseEvent(self, e):
        if self.down is None or e.button() != Qt.LeftButton:
            return
        dragged = self.dragging
        self.cancel()
        if dragged:
            self.dropped.emit()
        elif self.rect().contains(e.pos()):
            self.clicked.emit()

    def cancel(self):
        self.down = None
        self.dragging = False
        self.setCursor(Qt.PointingHandCursor)


def control(parent, name, box, slot, kind='tab'):
    b = QPushButton(name, parent)
    b.setGeometry(*box)
    b.setFocusPolicy(Qt.NoFocus)
    b.setCursor(Qt.PointingHandCursor)
    styles = {
        'tab': ('#aab5cb', '12px', 'background:#324340;color:#83f5ce;'),
        'rank': ('#aab5cb', '14px', 'color:#f8faff;background:#252c3b;'),
        'link': (MINT, '13px', ''),
        'cross': ('#c4cbd9', '20px', '')
    }
    color, size, checked = styles[kind]
    b.setStyleSheet('QPushButton{padding:0;margin:0;border:none;background:transparent;border-radius:8px;'
                    'font:600 ' + size + ' "Segoe UI","DejaVu Sans";color:' + color + '}'
                    'QPushButton:hover{background:#293141;color:white}'
                    'QPushButton:checked{' + checked + '}')
    b.clicked.connect(slot)
    return b


class StatsCard(Floating):
    favorite = pyqtSignal()
    dismissed = pyqtSignal()
    full = pyqtSignal()
    changed = pyqtSignal(str, int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(*CARD)
        self.stats = None
        self.period = 'day'
        self.rank = 0
        self.close_btn = control(self, '×', (310, 12, 32, 32), self.dismissed.emit, 'cross')
        self.close_btn.setAccessibleName('Скрыть статистику')
        self.period_buttons = []
        for i, (name, code) in enumerate(PERIODS):
            b = control(self, name, (18 + 64*i, 60, 64, 31),
                        lambda _, key=code: self.changed.emit(key, self.rank))
            b.setCheckable(True)
            self.period_buttons.append(b)
        self.tabs = []
        for i, (name, x, w) in enumerate([('Исполнители', 16, 124), ('Треки', 144, 70), ('Сейчас', 218, 120)]):
            b = control(self, name, (x, 240, w, 30),
                        lambda _, index=i: self.changed.emit(self.period, index), 'rank')
            b.setCheckable(True)
            self.tabs.append(b)
        self.like = control(self, '♡  В избранное MusicStats', (18, 371, 320, 32),
                            self.favorite.emit, 'link')
        self.like.hide()
        self.link = control(self, 'Открыть MusicStats   ↗', (16, 411, 324, 32), self.full.emit, 'link')
        if parent is not None:
            self.close_btn.hide()
            self.link.setText('Перейти к обзору   ↗')

    def display(self, stats, period, rank):
        self.stats, self.period, self.rank = stats, period, rank
        self.like.setVisible(rank == 2 and bool(stats.get('current')))
        self.like.setText('♥  В избранном MusicStats' if stats.get('liked') else '♡  В избранное MusicStats')
        for b, (_, value) in zip(self.period_buttons, PERIODS):
            b.setChecked(value == period)
        for i, b in enumerate(self.tabs):
            b.setChecked(i == rank)
        self.update()

    def paintEvent(self, event):
        p = painter(self)
        grad = QLinearGradient(0, 0, 280, 290)
        grad.setColorAt(0, QColor('#1e2d31'))
        grad.setColorAt(.65, QColor(DARK))
        p.setBrush(grad)
        p.setPen(QPen(QColor('#404956'), 1))
        p.drawRoundedRect(QRectF(.5, .5, 355, 451), 20, 20)
        draw_mark(p, 20, 29, MINT)
        draw_text(p, (51, 10, 248, 36), 'Моя статистика', 18, LIGHT, True)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#0d1018'))
        p.drawRoundedRect(15, 57, 326, 37, 10, 10)
        if self.stats is not None:
            self.draw_summary(p)
            self.draw_ranking(p)
        p.end()

    def draw_summary(self, p):
        s = self.stats
        minutes, seconds = divmod(s['listened_ms'] // 1000, 60)
        hours, mins = divmod(minutes, 60)
        value = f'{hours:,} ч {mins:02} мин'.replace(',', ' ') if hours else f'{mins} мин {seconds:02} с'
        draw_text(p, (20, 107, 190, 20), 'Время прослушивания', 12, GRAY)
        draw_text(p, (18, 123, 194, 44), value, 26 if len(value) < 12 else 20, LIGHT, True)
        peak = max(s['hours']) or 1
        for hour, n in enumerate(s['hours']):
            h = max(3, 35 * n / peak)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(MINT if n else '#3a4252'))
            p.drawRoundedRect(QRectF(216 + 5 * hour, 147 - h, 3.4, h), 1.7, 1.7)
        for t, x in [('00', 215), ('12', 270), ('23', 322)]:
            draw_text(p, (x, 149, 18, 16), t, 10, GRAY)
        for x, w, name, key in [(20, 125, 'Прослушивания', 'listens'), (155, 70, 'Треки', 'unique_tracks'),
                                (233, 108, 'Исполнители', 'unique_artists')]:
            value = f"{s[key]:,}".replace(',', ' ')
            size = 19 if len(value) <= 6 else 14
            draw_text(p, (x, 175, w, 27), value, size, MINT, True)
            draw_text(p, (x, 201, w, 19), name, 12, GRAY)
        p.setPen(QColor(LINE))
        for y in [230, 405]:
            p.drawLine(18, y, 338, y)

    def draw_ranking(self, p):
        s = self.stats
        if self.rank == 2:
            c = s.get('current')
            if not c:
                draw_text(p, (16, 300, 324, 40), 'Включи трек в Яндекс Музыке', 15, GRAY, False, Qt.AlignCenter)
                return
            for i, (name, pos, count) in enumerate([
                    (c['title'], c['track_rank'], c['plays']),
                    (c['artist'] or 'Исполнитель неизвестен', c['artist_rank'], c['artist_plays'])]):
                y = 276 + i*47
                draw_text(p, (18, y, 320, 23), name, 15, LIGHT, True)
                label = f'№ {pos}  ·  Прослушиваний — {count}' if pos else 'Вне рейтинга за этот период'
                draw_text(p, (18, y+22, 320, 21), label, 13, MINT)
            return
        items = s['top_tracks' if self.rank else 'top_artists'][:3]
        draw_text(p, (237, 241, 97, 28), 'Топ-3', 12, GRAY, False, Qt.AlignRight)
        if not items:
            if s['listens']:
                msg, hint = 'Нет имён исполнителей', 'Посмотри рейтинг треков'
            elif s['started']:
                msg, hint = 'Пока нет зачтённых треков', 'Трек засчитывается через 30 секунд'
            else:
                msg, hint = 'За этот период записей нет', 'Включи музыку или выбери другой период'
            draw_text(p, (15, 308, 326, 25), msg, 15, LIGHT, True, Qt.AlignCenter)
            draw_text(p, (15, 337, 326, 23), hint, 13, GRAY, False, Qt.AlignCenter)
        for i, item in enumerate(items):
            y = 277 + i * 41
            draw_text(p, (18, y, 20, 36), str(i+1), 13, MINT if i == 0 else GRAY, True)
            name = item['title'] if self.rank else item['artist']
            if self.rank and item.get('artist'):
                draw_text(p, (46, y-1, 220, 21), name, 14, LIGHT, True)
                draw_text(p, (46, y+18, 220, 18), item['artist'], 12, GRAY)
            else:
                draw_text(p, (46, y, 220, 36), name, 14, LIGHT, True)
            draw_text(p, (268, y, 66, 36), str(item['count']), 14, LIGHT, True, Qt.AlignRight)


class Overlay(QObject):
    def __init__(self, host, preview, switch, bind, reset, message, enabled=True):
        super().__init__(host)
        self.host = host
        self.preview = preview
        self.switch = switch
        self.bind = bind
        self.message = message
        self.settings = QSettings(str(host.db.path.with_name('overlay.ini')), QSettings.IniFormat)
        self.settings.setIniCodec('UTF-8')
        self.period = self.settings.value('period', 'day')
        if self.period not in dict(PERIODS).values():
            self.period = 'day'
        self.rank = {'0':0, '1':1, '2':2}.get(self.settings.value('rank', '2'), 2)
        self.bound = self.settings.value('executable', '')
        self.x, self.y = self.coord('x'), self.coord('y')
        self.enabled = self.settings.value('enabled', '1') != '0'
        self.bubble, self.panel = Bubble(), StatsCard()
        self.target = self.deadline = None
        self.source = Foreground() if enabled and sys.platform == 'win32' else None
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.bubble.clicked.connect(self.toggle)
        self.bubble.moved.connect(self.drag)
        self.bubble.dropped.connect(self.save_position)
        for card in (self.panel, self.preview):
            card.changed.connect(self.select)
            card.favorite.connect(self.toggle_like)
            card.full.connect(self.open_main)
        self.panel.dismissed.connect(self.panel.hide)
        switch.setCheckable(True)
        switch.setChecked(self.enabled)
        switch.clicked.connect(self.enable)
        bind.clicked.connect(self.capture)
        reset.clicked.connect(self.reset)
        self.configure()

    def coord(self, key):
        try:
            n = float(self.settings.value(key, ''))
            if math.isfinite(n):
                return clamp(n, 0, 1)
        except (ValueError, TypeError):
            pass
        return None

    def configure(self):
        self.switch.setText('Оверлей включён' if self.enabled else 'Включить оверлей')
        self.bind.setEnabled(self.enabled and self.source is not None)
        if self.source is None:
            self.message.setText('Здесь доступен предпросмотр. Привязка к плееру работает в Windows.')
        elif self.enabled:
            if self.bound:
                self.message.setText('Выбрано приложение · ' + ntpath.basename(self.bound))
            else:
                self.message.setText('Автоматический поиск Яндекс Музыки включён.')
            self.timer.start(120)
            return
        else:
            self.message.setText('Кнопка скрыта. Сбор статистики работает независимо.')
        self.timer.stop()
        self.hide_all()

    def enable(self, on):
        self.enabled = on
        self.deadline = None
        self.settings.setValue('enabled', str(int(on)))
        self.configure()

    def select(self, period, rank):
        self.period, self.rank = period, rank
        self.settings.setValue('period', period)
        self.settings.setValue('rank', str(rank))
        self.refresh()

    def favorite_key(self, current):
        import hashlib, json
        data = json.dumps([current['artist'], current['title']]).encode()
        return 'favorites/' + hashlib.sha256(data).hexdigest()

    def toggle_like(self):
        current = self.host.overlay_stats(self.period).get('current')
        if current:
            key = self.favorite_key(current)
            if self.settings.contains(key):
                self.settings.remove(key)
            else:
                self.settings.setValue(key, current['artist'] + ' — ' + current['title'])
            self.refresh()

    def card_stats(self):
        stats = self.host.overlay_stats(self.period)
        current = stats.get('current')
        return dict(stats, liked=bool(current and self.settings.contains(self.favorite_key(current))))

    def refresh(self):
        if self.panel.isVisible() or self.preview.isVisibleTo(self.host):
            stats = self.card_stats()
            for card in (self.preview, self.panel):
                card.display(stats, self.period, self.rank)

    def capture(self):
        self.deadline = time.monotonic() + 5
        self.bind.setEnabled(False)
        self.hide_all()
        self.tick()

    def reset(self):
        self.deadline = None
        self.x = self.y = None
        self.bound = ''
        for key in ('x', 'y', 'executable'):
            self.settings.remove(key)
        self.hide_all()
        self.configure()

    def hide_all(self):
        self.target = None
        self.panel.hide()
        self.bubble.cancel()
        self.bubble.hide()

    def tick(self):
        if not self.source or not self.enabled:
            return
        screens = QApplication.screens()
        if self.deadline is not None:
            seconds = math.ceil(self.deadline - time.monotonic())
            if seconds > 0:
                self.message.setText(f'Переключись на окно плеера. До привязки {seconds} с.')
                return
            self.deadline = None
            chosen = self.source.read(screens, capture=True)
            self.bind.setEnabled(True)
            if chosen:
                self.bound = chosen.path
                self.settings.setValue('executable', self.bound)
                self.configure()
            else:
                self.message.setText('Не получилось выбрать окно. Повтори привязку и переключись на плеер.')
        handles = tuple(int(w.winId()) for w in (self.bubble, self.panel) if w.isVisible())
        target = self.source.read(screens, self.bound, previous=self.target, overlay_hwnds=handles)
        if target is None or target.area.width() < BUBBLE[0]+16 or target.area.height() < BUBBLE[1]+16:
            if self.target:
                self.hide_all()
            return
        if self.target and self.target.hwnd != target.hwnd:
            self.hide_all()
        if self.target != target:
            self.target = target
            self.position()

    def drag(self, pos):
        if not self.target:
            return
        self.panel.hide()
        a = self.target.area
        self.x = clamp((pos.x()-a.x()-8)/max(1, a.width()-BUBBLE[0]-16), 0, 1)
        self.y = clamp((pos.y()-a.y()-8)/max(1, a.height()-BUBBLE[1]-16), 0, 1)
        self.position()

    def save_position(self):
        if self.x is not None and self.y is not None:
            self.settings.setValue('x', str(self.x))
            self.settings.setValue('y', str(self.y))

    def position(self, expand=False):
        if not self.target:
            return
        bubble, panel = place(self.target.area, self.x, self.y)
        if panel is None:
            self.panel.hide()
            if expand:
                self.open_main()
                return
        self.bubble.move(bubble.topLeft())
        self.bubble.show()
        if panel is not None and (expand or self.panel.isVisible()):
            self.panel.move(panel.topLeft())
            if expand:
                self.panel.display(self.card_stats(), self.period, self.rank)
                self.panel.show()
                self.panel.raise_()

    def toggle(self):
        if self.panel.isVisible():
            self.panel.hide()
        else:
            self.position(True)

    def open_main(self):
        self.hide_all()
        self.host.show_summary(self.period)
        self.host.setWindowState(self.host.windowState() & ~Qt.WindowMinimized)
        self.host.show()
        self.host.raise_()
        self.host.activateWindow()

    def shutdown(self):
        self.timer.stop()
        self.hide_all()
        self.settings.sync()
        self.panel.close()
        self.bubble.close()
