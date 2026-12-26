"""Standalone desktop soundboard for Windows."""
import ctypes
from ctypes import wintypes
import json
import os
import sys
from pathlib import Path

from PySide6.QtCore import (QAbstractNativeEventFilter, QLockFile, QPointF, QRect, QRectF,
                            QSize, Qt, QTimer, Signal, QUrl)
from PySide6.QtGui import (QColor, QDesktopServices, QFont, QIcon, QPainter, QPen,
                           QPixmap, QShortcut, QKeySequence)
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDialog, QDoubleSpinBox,
    QFileDialog, QFrame, QGridLayout, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMenu,
    QMessageBox, QPushButton, QLineEdit, QListWidget, QSizePolicy, QSlider, QVBoxLayout, QWidget)
from video_import import VIDEO, ImportCancelled, extract, media_filter
from audio_engine import FORMATS, CACHE_SECONDS, file_peaks, Engine, endpoints, decode, inspect, peaks, convert, sf

ROOT = Path(__file__).resolve().parent
if getattr(sys, 'frozen', False):
    ROOT = Path(sys.executable).resolve().parent
    if (ROOT/'_internal').is_dir() and ROOT.name.lower() == 'app':
        ROOT = ROOT.parent  # Earlier desktop layout.
VERSION = '1.0.0'
STATE = ROOT / 'library.json'
ACCENT = '#b6f66a'
WHITE = '#f5f5f9'
GREY = '#a1a4b3'
COLORS = [ACCENT,'#92baff','#f8aa86','#cbb1ff','#75dfcc','#ff9ec2','#f6d485','#98cbfe',ACCENT]
ALIGN = Qt.AlignmentFlag
LEFT = ALIGN.AlignLeft | ALIGN.AlignVCenter
RIGHT = ALIGN.AlignRight | ALIGN.AlignVCenter
CENTER = ALIGN.AlignCenter
SHEET = """
QWidget {background:#141519;color:#f4f5fa;font:14px "Segoe UI";}
QLabel {background:transparent;}
QPushButton#step {font:600 20px "Segoe UI";padding:4px 8px;min-height:28px;}
QComboBox#bank {background:#292c35;color:#c9fa94;font-weight:600;padding:8px;}
QListWidget::item {padding:8px 6px;}
QListWidget::item:selected {color:#172312;background:#b6f66a;}
QLabel#title {font:700 26px "Segoe UI";}
QLabel#sub {color:#a3a7b3;font-size:13px;}
QLabel#section {font-weight:600;font-size:16px;}
QLabel#hint {font:600 12px "Segoe UI"; color:#aeb1bd;}
QPushButton,QComboBox,QDoubleSpinBox,QLineEdit {
 background:#272931;border:1px solid #373944;border-radius:9px;
 padding:8px 14px;font-weight:600;min-height:20px;}
QPushButton:hover,QComboBox:hover {background:#323541;border-color:#5c606e;}
QPushButton:pressed {background:#191a20;}
QPushButton#primary {background:#b6f66a;border:1px solid #b6f66a;color:#192411;}
QPushButton#primary:hover {background:#cbff90;}
QPushButton#flat {background:transparent;border:none;color:#bbc1cc;padding:6px;}
QPushButton#flat:hover {background:#31343e;color:white;}
QPushButton:disabled {color:#797e8a;background:#22242a;border-color:#30333d;}
QFrame#player {background:#202228;border:1px solid #343740;border-radius:15px;}
QFrame#player QWidget {background:transparent;}
QFrame#player QPushButton {background:#30333c;border:none;}
QFrame#player QPushButton:hover {background:#424651;}
QMenu,QAbstractItemView {background:#262932;border:1px solid #414551;padding:5px;}
QMenu::item {padding:8px 18px;border-radius:5px;}
QMenu::item:selected {background:#424753;}
QSlider::groove:horizontal {height:5px;background:#474b55;border-radius:2px;}
QSlider::sub-page:horizontal {background:#b6f66a;border-radius:2px;}
QSlider::handle:horizontal {background:#e8fcd2;width:13px;margin:-4px 0;border-radius:6px;}
QToolTip {background:#30333c;color:white;padding:6px;border:1px solid #464955;}
QCheckBox {spacing:8px;}
"""


def label(text, style='sub'):
    w = QLabel(text)
    w.setTextFormat(Qt.TextFormat.PlainText)
    w.setObjectName(style)
    return w


def button(text, action, style=''):
    w = QPushButton(text)
    w.setObjectName(style)
    w.setCursor(Qt.CursorShape.PointingHandCursor)
    w.clicked.connect(lambda: action())
    return w


def slider(value):
    s = QSlider(Qt.Orientation.Horizontal)
    s.setRange(0,100)
    s.setValue(value)
    return s


def clock(seconds):
    m,s = divmod(int(seconds), 60)
    return f'{m}:{s:02d}'


