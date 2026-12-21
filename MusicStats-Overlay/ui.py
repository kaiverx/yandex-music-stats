"""MusicStats Windows desktop. All views are native Qt widgets."""
import sys, os, json, shutil
from pathlib import Path
from PyQt5.QtCore import Qt, QProcess, QTimer, QLockFile, QThread, pyqtSignal, QRectF
from PyQt5.QtGui import QPainter, QColor, QFont, QPixmap, QIcon
from PyQt5.QtWidgets import (QApplication,QWidget,QLabel,QFrame,QVBoxLayout,QHBoxLayout,
    QPushButton,QComboBox,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,
    QLineEdit,QMessageBox,QFileDialog,QStackedWidget,QSizePolicy)
from overlay import Overlay, StatsCard
from core import Store,Listener,summarize,now,BASE,ROOT,legacy_files,mongo_rows

BG='#101421'
PANEL='#191f2f'
MINT='#64e6bb'
MUTED='#9faec7'
INK='#f3f6ff'
PERIODS={'День':'day','Неделя':'week','Месяц':'month','Год':'year','Всё время':'all'}
KINDS=dict(TRACK_STARTED='Начало',TRACK_CHANGED='Смена',PLAYBACK_STOPPED='Остановка',
    PLAYBACK_PAUSED='Пауза',PLAYBACK_RESUMED='Продолжение',TRACK_ENDED='Окончание')
STYLE="""
QWidget{background:#101421;color:#f3f6ff;font:14px "Segoe UI","DejaVu Sans"}
QLabel{background:transparent}
QFrame#card,QFrame#card QLabel,QTableWidget,QHeaderView,QTableCornerButton::section{background:#191f2f;border:0}
QFrame#card{border-radius:13px}
QLabel#big{font-size:26px;font-weight:700}
QLabel#sub{color:#9faec7;font-size:13px}
QLabel#head{font-size:17px;font-weight:600}
QLabel#green{color:#64e6bb;font-size:14px;font-weight:600}
QPushButton,QComboBox,QLineEdit{border:1px solid #343e56;border-radius:8px;padding:8px 12px;background:#1a2131}
QPushButton:hover,QComboBox:hover{background:#293249}
QPushButton:disabled{color:#8491aa}
QPushButton#nav{background:transparent;border:none;text-align:left;color:#b1bdd4;padding:11px 14px;font-weight:500}
QPushButton#nav:hover{background:#1b2435}
QPushButton#nav:checked{background:#233e41;color:#74e9c2;font-weight:600}
QPushButton#primary{background:#64e6bb;color:#0f2427;font-weight:600;border:0}
QPushButton#primary:hover{background:#96f4d6}
QHeaderView::section{color:#a7b3c9;background:#191f2f;border:none;padding:6px 3px;text-align:left;font-size:13px}
QTableWidget{selection-background-color:#29434c;selection-color:white;outline:none}
QTableWidget::item{border-bottom:1px solid #273046;padding:3px}
QScrollBar:vertical{background:#191f2f;width:10px}
QScrollBar::handle:vertical{background:#434e66;border-radius:4px;min-height:25px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0}
QComboBox QAbstractItemView{selection-background-color:#27464b;outline:none}
"""

def label(text='',style=''):
    l=QLabel(text);l.setTextFormat(Qt.PlainText);l.setObjectName(style)
    return l

def button(text,slot,style=''):
    b=QPushButton(text);b.setObjectName(style)
    if slot is not None:b.clicked.connect(slot)
    b.setCursor(Qt.PointingHandCursor)
    return b

def row(parent,*widgets):
    h=QHBoxLayout();h.setSpacing(12);parent.addLayout(h)
    for w in widgets: h.addWidget(w)
    return h

def card(parent,title='',stretch=1):
    w=QFrame();w.setObjectName('card')
    v=QVBoxLayout(w);v.setContentsMargins(17,14,17,14);v.setSpacing(7)
    if title: v.addWidget(label(title,'head'))
    parent.addWidget(w,stretch)
    return v

