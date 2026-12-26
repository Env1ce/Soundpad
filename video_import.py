"""Local video-to-audio import. Only the explicitly selected file is decoded."""
from pathlib import Path
import re
import tempfile

import soundfile as sf
from PySide6.QtCore import QProcess, QTimer, Qt
from PySide6.QtWidgets import QDialog, QLabel, QProgressBar, QPushButton, QVBoxLayout

VIDEO = {'.mp4','.mkv','.mov','.m4v','.avi','.webm','.wmv','.flv','.3gp',
         '.3g2','.ts','.m2ts','.mts','.mpg','.mpeg','.ogv','.m4a','.asf'}
DEMUXERS = 'mov,mp4,m4a,3gp,3g2,mj2,matroska,webm,avi,asf,asf_o,flv,mpeg,mpegts,ogg'


class ImportCancelled(Exception):
    pass


def media_filter(audio):
    sound = ' '.join('*'+ext for ext in sorted(audio))
    video = ' '.join('*'+ext for ext in sorted(VIDEO))
    return f'Аудио и видео ({sound} {video});;Видео и M4A ({video});;Звуки ({sound})'


def ffmpeg_args(source, destination):
    return ['-hide_banner','-nostdin','-nostats','-loglevel','info','-xerror',
            '-protocol_whitelist','file','-format_whitelist',DEMUXERS,
            '-i',str(source),'-map','0:a:0','-vn','-sn','-dn',
            '-map_metadata','-1','-map_chapters','-1','-ac','2','-ar','48000',
            '-sample_fmt','s16','-c:a','flac','-compression_level','3','-f','flac',
            '-progress','pipe:1','-n',str(destination)]


def failure(log):
    lower=log.lower()
    if 'matches no streams' in lower or 'matches no stream' in lower or 'does not contain any stream' in lower:
        return 'В видео нет аудиодорожки.'
    if 'no space left' in lower:
        return 'Не хватает места для аудиодорожки.'
    if 'permission denied' in lower:
        return 'Не удалось прочитать видео или сохранить звук. Проверь доступ к файлам.'
    return 'Не удалось извлечь звук. Проверь формат и целостность видео.'


class Extraction(QDialog):
    def __init__(self,parent,source,number,total):
        super().__init__(parent)
        self.setWindowTitle('Извлечение звука')
        self.setMinimumWidth(430)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint,False)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(20,20,20,20)
        layout.setSpacing(12)
        title=QLabel(f'Дорожка 1   ·   {number} из {total}')
        title.setObjectName('section')
        layout.addWidget(title)
        name=QLabel()
        name.setTextFormat(Qt.PlainText)
        name.setText(name.fontMetrics().elidedText(source.name,Qt.ElideMiddle,370))
        layout.addWidget(name)
        self.progress=QProgressBar()
        self.progress.setRange(0,0)
        self.progress.setStyleSheet('QProgressBar{height:7px;border:0;background:#393d46}'
                                   'QProgressBar::chunk{background:#b6f66a}')
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)
        self.detail=QLabel('Подготовка аудиодорожки…')
        layout.addWidget(self.detail)
        cancel=QPushButton('Отменить импорт')
        cancel.clicked.connect(self.reject)
        layout.addWidget(cancel)
        self.process=QProcess(self)
        self.log=''
        self.pending=''
        self.duration=0
        self.process.readyReadStandardError.connect(self.read_log)
        self.process.readyReadStandardOutput.connect(self.read_progress)
        self.process.finished.connect(self.finished_process)
        self.process.errorOccurred.connect(self.process_error)
        self.error=None
        self.cancelled=False

    def read_log(self):
        self.log=(self.log+bytes(self.process.readAllStandardError()).decode('utf8','replace'))[-16384:]
        if not self.duration:
            match=re.search(r'Duration: (\d+):(\d+):(\d+\.\d+)',self.log)
            if match:
                h,m,s=map(float,match.groups())
                self.duration=h*3600+m*60+s
                if self.duration:
                    self.progress.setRange(0,100)

    def read_progress(self):
        self.pending+=bytes(self.process.readAllStandardOutput()).decode('ascii','ignore')
        lines=self.pending.split('\n')
        self.pending=lines.pop()
        for line in lines:
            if line.startswith('out_time_us='):
                value=line.split('=',1)[1].strip()
                if not value.isdigit():
                    continue
                seconds=int(value)/1e6
                text=f'Обработано {int(seconds)//60}:{int(seconds)%60:02d}'
                if self.duration:
                    percentage=min(99,int(100*seconds/self.duration))
                    self.progress.setValue(percentage)
                    text+=f'   ·   {percentage} %'
                self.detail.setText(text)

    def process_error(self,reason):
        if reason==QProcess.FailedToStart:
            self.error='Не удалось запустить FFmpeg из папки app/tools.'
            self.done(QDialog.Rejected)

    def finished_process(self,code,status):
        self.read_log()
        if self.cancelled:
            return
        if code!=0 or status!=QProcess.NormalExit:
            self.error=failure(self.log)
            self.done(QDialog.Rejected)
        else:
            self.accept()

    def reject(self):
        self.cancelled=True
        super().reject()

    def run(self,binary,source,destination):
        # Start inside the modal event loop so even immediate errors close the dialog.
        QTimer.singleShot(0,lambda: self.process.start(str(binary),ffmpeg_args(source,destination))
                          if not self.cancelled else None)
        try:
            result=self.exec()
        finally:
            if self.process.state()!=QProcess.NotRunning:
                self.cancelled=True
                self.process.kill()
                self.process.waitForFinished(4000)
        if self.error:
            raise ValueError(self.error)
        if not result:
            raise ImportCancelled()


def extract(parent,root,path,number=1,total=1):
    source=Path(path).absolute()
    binary=root/'app'/'tools'/'ffmpeg.exe'
    if not source.is_file():
        raise ValueError('Видео не найдено.')
    if not binary.is_file():
        raise ValueError('Не найден app/tools/ffmpeg.exe.')
    folder=root/'sounds'/'video'
    folder.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory(dir=folder,prefix='.import-') as tmp:
        audio=Path(tmp)/'track.flac'
        dialog=Extraction(parent,source,number,total)
        try:
            dialog.run(binary,source,audio)
        finally:
            dialog.deleteLater()
        if not audio.is_file() or audio.stat().st_size==0 or sf.info(str(audio)).frames<=0:
            raise ValueError('Аудиодорожка пустая.')
        stem=source.stem[:100].rstrip(' .') or 'Аудио'
        target=folder/(stem+'.flac')
        n=1
        while target.exists():
            n+=1
            target=folder/f'{stem} ({n}).flac'
        # Windows rename fails if another process created this name meanwhile.
        audio.rename(target)
        return target