def font(size, bold=False):
    f = QFont('Segoe UI')
    f.setPixelSize(size)
    f.setWeight(QFont.Weight.DemiBold if bold else QFont.Weight.Normal)
    return f


def logo(size):
    pix = QPixmap(size, size)
    pix.fill(Qt.GlobalColor.transparent)
    p = QPainter(pix)
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    p.scale(size/48, size/48)
    p.setBrush(QColor(ACCENT))
    p.setPen(Qt.PenStyle.NoPen)
    p.drawRoundedRect(QRectF(0,0,48,48),13,13)
    p.setPen(QPen(QColor('#14220f'), 3.9, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
    for x,h in zip([10,17,24,31,38], [4,10,15,7,3]):
        p.drawLine(x,24-h,x,24+h)
    p.end()
    return pix


def waveform(p, rect, values, color, fraction=1.0):
    if not values:
        return
    count = max(1, int(rect.width()/4))
    mid = rect.center().y()
    for i in range(count):
        x = rect.x()+2+i*4
        h = max(1, int(rect.height()*.49*values[i*len(values)//count]))
        p.setPen(QPen(QColor(color if i/count < fraction else '#565a65'), 2.3,
                      Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        p.drawLine(x,mid-h,x,mid+h)


class Tile(QWidget):
    def __init__(self, window, index):
        super().__init__()
        self.host = window
        self.i = index
        self.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Expanding)
        self.setMinimumSize(219,110)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)
        self.setToolTip('Нажми для запуска или остановки. Правая кнопка открывает меню.')

    def keyPressEvent(self,e):
        if e.key() in (Qt.Key_Return,Qt.Key_Enter,Qt.Key_Space) and not e.isAutoRepeat():
            self.host.trigger(self.i,True)
        else:
            super().keyPressEvent(e)

    def enterEvent(self, e):
        self.update()

    def leaveEvent(self, e):
        self.update()

    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self,e):
        self.host.add([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()], self.i)
        e.acceptProposedAction()

    def mouseReleaseEvent(self, e):
        if not self.rect().contains(e.pos()):
            return
        if e.button() == Qt.MouseButton.RightButton or (
                self.host.pads[self.i] and e.pos().x() > self.width()-45 and e.pos().y() < 45):
            self.host.menu(self.i, self.mapToGlobal(e.pos()))
        elif e.button() == Qt.MouseButton.LeftButton:
            self.host.trigger(self.i, True)

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        i = self.i
        item = self.host.pads[i]
        active = self.host.playing == i and self.host.on_selected_page()
        w,h = self.width(),self.height()
        color = COLORS[i]
        hover = self.underMouse()
        box = self.rect().adjusted(1,1,-1,-1)
        p.setBrush(QColor('#2a2e36' if hover else '#23262d' if item else '#1b1d22'))
        p.setPen(QPen(QColor(color if active or self.hasFocus() else '#606675' if hover else '#363943'),2 if active else 1,
            Qt.PenStyle.SolidLine if item else Qt.PenStyle.DashLine))
        p.drawRoundedRect(box,14,14)
        p.setFont(font(12,True))
        p.setPen(QColor(color if item else '#9399aa'))
        p.drawText(QRect(16,10,140,24),LEFT, f'Ctrl + Alt + {i+1}' if i in self.host.keys else 'Клавиша занята')
        if item:
            p.setFont(font(16,True))
            p.setPen(QColor(GREY))
            p.drawText(QRect(w-45,7,40,24),CENTER,'···')
            p.setFont(font(18,True))
            p.setPen(QColor(WHITE))
            p.drawText(QRect(16, int(h*.34),w-32,26),LEFT,
                p.fontMetrics().elidedText(item['name'],Qt.TextElideMode.ElideMiddle,w-32))
            waveform(p, QRect(16,h-42,w-84,28),item['peaks'],color,
                     self.host.engine.progress() if active else 1.)
            p.setFont(font(13,True))
            p.setPen(QColor(color))
            p.drawText(QRect(w-65,h-40,49,24),RIGHT,clock(item['duration']))
        else:
            p.setFont(font(29))
            p.setPen(QColor(ACCENT if hover else '#818897'))
            p.drawText(QRect(0, h//2-15,w,38),CENTER,'+')
        p.end()


class Wave(QWidget):
    seek = Signal(float)

    def __init__(self):
        super().__init__()
        self.values = []
        self.fraction = 0
        self.setMinimumSize(170,36)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, e):
        if self.values:
            self.seek.emit(max(0,min(.999,e.position().x()/self.width())))

    def paintEvent(self,event):
        p = QPainter(self)
        waveform(p, self.rect(),self.values,ACCENT,self.fraction)
        p.end()


class Hotkeys(QAbstractNativeEventFilter):
    def __init__(self, callback, shortcuts=None):
        super().__init__()
        self.callback = callback
        self.keys = set()
        self.api = ctypes.windll.user32
        shortcuts = shortcuts or [ord(digit) for digit in '1234567890'] + [0x21, 0x22]
        for i,key in enumerate(shortcuts):
            if self.api.RegisterHotKey(None,0x5250+i,0x4003,key):
                self.keys.add(i)

    def nativeEventFilter(self, event_type, message):
        if bytes(event_type) in (b'windows_generic_MSG', b'windows_dispatcher_MSG'):
            msg = wintypes.MSG.from_address(int(message))
            i = msg.wParam-0x5250
            if msg.message == 0x0312 and i in self.keys:
                self.callback(i)
                return True,0
        return False,0

    def release(self):
        for i in self.keys:
            self.api.UnregisterHotKey(None,0x5250+i)
        self.keys.clear()



def cable_output(outputs):
    return next((d for d in outputs if 'cable input' in d.name.casefold()
                 and 'vb-audio' in d.name.casefold()), None)


class Board(QMainWindow):
    def __init__(self, state=STATE, register=True):
        super().__init__()
        self.setWindowTitle('Soundpad')
        QApplication.instance().setApplicationVersion(VERSION)
        self.setWindowIcon(QIcon(logo(128)))
        self.resize(900,660)
        self.state = state
        self.engine = Engine()
        self.playing = None
        self.selected = None
        self.cache = None
        self.presets = [{'name':'Основной', 'pads':[None]*9}]
        self.page = 0
        self.selected_pads = self.pads
        self.outputs,self.inputs = endpoints()
        self.mic = self.second = None
        self.auto_mute = False
        self.manual_mute = False
        self.cable = cable_output(self.outputs)
        self.monitor = next((d for d in self.outputs if d != self.cable), None)
        self.prefer_cable = True
        self.second = self.cable
        self.hooks = Hotkeys(self.hotkey) if register else None
        self.keys = self.hooks.keys if register else set(range(12))
        if self.hooks:
            QApplication.instance().installNativeEventFilter(self.hooks)
        central = QWidget()
        self.setCentralWidget(central)
        main = QVBoxLayout(central)
        main.setContentsMargins(26,23,26,21)
        main.setSpacing(16)
        header = QHBoxLayout()
        header.setSpacing(11)
        badge = QLabel()
        badge.setPixmap(logo(40))
        header.addWidget(badge)
        header.addWidget(label('Soundpad','title'))
        header.addStretch()
        self.voice_button = button('Микрофон',self.toggle_voice)
        header.addWidget(self.voice_button)
        header.addWidget(button('Аудио',self.settings))
        add_files = button('＋  Добавить',self.pick,'primary')
        add_files.setToolTip('Аудио или видео. Звук из видео сохранится в sounds/video.')
        header.addWidget(add_files)
        self.setAcceptDrops(True)
        main.addLayout(header)
        top = QHBoxLayout()
        top.setSpacing(7)
        self.prev_bank = button('‹',lambda:self.step_page(-1),'step')
        self.next_bank = button('›',lambda:self.step_page(1),'step')
        self.bank_box = QComboBox()
        self.bank_box.setObjectName('bank')
        self.bank_box.setMinimumWidth(165)
        self.bank_box.setMaximumWidth(330)
        self.bank_box.setMaxVisibleItems(14)
        self.bank_box.setSizePolicy(QSizePolicy.Policy.Expanding,QSizePolicy.Policy.Fixed)
        self.bank_box.activated.connect(self.change_page)
        for btn, idx, desc, key in [(self.prev_bank,10,'Предыдущий','PgUp'),(self.next_bank,11,'Следующий','PgDn')]:
            btn.setFixedWidth(36)
            btn.setToolTip(desc+' пресет  ·  Ctrl + Alt + '+key+('' if idx in self.keys else ' занято'))
        top.addWidget(self.prev_bank)
        top.addWidget(self.bank_box,1)
        top.addWidget(self.next_bank)
        top.addWidget(button('＋ Пресет',self.new_preset))
        self.manage = button('···',self.preset_menu)
        self.manage.setToolTip('Переименовать, скопировать или удалить пресет')
        top.addWidget(self.manage)
        top.addStretch()
        self.counter = label('','hint')
        top.addWidget(self.counter)
        top.addSpacing(5)
        top.addWidget(button('Поиск   Ctrl+F',self.search))
        self.find_key = QShortcut(QKeySequence('Ctrl+F'),self)
        self.find_key.activated.connect(self.search)
        main.addLayout(top)
        grid = QGridLayout()
        grid.setSpacing(11)
        self.tiles = []
        for i in range(9):
            tile = Tile(self,i)
            self.tiles.append(tile)
            grid.addWidget(tile,i//3,i%3)
        main.addLayout(grid,1)
        player = QFrame()
        player.setObjectName('player')
        row = QHBoxLayout(player)
        row.setContentsMargins(14,12,16,12)
        row.setSpacing(14)
        self.transport = button('▶',self.replay)
        self.transport.setFixedSize(43,43)
        row.addWidget(self.transport)
        track = QVBoxLayout()
        track.setSpacing(2)
        self.name = label('Звук не выбран','section')
        self.name.setFixedWidth(166)
        self.time = label('0:00 / 0:00')
        track.addWidget(self.name)
        track.addWidget(self.time)
        row.addLayout(track)
        self.wave = Wave()
        self.wave.seek.connect(self.seek)
        row.addWidget(self.wave,1)
        self.volume = slider(35)
        self.volume.setFixedWidth(115)
        self.vol_text = label('35 %','hint')
        self.vol_text.setFixedWidth(44)
        row.addWidget(self.volume)
        row.addWidget(self.vol_text)
        self.gain2 = 40
        main.addWidget(player)
        foot = QHBoxLayout()
        self.status = label('')
        self.status.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        foot.addWidget(self.status,1)
        self.stop_button = button('■  Стоп    Ctrl + Alt + 0' if 9 in self.keys else '■  Стоп',self.stop,'flat')
        foot.addWidget(self.stop_button)
        main.addLayout(foot)
        self.load()
        self.sync_pages()
        self.volume.valueChanged.connect(self.adjust)
        self.volume.sliderReleased.connect(self.save)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(50)
        self.refresh()
        self.connect_audio()
        self.select(next((i for i,x in enumerate(self.pads) if x),None))

    @property
    def pads(self):
        return self.presets[self.page]['pads']

    def on_selected_page(self):
        return self.selected_pads is self.pads

    def hotkey(self,i):
        if i == 9:
            self.stop()
        elif QApplication.activeModalWidget() is None and QApplication.activePopupWidget() is None:
            if i in (10,11):
                self.step_page(-1 if i == 10 else 1)
            elif 0 <= i < 9:
                self.trigger(i)

    def sync_pages(self):
        self.bank_box.clear()
        for k,preset in enumerate(self.presets,1):
            self.bank_box.addItem(f"{k}   {preset['name']}")
        self.bank_box.setCurrentIndex(self.page)
        for btn in (self.prev_bank,self.next_bank):
            btn.setEnabled(len(self.presets)>1)

    def step_page(self,delta):
        self.change_page((self.page+delta)%len(self.presets))

    def change_page(self,index):
        for tile in self.tiles:
            tile.clearFocus()
        if not 0 <= index < len(self.presets):
            return
        self.page = index
        self.bank_box.setCurrentIndex(index)
        if self.playing is None:
            self.select(next((i for i,x in enumerate(self.pads) if x),None))
        self.refresh()

    def unique_name(self):
        names={preset['name'].casefold() for preset in self.presets}
        number=len(self.presets)+1
        while f'пресет {number}' in names:
            number+=1
        return f'Пресет {number}'

    def ask_name(self,title,initial,rename=False):
        while True:
            text,ok=QInputDialog.getText(self,title,'Название пресета',text=initial)
            if not ok:
                return None
            name=text.strip()
            if name and not any(p['name'].casefold()==name.casefold() for k,p in enumerate(self.presets)
                                if not rename or k!=self.page):
                return name
            QMessageBox.warning(self,'Пресеты','Введи непустое название, которое ещё не занято.')
            initial=name

    def new_preset(self,duplicate=False):
        name=self.ask_name('Копия пресета' if duplicate else 'Новый пресет',self.unique_name())
        if name:
            pads=[dict(x) if x else None for x in self.pads] if duplicate else [None]*9
            self.presets.append({'name':name,'pads':pads})
            self.sync_pages()
            self.change_page(len(self.presets)-1)
            self.save()

    def preset_menu(self):
        menu=QMenu(self)
        rename=menu.addAction('Переименовать…')
        duplicate=menu.addAction('Создать копию…')
        remove=menu.addAction('Удалить пресет…')
        remove.setEnabled(len(self.presets)>1)
        menu.addSeparator()
        menu.addAction('Ctrl + Alt + PgUp / PgDn').setEnabled(False)
        choice=menu.exec(self.manage.mapToGlobal(self.manage.rect().bottomLeft()))
        current=self.presets[self.page]
        if choice == rename:
            name=self.ask_name('Переименовать пресет',current['name'],True)
            if name:
                current['name']=name
                self.sync_pages()
                self.save()
        elif choice == duplicate:
            self.new_preset(True)
        elif choice == remove:
            self.delete_preset()

    def delete_preset(self):
        if len(self.presets)==1:
            return
        name=self.presets[self.page]['name']
        if QMessageBox.question(self,'Удаление пресета',
                f'Удалить пресет «{name}»? Файлы звуков останутся на диске.',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            return
        if self.on_selected_page():
            self.stop()
        self.presets.pop(self.page)
        self.page=min(self.page,len(self.presets)-1)
        self.sync_pages()
        self.change_page(self.page)
        self.save()

    def move_pad(self,i):
        options=[(k,p['name']) for k,p in enumerate(self.presets) if k!=self.page and None in p['pads']]
        labels=[name for _,name in options]+['＋ Новый пресет…']
        label,ok=QInputDialog.getItem(self,'Переместить звук','Куда переместить',[*labels],0,False)
        if not ok:
            return
        idx=labels.index(label)
        if idx==len(options):
            name=self.ask_name('Новый пресет',self.unique_name())
            if not name:
                return
            dest=len(self.presets)
            self.presets.append({'name':name,'pads':[None]*9})
            self.sync_pages()
        else:
            dest=options[idx][0]
        target=self.presets[dest]['pads']
        j=target.index(None)
        target[j],self.pads[i]=self.pads[i],None
        if self.on_selected_page() and self.selected==i:
            self.selected_pads=target
            self.selected=j
            if self.playing is not None:
                self.playing=j
        self.change_page(dest)
        if self.playing is None:
            self.select(j)
        self.save()

    def search(self):
        dlg=QDialog(self)
        dlg.setWindowTitle('Найти звук')
        dlg.resize(560,405)
        layout=QVBoxLayout(dlg)
        query=QLineEdit()
        query.setPlaceholderText('Название звука, файла или пресета')
        hits=QListWidget()
        layout.addWidget(query)
        layout.addWidget(hits)
        layout.addWidget(label('Enter открывает пресет и выбирает звук без воспроизведения.'))
        rows=[]
        def update(text):
            hits.clear()
            rows.clear()
            for k,bank in enumerate(self.presets):
                for i,item in enumerate(bank['pads']):
                    if not item:
                        continue
                    title=f"{bank['name']}   /   {i+1}    {item['name']}"
                    if text.casefold().strip() in (title+' '+Path(item['path']).name).casefold():
                        hits.addItem(title)
                        rows.append((k,i))
            if rows:
                hits.setCurrentRow(0)
        def choose():
            if hits.currentRow()>=0:
                dlg.accept()
        query.textChanged.connect(update)
        query.returnPressed.connect(choose)
        hits.itemActivated.connect(lambda item:choose())
        update('')
        if dlg.exec() and hits.currentRow()>=0:
            k,i=rows[hits.currentRow()]
            self.change_page(k)
            if self.playing is None:
                self.select(i)
            self.tiles[i].setFocus(Qt.FocusReason.ShortcutFocusReason)
            self.tiles[i].update()

    def load(self):
        if self.state.exists():
            try:
                settings = json.loads(self.state.read_text(encoding='utf-8'))
                self.volume.setValue(settings['volume'])
                self.gain2 = settings.get('gain2',40)
                self.monitor = next((d for d in self.outputs if d.name == settings['monitor']), self.monitor)
                self.prefer_cable = settings.get('prefer_cable',not settings.get('second'))
                if self.prefer_cable:
                    self.second = self.cable
                else:
                    self.second = next((d for d in self.outputs if d.name == settings['second'] and d != self.monitor),None)
                self.auto_mute = settings.get('auto_mute', False)
                self.manual_mute = settings.get('manual_mute', False)
                if self.cable and self.second == self.cable:
                    self.mic = next((d for d in self.inputs if d.name == settings.get('microphone')
                                     and 'vb-audio' not in d.name.casefold()), None)
                banks = settings.get('presets')
                if banks is None:
                    banks=[{'name':'Основной','pads':settings['pads']}]
                if not isinstance(banks,list) or not banks:
                    raise ValueError('Invalid presets')
                for bank in banks:
                    if not isinstance(bank,dict) or not isinstance(bank.get('name'),str) or not isinstance(bank.get('pads'),list) or len(bank['pads'])>9:
                        raise ValueError('Invalid preset')
                    bank['pads'].extend([None]*(9-len(bank['pads'])))
                page=int(settings.get('page',0))
                self.presets=banks
                self.page=page if 0<=page<len(banks) else 0
                self.selected_pads=self.pads
                return
            except (ValueError, KeyError, OSError, TypeError):
                self.state = self.state.with_suffix('.recovered.json')
                QMessageBox.warning(self,'Soundpad','Библиотека повреждена. Исходный файл сохранён отдельно.')
        paths = []
        if (ROOT/'sounds').is_dir():
            paths += sorted((ROOT/'sounds').iterdir())
        for path in paths:
            if path.is_file() and None in self.pads:
                try:
                    self.pads[self.pads.index(None)] = self.item(path)
                except (ValueError,RuntimeError,OSError):
                    continue

    @staticmethod
    def item(path):
        path = Path(path).absolute()
        duration = inspect(str(path))
        return {'path':str(path),'name':path.stem,'duration':duration,'peaks':file_peaks(str(path))}

    def save(self):
        settings = {'presets':self.presets,'page':self.page,'volume':self.volume.value(),'gain2':self.gain2,
            'monitor':self.monitor.name if self.monitor else None,
            'second':self.second.name if self.second else None,
            'prefer_cable':self.prefer_cable, 'auto_mute':self.auto_mute,
            'manual_mute':self.manual_mute,
            'microphone': self.mic.name if self.mic and self.second == self.cable else None}
        tmp = self.state.with_suffix('.tmp')
        try:
            tmp.write_text(json.dumps(settings,ensure_ascii=False),encoding='utf-8')
            os.replace(tmp,self.state)
        except OSError as exc:
            self.status.setText(f'Не удалось сохранить библиотеку. {exc}')

    def refresh(self):
        self.counter.setText(f'{9-self.pads.count(None)} / 9   ·   Всего {sum(9-p["pads"].count(None) for p in self.presets)}')
        self.bank_box.setToolTip(self.presets[self.page]['name']+'  ·  Ctrl + Alt + PgUp / PgDn')
        for tile,item in zip(self.tiles,self.pads):
            tile.setToolTip((item['name']+'  ·  ПКМ для меню') if item else 'Перетащи аудио или видео либо нажми для выбора файла')
            tile.update()

    def adjust(self,value):
        self.vol_text.setText(f'{value} %')
        if self.engine.buses:
            self.engine.buses[0].volume = value/100

    def toggle_voice(self):
        if not self.mic:
            self.settings()
            return
        self.manual_mute = not self.manual_mute
        self.engine.manual_mute = self.manual_mute
        self.engine.update_voice()
        self.voice_status()
        self.save()

    def voice_status(self):
        if not self.mic:
            title, color = 'Микрофон выключен', GREY
        elif self.manual_mute:
            title, color = 'Голос отключён', '#ff9b96'
        elif self.auto_mute and self.engine.effect_active:
            title, color = 'Голос на паузе', '#ffd181'
        else:
            title, color = 'Голос включён', ACCENT
        self.voice_button.setText(title)
        self.voice_button.setStyleSheet('color:'+color)
        self.voice_button.setToolTip((self.mic.name + ' · Нажми для переключения голоса') if self.mic
                                     else 'Выбрать микрофон')

    def connect_audio(self):
        self.engine.close()
        self.stop()
        self.adjust(self.volume.value())
        try:
            self.engine.connect(self.monitor,self.second,self.mic,(self.volume.value()/100,self.gain2/100),
                                self.auto_mute,self.manual_mute)
            self.voice_status()
            desc = self.monitor.name
            if self.second:
                desc += '  +  ' + self.second.name
            elif self.prefer_cable:
                desc += '  ·  VB-CABLE не найден'
            self.status.setText(desc)
            self.status.setToolTip(desc)
        except Exception as e:
            self.status.setText(str(e))
            if self.mic or self.second:
                self.mic = self.second = None
                self.prefer_cable = False
                self.connect_audio()
                QMessageBox.warning(self,'Не удалось включить второй выход',str(e))

    def settings(self):
        dlg = QDialog(self)
        dlg.setWindowTitle('Аудио')
        dlg.setMinimumWidth(490)
        form = QVBoxLayout(dlg)
        form.setSpacing(11)
        form.setContentsMargins(22,20,22,20)
        def devices(title, choices, current, none=False):
            form.addWidget(label(title,'section'))
            box = QComboBox()
            if none:
                box.addItem('Выключен',None)
            for dev in choices:
                box.addItem(dev.name,dev)
                if dev == current:
                    box.setCurrentIndex(box.count()-1)
            form.addWidget(box)
            return box
        monitor = devices('Наушники или колонки',self.outputs,self.monitor)
        second = devices('Выход для Discord или игры',self.outputs,self.second,True)
        if not self.cable:
            second.addItem('VB-CABLE при следующем запуске', 'pending')
            if self.prefer_cable:
                second.setCurrentIndex(second.count()-1)
        gain = slider(self.gain2)
        form.addWidget(gain)
        voice = devices('Голос только на второй выход', [d for d in self.inputs
            if 'vb-audio' not in d.name.casefold()], self.mic, True)
        automatic = QCheckBox('Глушить голос, пока играет эффект')
        automatic.setChecked(self.auto_mute)
        form.addWidget(automatic)
        def update():
            enabled = second.currentData() not in (None, 'pending')
            gain.setEnabled(enabled)
            voice.setEnabled(enabled)
            voice.setCurrentIndex(0)
        second.currentIndexChanged.connect(update)
        gain.setEnabled(bool(self.second))
        voice.setEnabled(bool(self.second))
        hint = label('В Discord один раз выбери CABLE Output. Оставляй Soundpad открытым '
            'или свёрнутым, чтобы голос проходил в чат. Выбранный микрофон для VB-CABLE '
            'запомнится и подключится при следующем запуске. Кнопка голоса на главном '
            'экране отключает передачу в кабель.')
        hint.setWordWrap(True)
        form.addWidget(hint)
        def apply():
            if monitor.currentData() == second.currentData():
                QMessageBox.warning(dlg,'Аудио','Выбери два разных устройства.')
                return
            self.monitor,self.second,self.mic = monitor.currentData(),second.currentData(),voice.currentData()
            self.prefer_cable = self.second == 'pending' or (self.second is not None and self.second == self.cable)
            if self.second == 'pending':
                self.second = None
            self.auto_mute = automatic.isChecked()
            self.gain2 = gain.value()
            self.connect_audio()
            self.save()
            dlg.accept()
        form.addWidget(button('Применить',apply,'primary'))
        dlg.exec()

    def dragEnterEvent(self,event):
        if any(u.isLocalFile() for u in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self,event):
        paths=[u.toLocalFile() for u in event.mimeData().urls() if u.isLocalFile()]
        if paths:
            self.add(paths)
            event.acceptProposedAction()

    def pick(self,index=None):
        files,_ = QFileDialog.getOpenFileNames(self,'Выбери аудио или видео',str(ROOT),
            media_filter(FORMATS))
        if files:
            self.add(files,index)

    def add(self,paths,index=None):
        free = [i for i,x in enumerate(self.pads) if x is None and i != index]
        if index is not None:
            if self.pads[index] and QMessageBox.question(self,'Soundpad','Заменить звук на кнопке?') != QMessageBox.StandardButton.Yes:
                return
            free.insert(0,index)
        errors = []
        video_count = sum(Path(f).suffix.lower() in VIDEO for f in paths)
        video_number = 0
        for path in paths:
            try:
                if Path(path).suffix.lower() in VIDEO:
                    video_number += 1
                    audio = extract(self, ROOT, path, video_number, video_count)
                    item = self.item(audio)
                    item['name'] = Path(path).stem
                else:
                    item = self.item(path)
            except ImportCancelled:
                break
            except (ValueError, RuntimeError, OSError) as e:
                errors.append(f'{Path(path).name} — {e}')
                continue
            if not free:
                self.presets.append({'name':self.unique_name(),'pads':[None]*9})
                self.page=len(self.presets)-1
                free=list(range(9))
            i = free.pop(0)
            if self.playing == i and self.on_selected_page():
                self.stop()
            self.pads[i] = item
            if self.playing is None:
                self.select(i)
        self.sync_pages()
        self.refresh()
        self.save()
        if errors:
            QMessageBox.warning(self,'Не всё добавлено','\n'.join(errors[:4]))

    def menu(self,i,where):
        if not self.pads[i]:
            self.pick(i)
            return
        menu = QMenu(self)
        rename = menu.addAction('Переименовать')
        reveal = menu.addAction('Открыть папку со звуком')
        export = menu.addAction('Вырезать клип для Discord…')
        move = menu.addAction('Переместить в пресет…')
        replace = menu.addAction('Заменить звук…')
        remove = menu.addAction('Убрать с кнопки')
        result = menu.exec(where)
        if result == rename:
            name, ok = QInputDialog.getText(self,'Soundpad','Название',text=self.pads[i]['name'])
            if ok and name.strip():
                self.pads[i]['name'] = name.strip()
                if self.selected == i and self.on_selected_page():
                    self.name.setText(self.short(name.strip()))
        elif result == move:
            self.move_pad(i)
        elif result == replace:
            self.pick(i)
        elif result == reveal:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(self.pads[i]['path']).parent)))
        elif result == export:
            self.export(i)
        elif result == remove:
            if self.selected == i and self.on_selected_page():
                self.stop()
                self.select(None)
            self.pads[i] = None
        self.save()
        self.refresh()

    def export(self,i):
        self.stop()
        item = self.pads[i]
        dlg = QDialog(self)
        dlg.setWindowTitle('Клип для Discord')
        form = QVBoxLayout(dlg)
        form.setSpacing(12)
        form.addWidget(label('Начало фрагмента в секундах'))
        start = QDoubleSpinBox()
        start.setRange(0,max(0,item['duration']-.05))
        if i == self.selected and self.on_selected_page():
            start.setValue(self.wave.fraction * item['duration'])
        form.addWidget(start)
        form.addWidget(label('Длительность до 5 секунд'))
        duration = QDoubleSpinBox()
        duration.setRange(.05,5.)
        duration.setValue(5.)
        form.addWidget(duration)
        form.addWidget(label('MP3  ·  Загрузить клип в Discord нужно вручную.'))
        def store():
            dst,_ = QFileDialog.getSaveFileName(dlg,'Сохранить MP3',
                str(ROOT/(Path(item['path']).stem+'-clip.mp3')),'MP3 (*.mp3)')
            if not dst:
                return
            try:
                if any(x and Path(x['path']).resolve()==Path(dst).resolve() for bank in self.presets for x in bank["pads"]):
                    raise ValueError('Выбери другое имя, чтобы сохранить оригинал.')
                export_clip(item['path'],dst,start.value(),duration.value())
                dlg.accept()
                self.status.setText('Клип сохранён  ·  '+Path(dst).name)
            except Exception as exc:
                QMessageBox.warning(dlg,'Не удалось сохранить',str(exc))
        form.addWidget(button('Сохранить клип',store,'primary'))
        dlg.exec()

    def short(self,text):
        return self.name.fontMetrics().elidedText(text,Qt.TextElideMode.ElideRight,148)

    def select(self,i):
        self.selected_pads = self.pads
        self.selected = i
        item = self.pads[i] if i is not None else None
        self.name.setText(self.short(item['name']) if item else 'Нет звука')
        self.name.setToolTip(item['name'] if item else '')
        self.transport.setEnabled(bool(item))
        self.wave.values = item['peaks'] if item else []
        self.position(0)

    def position(self,frac):
        self.wave.fraction = frac
        self.wave.update()
        duration = self.selected_pads[self.selected]['duration'] if self.selected is not None else 0
        self.time.setText(f'{clock(frac*duration)} / {clock(duration)}')

    def seek(self,fraction):
        if self.playing is not None:
            self.engine.seek(fraction)
        self.position(fraction)

    def replay(self):
        if self.playing is not None:
            self.stop()
        elif self.selected is not None:
            self.trigger(self.selected,True,self.wave.fraction)

    def trigger(self,i,manual=False,fraction=0):
        if not self.pads[i]:
            if manual:
                self.pick(i)
            return
        if self.playing == i and self.on_selected_page():
            self.stop()
            return
        self.engine.stop(switching=True)
        self.voice_status()
        self.playing = None
        self.refresh()
        self.select(i)
        try:
            path = self.pads[i]['path']
            if inspect(path) > CACHE_SECONDS:
                self.cache = None
                self.engine.stream_file(path,fraction)
            else:
                key = (path,os.stat(path).st_mtime_ns)
                if self.cache is None or self.cache[0] != key:
                    self.cache = (key, *decode(path))
                self.engine.play(*self.cache[1:],fraction)
            self.playing = i
            self.transport.setText('■')
            self.tiles[i].update()
        except Exception as exc:
            self.stop()
            self.status.setText('Ошибка звука  ·  '+str(exc))
            if manual:
                QMessageBox.warning(self,'Не удалось воспроизвести',str(exc))

    def tick(self):
        if self.playing is not None:
            frac = self.engine.progress()
            if frac >= 1.:
                self.stop()
            else:
                self.position(frac)
                self.tiles[self.playing].update()

    def stop(self):
        self.engine.stop()
        self.voice_status()
        self.playing = None
        self.transport.setText('▶')
        if not self.on_selected_page():
            self.select(next((i for i,x in enumerate(self.pads) if x),None))
        self.position(0)
        self.refresh()

    def closeEvent(self,event):
        self.timer.stop()
        self.engine.close()
        if self.hooks:
            QApplication.instance().removeNativeEventFilter(self.hooks)
            self.hooks.release()
        self.save()
        super().closeEvent(event)


def export_clip(source,dst,start,duration):
    with sf.SoundFile(source) as f:
        rate=f.samplerate
        f.seek(min(len(f),round(start*rate)))
        part=f.read(round(min(4.9,duration)*rate),dtype='float32',always_2d=True)
    if not len(part):
        raise ValueError('Начало клипа за пределами записи.')
    sf.write(dst,convert(part,rate,44100),44100,format='MP3',subtype='MPEG_LAYER_III')


if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    app.setStyleSheet(SHEET)
    if sys.argv[1:]==['--smoke-test']:
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            probe=Board(Path(folder)/'test.json',register=False)
            probe.setAttribute(Qt.WA_DontShowOnScreen)
            probe.show()
            app.processEvents()
            ok=(probe.engine.mic is None and probe.playing is None
                and not probe.grab().isNull() and len(probe.tiles)==9
                and (ROOT/'app/tools/ffmpeg.exe').is_file())
            probe.close()
        sys.exit(0 if ok else 1)
    lock = QLockFile(str(ROOT/'soundpad.lock'))
    if not lock.tryLock(0):
        handle = ctypes.windll.user32.FindWindowW(None,'Soundpad')
        if handle:
            ctypes.windll.user32.ShowWindow(handle,9)
            ctypes.windll.user32.SetForegroundWindow(handle)
        else:
            QMessageBox.information(None,'Soundpad','Программа уже запущена или папка недоступна для записи.')
        sys.exit(0)
    try:
        window = Board()
        window.show()
        sys.exit(app.exec())
    except Exception as exc:
        QMessageBox.critical(None,'Soundpad',str(exc))
        raise
    finally:
        lock.unlock()