def duration(ms):
    minutes,sec=divmod(ms//1000,60)
    h,m=divmod(minutes,60)
    return f'{h} ч {m:02} мин' if h else f'{m} мин {sec:02} с'

def dev_name(s):
    if s.startswith(('windows-','android-')):
        return ('Windows' if s.startswith('windows') else 'Android')+' · '+s.split('-',1)[1][:8]
    return s

def icon():
    pm=QPixmap(48,48);pm.fill(Qt.transparent)
    p=QPainter(pm);p.setRenderHint(QPainter.Antialiasing);p.setPen(Qt.NoPen)
    p.setBrush(QColor(MINT));p.drawRoundedRect(1,1,46,46,13,13)
    p.setBrush(QColor('#102a2d'))
    for i,height in enumerate((12,24,32,18,10)):
        p.drawRoundedRect(8+i*7,24-height//2,4,height,2,2)
    p.end()
    return QIcon(pm)

class Grid(QTableWidget):
    def __init__(self,parent,headers,widths):
        super().__init__(0,len(headers))
        self.setHorizontalHeaderLabels(headers)
        self.verticalHeader().hide();self.verticalHeader().setDefaultSectionSize(35)
        self.setShowGrid(False);self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setFocusPolicy(Qt.NoFocus);self.setMinimumSize(80,85)
        h=self.horizontalHeader();h.setDefaultAlignment(Qt.AlignLeft|Qt.AlignVCenter)
        for i,width in enumerate(widths):
            if width: self.setColumnWidth(i,width)
            else: h.setSectionResizeMode(i,QHeaderView.Stretch)
        parent.addWidget(self)
        self.cache=None
    def fill(self,values):
        vals=list(values)
        if self.cache==vals:return
        self.cache=vals
        scroll=self.verticalScrollBar().value()
        self.setUpdatesEnabled(False)
        self.setRowCount(len(vals) or 1)
        self.clearContents()
        if not vals:
            it=QTableWidgetItem('Нет данных');it.setForeground(QColor(MUTED));self.setItem(0,0,it)
        for i,items in enumerate(vals):
            for j,text in enumerate(items):
                t=QTableWidgetItem(str(text or '—') if text!=0 else '0')
                t.setToolTip(t.text())
                if isinstance(text,int):t.setForeground(QColor(MINT))
                self.setItem(i,j,t)
        self.verticalScrollBar().setValue(scroll)
        self.setUpdatesEnabled(True)

class Bars(QWidget):
    def __init__(self,parent):
        super().__init__()
        parent.addWidget(self,1);self.values=[];self.setMinimumHeight(98)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)
    def set(self,values):
        self.values=values;self.update()
    def paintEvent(self,event):
        if not self.values:return
        p=QPainter(self);p.setRenderHint(QPainter.Antialiasing)
        vals=self.values;n=len(vals);maximum=max(vals) or 1
        step=self.width()/n;bottom=self.height()-23;area=bottom-23
        font=p.font();font.setPixelSize(12);p.setFont(font)
        for i,v in enumerate(vals):
            x=i*step;h=area*v/maximum
            p.setPen(Qt.NoPen);p.setBrush(QColor(MINT if v else '#303b51'))
            p.drawRoundedRect(QRectF(x+step*.16,bottom-max(h,2),step*.68,max(h,2)),3,3)
            p.setPen(QColor(MUTED))
            if n==7 or step>=30 or i%2==0:
                t=['Пн','Вт','Ср','Чт','Пт','Сб','Вс'][i] if n==7 else str(i).zfill(2)
                p.drawText(QRectF(x,bottom+1,step,20),Qt.AlignCenter,t)
            if v and (step>len(str(v))*8 or v==maximum):
                p.setPen(QColor(INK));p.drawText(QRectF(x-5,bottom-h-21,step+10,20),Qt.AlignCenter,str(v))
        p.end()

class Task(QThread):
    done=pyqtSignal(str)
    def __init__(self,path,source):
        super().__init__();self.path=path;self.source=source
    def run(self):
        try:
            db=Store(self.path)
            try:
                if isinstance(self.source,list):
                    result='\n'.join(db.migrate(self.source))
                else:
                    n,d=db.infile(self.source) if self.source else db.ingest(mongo_rows())
                    result=f'Добавлено событий: {n} · Совпадений: {d}'
            finally: db.close()
        except Exception as e:result='Ошибка импорта · '+str(e)
        self.done.emit(result)

class Window(QWidget):
    def __init__(self,db,auto=True):
        super().__init__()
        self.db=db;self.agent=Listener(db);self.reader=None;self.task=None
        self.entries=[];self.filtered=[];self.page=0;self.trace='';self.pending=False
        self.ids=[];self.chosen=db.get('session')
        self.setWindowTitle('MusicStats');self.setWindowIcon(icon())
        self.resize(1190,790);self.setMinimumSize(960,610);self.setStyleSheet(STYLE)
        outer=QHBoxLayout(self);outer.setContentsMargins(22,22,25,20);outer.setSpacing(22)
        rail=QWidget();rail.setFixedWidth(185);outer.addWidget(rail)
        side=QVBoxLayout(rail);side.setContentsMargins(0,4,0,0);side.setSpacing(6)
        logo=label();logo.setPixmap(self.windowIcon().pixmap(32,32))
        row(side,logo,label('MusicStats','head')).addStretch()
        side.addSpacing(28);self.nav=[]
        self.pages=['Обзор','Активность','Открытия','История','Данные и сбор','Оверлей']
        for i,name in enumerate(self.pages):
            btn=button(name,lambda _,k=i:self.navigate(k),'nav')
            btn.setCheckable(True);side.addWidget(btn);self.nav.append(btn)
        side.addStretch()
        self.status=label('Ожидание','green');self.live=label('','sub')
        for widget in (self.status,self.live):
            widget.setWordWrap(True);widget.setMaximumHeight(90);side.addWidget(widget)
        side.addSpacing(10);side.addWidget(button('Импорт с телефона',self.pick,'primary'))
        main=QVBoxLayout();outer.addLayout(main,1);main.setSpacing(14)
        self.title=label('Обзор','big')
        self.device=QComboBox();self.device.setFixedWidth(220);self.device.addItem('Все устройства','')
        self.period=QComboBox();self.period.addItems(PERIODS);self.period.setCurrentIndex(4)
        head=row(main,self.title);head.addStretch();head.addWidget(self.device);head.addWidget(self.period)
        self.stack=QStackedWidget();main.addWidget(self.stack,1)
        layouts=[]
        for _ in self.pages:
            w=QWidget();v=QVBoxLayout(w);v.setContentsMargins(0,3,0,0);v.setSpacing(13)
            self.stack.addWidget(w);layouts.append(v)
        home,activity,discover,history,settings,floating=layouts
        metrics=row(home);self.kpis=[]
        for title in ['Время','Прослушивания','Треки','Исполнители']:
            v=card(metrics);v.addWidget(label(title,'sub'));k=label('0','big');v.addWidget(k);k.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);self.kpis.append(k)
        self.summary=label('','sub');self.summary.setWordWrap(True);home.addWidget(self.summary)
        self.hours=Bars(card(home,'Прослушивания по часам',2))
        ranks=row(home);home.setStretchFactor(ranks,3)
        self.tracks=Grid(card(ranks,'Топ треков',3),['Трек','Исполнитель','Раз'],[0,0,51])
        self.artists=Grid(card(ranks,'Топ исполнителей',2),['Исполнитель','Раз'],[0,55])
        self.days=Bars(card(activity,'Прослушивания по дням недели',2))
        band=row(activity);activity.setStretchFactor(band,3)
        self.calendar=Grid(card(band,'Календарь'),['Дата','Раз'],[0,55])
        self.devices=Grid(card(band,'Устройства'),['Источник','Раз'],[0,55])
        self.skips=Grid(card(band,'Пропуски'),['Трек','Позиция'],[0,80])
        self.fresh=label('','sub');self.fresh.setWordWrap(True);discover.addWidget(self.fresh)
        band=row(discover);discover.setStretchFactor(band,3)
        self.newtracks=Grid(card(band,'Новые треки',3),['Трек','Исполнитель'],[0,0])
        self.newartists=Grid(card(band,'Новые исполнители',2),['Исполнитель'],[0])
        self.months=Grid(card(discover,'Любимый исполнитель месяца',2),['Месяц','Исполнитель'],[150,0])
        self.query=QLineEdit();self.query.setPlaceholderText('Поиск по треку или исполнителю')
        self.back=button('Назад',lambda:self.show_hist(-1));self.forward=button('Далее',lambda:self.show_hist(1))
        self.counter=label('','sub')
        row(history,self.query,self.counter,self.back,self.forward)
        self.events=Grid(card(history),['Время','Трек','Исполнитель','Событие','Устройство'],[151,0,0,130,165])
        self.query.textChanged.connect(self.reset_hist)
        v=card(settings,'Сбор с Windows')
        self.source=QComboBox();self.source.setMinimumWidth(210);self.source.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon);self.source.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Fixed);self.sources([])
        self.switch=button('Запустить сбор',self.toggle)
        row(v,self.source,button('Применить',self.restart),self.switch)
        self.info=label('Включи трек в Яндекс Музыке. Если приложение не определилось, выбери его в списке.','sub')
        self.info.setWordWrap(True);self.info.setMaximumHeight(88);self.info.setMinimumWidth(0);self.info.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred);v.addWidget(self.info)
        v=card(settings,'Локальная история')
        self.location=label(str(db.path),'sub');self.location.setTextInteractionFlags(Qt.TextSelectableByMouse);v.addWidget(self.location)
        row(v,button('Импорт JSONL / SQLite',self.pick),button('Перенести из MongoDB',lambda:self.start_import(None)),button('Экспорт JSONL',self.export))
        self.result=label('Для переноса из MongoDB запусти прежний контейнер musicstats-mongo-1.','sub')
        self.result.setWordWrap(True);self.result.setMaximumHeight(80);self.result.setTextInteractionFlags(Qt.TextSelectableByMouse);v.addWidget(self.result)
        v=card(settings,'Правила подсчёта')
        note=label('Зачёт от 30 секунд. Полное прослушивание — от 90% длительности. Смена раньше 30 секунд считается пропуском. Время определяется по состоянию плеера. Период относится к дате начала трека. История показывает все события выбранного периода.','sub')
        note.setWordWrap(True);v.addWidget(note)
        split=row(floating)
        preview=StatsCard(self.stack.widget(5))
        split.addWidget(preview,0,Qt.AlignVCenter)
        options=card(split,'Поверх Яндекс Музыки')
        def explain(text):
            line=label(text,'sub')
            line.setWordWrap(True)
            line.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
            options.addWidget(line)
            return line
        explain('Открой плеер и нажми «Статистика» над панелью воспроизведения. Перетащи кнопку в удобное место. При смене окна она скроется.')
        switch=button('',None,'primary')
        options.addWidget(switch)
        options.addSpacing(6)
        options.addWidget(label('Если кнопки нет','head'))
        explain('Нажми «Привязать окно» и за 5 секунд переключись на плеер. MusicStats запомнит выбранное приложение.')
        bind=button('Привязать окно',None)
        reset=button('Сбросить привязку и место',None)
        options.addWidget(bind)
        options.addWidget(reset)
        message=explain('')
        options.addStretch()
        explain('В карточке учитываются все устройства. График показывает прослушивания по часам. Нажми на период или рейтинг для переключения.')
        self.overlay=Overlay(self,preview,switch,bind,reset,message,auto)
        self.device.currentIndexChanged.connect(self.refresh);self.period.currentIndexChanged.connect(self.refresh)
        self.navigate(0);self.reload()
        self.timer=QTimer(self);self.timer.timeout.connect(self.pulse);self.timer.start(2500)
        if auto:
            if self.agent.prev:self.agent.observe(None);self.reload()
            self.start_import(legacy_files())
            QTimer.singleShot(100,self.start)
    def navigate(self,k):
        self.stack.setCurrentIndex(k);self.title.setText(self.pages[k])
        for i,b in enumerate(self.nav):b.setChecked(i==k)
        self.device.setVisible(k<4);self.period.setVisible(k<4)
        if k==5:self.overlay.refresh()
    def overlay_stats(self,period):
        if period not in self.overlay_cache:
            self.overlay_cache[period]=summarize(self.observed_rows,period,'',self.observed_at,self.agent.prev)[0]
        return self.overlay_cache[period]
    def show_summary(self,period):
        self.navigate(0)
        self.device.setCurrentIndex(0)
        self.period.setCurrentIndex(list(PERIODS.values()).index(period))
    def reload(self):
        self.entries=list(self.db.rows())
        choice=self.device.currentData()
        self.device.blockSignals(True)
        self.device.clear();self.device.addItem('Все устройства','')
        for d in sorted({e['device_id'] for e in self.entries}):
            self.device.addItem(dev_name(d),d)
            self.device.setItemData(self.device.count()-1,d,Qt.ToolTipRole)
        self.device.setCurrentIndex(max(0,self.device.findData(choice)))
        self.device.blockSignals(False)
        self.refresh()
    def pulse(self):
        if self.pending:
            self.pending=False
            page=self.page
            self.reload()
            if page and page*100<len(self.filtered):self.show_hist(page)
        elif self.agent.prev or self.day!=now().astimezone().date():
            self.refresh(False,live_only=True)
    def refresh(self,*_,live_only=False):
        at=now();self.day=at.astimezone().date()
        device=self.device.currentData();period=PERIODS[self.period.currentText()]
        rows=self.entries
        prev=self.agent.prev
        if prev and prev['state']=='PLAYING':
            # Only observed playback is counted. Never persist a synthetic pause.
            from datetime import datetime
            tick=datetime.fromisoformat(prev['at'])
            rows=rows+[dict(event_type='PLAYBACK_PAUSED',device_id=self.db.device,occurred_at=tick,synthetic=True)]
        s,selected=summarize(rows,period,device,at,prev)
        self.observed_rows,self.observed_at=rows,at
        self.overlay_cache={} if device else {period:s}
        self.overlay.refresh()
        for k,value in zip(self.kpis,(duration(s['listened_ms']),s['listens'],s['unique_tracks'],s['unique_artists'])):
            k.setText(str(value))
            k.setStyleSheet('font-size:20px' if len(str(value))>10 or self.width()<1060 else '')
        if not selected:self.summary.setText('Нет событий за этот период. Включи музыку или импортируй историю.')
        else:self.summary.setText('Стартов   {started}      •      Полных   {complete}      •      Повторов   {repeats}      •      Пропусков   {skips}      •      Открыто   {open}'.format(**s))
        self.hours.set(s['hours']);self.days.set(s['weekdays'])
        self.tracks.fill((t['title'],t['artist'],t['count']) for t in s['top_tracks'])
        self.artists.fill((t['artist'],t['count']) for t in s['top_artists'])
        self.devices.fill((dev_name(d),cnt) for d,cnt in s['devices'].items())
        self.calendar.fill(reversed(list(s['calendar'].items())))
        self.skips.fill(((x['title']+(' · '+x['artist'] if x['artist'] else '')),
            '—' if x['position_ms'] is None else str(x['position_ms']//1000)+' с') for x in s['skip_positions'])
        self.fresh.setText('Впервые в истории выбранных устройств    ·    Треков {new_track_count}    ·    Исполнителей {new_artist_count}    ·    Показаны последние 30'.format(**s))
        self.newtracks.fill((t['title'],t['artist']) for t in s['new_tracks'])
        self.newartists.fill((a,) for a in s['new_artists'])
        self.months.fill(reversed(list(s['months'].items())))
        if not live_only or self.histday!=self.day:
            self.histday=self.day
            from datetime import timedelta
            d=self.day
            low={'all':None,'week':d-timedelta(days=d.weekday()),'day':d,'month':d.replace(day=1),'year':d.replace(month=1,day=1)}[period]
            self.history=[e for e in reversed(selected) if not e.get('synthetic') and e['occurred_at']<=at and
                          (not low or e['occurred_at'].astimezone().date()>=low)]
            self.reset_hist()
    def reset_hist(self,*_):
        q=self.query.text().casefold().strip()
        self.filtered=[e for e in self.history if not q or q in ((e.get('title') or '')+' '+(e.get('artist') or '')).casefold()]
        self.page=0;self.show_hist(0)
    def show_hist(self,delta):
        self.page=max(0,self.page+delta);i=100*self.page;n=len(self.filtered)
        self.counter.setText(f'{i+1}–{min(i+100,n)} из {n}' if n else '0 событий')
        self.back.setEnabled(i>0);self.forward.setEnabled(i+100<n)
        self.events.fill((e['occurred_at'].astimezone().strftime('%d.%m.%y %H:%M:%S'),e.get('title') or e.get('track_id'),
            e.get('artist'),KINDS[e['event_type']],dev_name(e['device_id'])) for e in self.filtered[i:i+100])
        self.events.scrollToTop()
    def pick(self):
        name,_=QFileDialog.getOpenFileName(self,'История MusicStats','','Журнал (*.jsonl *.sqlite3 *.db *.sqlite)')
        if name:self.start_import(Path(name))
    def start_import(self,source):
        if self.task and self.task.isRunning():
            QMessageBox.information(self,'Импорт','Дождись завершения текущего импорта.');return
        self.task=Task(self.db.path,source)
        self.task.done.connect(self.imported);self.task.start()
        self.manual=not isinstance(source,list)
        if self.manual:
            self.navigate(4);self.result.setText('Читаю события…')
    def imported(self,msg):
        if msg:self.result.setText(msg)
        self.reload()
        if msg and (self.manual or 'ошибка' in msg.lower()):QMessageBox.information(self,'Импорт',msg)
    def export(self):
        name,_=QFileDialog.getSaveFileName(self,'Сохранить всю историю','MusicStats.jsonl','Архив (*.jsonl)')
        if name:
            try:self.db.export(Path(name));self.result.setText('Сохранено · '+name)
            except Exception as e: QMessageBox.warning(self,'Экспорт',str(e))
    def sources(self,ids):
        choice=self.source.currentData() if self.source.count() else self.chosen
        self.source.clear();self.source.addItem('Яндекс Музыка · автоматически','')
        for key in dict.fromkeys([choice,self.chosen]+ids):
            if key:self.source.addItem(key,key)
        self.source.setCurrentIndex(max(0,self.source.findData(choice)))
    def restart(self):
        self.chosen=self.source.currentData() or ''
        with self.db.db:self.db.put('session',self.chosen)
        self.stop();self.start()
    def toggle(self):
        if self.reader:self.stop()
        else:self.restart()
    def start(self):
        if self.reader:return
        if sys.platform!='win32':
            self.status.setText('Только просмотр');return
        portable=getattr(sys,'frozen',False)
        self.binary=ROOT/('collector/SessionReader.exe' if portable else 'collector/bin/Release/net8.0-windows10.0.19041.0/SessionReader.exe')
        if portable and not self.binary.exists():
            self.status.setText('Нет модуля сбора');self.info.setText('Скопируй всю папку сборки с подпапкой collector.');return
        self.trace=''
        dotnet=shutil.which('dotnet')
        self.building=not portable and (not self.binary.exists() or any(p.stat().st_mtime>self.binary.stat().st_mtime
            for p in (ROOT/'collector/Program.cs',ROOT/'collector/SessionReader.csproj')))
        if self.building and not dotnet:
            self.status.setText('Сбор выключен');self.info.setText('Установи .NET 8 SDK и перезапусти приложение. Просмотр и импорт доступны.');return
        proc=QProcess(self);self.reader=proc;proc.setWorkingDirectory(str(ROOT))
        proc.readyReadStandardOutput.connect(self.output)
        proc.readyReadStandardError.connect(self.errors)
        proc.finished.connect(self.finished)
        proc.errorOccurred.connect(self.process_error)
        self.switch.setText('Остановить сбор')
        if self.building:
            self.status.setText('Сборка модуля…')
            self.info.setText('Первый запуск · .NET восстанавливает компоненты Windows SDK.')
            proc.start(dotnet,['build','collector/SessionReader.csproj','-c','Release','--nologo'])
        else:
            self.status.setText('Ищу плеер…');self.info.setText('Включи трек в приложении Яндекс Музыки для Windows.')
            proc.start(str(self.binary),[str(os.getpid()),self.chosen])
    def process_error(self,err):
        if err==QProcess.FailedToStart and self.reader:
            msg=self.reader.errorString();self.stop();self.status.setText('Не удалось запустить');self.info.setText(msg)
    def errors(self):
        if self.reader:self.trace=(self.trace+bytes(self.reader.readAllStandardError()).decode('utf8','replace'))[-12000:]
    def output(self):
        p=self.reader
        if not p:return
        if self.building:
            self.trace=(self.trace+bytes(p.readAllStandardOutput()).decode('utf8','replace'))[-12000:];return
        while p.canReadLine():
            try:
                obj=json.loads(bytes(p.readLine()).decode('utf-8-sig'))
                if 'ids' in obj:self.sources(obj['ids']);continue
                if 'error' in obj:
                    self.info.setText(obj['error'][:260]);self.status.setText('Ошибка плеера');continue
                state=obj['state']
                if state=='WAIT':
                    self.status.setText('Жду метаданные');continue
                if self.agent.observe(obj):self.pending=True
                if state in ('NONE','STOP'):
                    self.status.setText('Жду музыку');self.live.setText('')
                    self.info.setText('Включи трек. Если сессия не найдена, выбери Яндекс Музыку в списке и нажми «Применить».')
                else:
                    self.status.setText('Идёт запись' if state=='PLAYING' else 'На паузе')
                    title=obj['title']+'\n'+(obj.get('artist') or '')
                    self.live.setText(title[:78]);self.live.setToolTip(title)
                    self.info.setText('Источник · '+obj['app'])
            except Exception as exc:
                self.status.setText('Ошибка записи');self.info.setText(str(exc)[:240])
    def finished(self,code,*_):
        if not self.reader:return
        self.output();self.errors()
        old=self.reader;self.reader=None;old.deleteLater();self.switch.setText('Запустить сбор')
        if self.building and code==0 and self.binary.exists():
            QTimer.singleShot(0,self.start);return
        self.status.setText('Сбор остановлен');self.live.clear()
        if self.agent.observe(None):self.pending=True
        (BASE/'collector.log').write_text(self.trace,encoding='utf8')
        self.info.setText('Проверь .NET 8 SDK. Журнал · '+str(BASE/'collector.log')+'\n'+self.trace.strip()[-145:])
    def stop(self):
        if self.reader:
            p=self.reader;self.reader=None
            p.blockSignals(True);p.kill();p.waitForFinished(1800);p.deleteLater()
        if self.agent.observe(None):self.pending=True
        self.switch.setText('Запустить сбор');self.live.clear();self.status.setText('Сбор выключен')
    def background(self):
        from PyQt5.QtWidgets import QSystemTrayIcon, QMenu
        if not QSystemTrayIcon.isSystemTrayAvailable():
            QApplication.setQuitOnLastWindowClosed(True)
            self.show()
            return
        self.tray=QSystemTrayIcon(self.windowIcon(),self)
        self.menu=QMenu(self)
        self.menu.addAction('Настройки оверлея',self.settings_window)
        self.menu.addAction('Завершить MusicStats',self.exit_desktop)
        self.tray.setContextMenu(self.menu)
        self.tray.setToolTip('MusicStats · Статистика Яндекс Музыки')
        self.tray.activated.connect(lambda reason: self.settings_window()
            if reason==QSystemTrayIcon.Trigger else None)
        self.tray.show()
        self.tray.showMessage('MusicStats','Открой Яндекс Музыку и нажми «Статистика». Настройки доступны в трее.')

    def settings_window(self):
        self.navigate(5)
        self.showNormal()
        self.raise_()
        self.activateWindow()

    def exit_desktop(self):
        self.exiting=True
        if self.close():
            QApplication.quit()
        self.exiting=False

    def closeEvent(self,event):
        if hasattr(self,'tray') and not getattr(self,'exiting',False):
            event.ignore()
            self.hide()
            return
        if self.task and self.task.isRunning():
            QMessageBox.information(self,'Импорт','Дождись окончания переноса событий.');event.ignore();return
        self.overlay.shutdown();self.timer.stop();self.stop();self.db.close();event.accept()

def main():
    QApplication.setAttribute(Qt.AA_EnableHighDpiScaling,True)
    QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps,True)
    if sys.platform=='win32':
        from PyQt5.QtGui import QGuiApplication
        QGuiApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app=QApplication(sys.argv);app.setStyle('Fusion')
    BASE.mkdir(parents=True,exist_ok=True)
    lock=QLockFile(str(BASE/'desktop.lock'));lock.setStaleLockTime(0)
    if not lock.tryLock(50):
        QMessageBox.information(None,'MusicStats','Окно MusicStats уже запущено или каталог занят.');return
    try:
        db=Store();w=Window(db)
        area=app.primaryScreen().availableGeometry()
        if '--overlay' in sys.argv and w.overlay.enabled:app.setQuitOnLastWindowClosed(False);w.background()
        elif area.width()<1220 or area.height()<840:w.showMaximized()
        else:w.show()
        app.exec_()
    finally:lock.unlock()
if __name__=='__main__':main()
