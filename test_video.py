from test_support import sample, devices
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication
import pad
from pad import ROOT, Board
from video_import import Extraction, ImportCancelled, extract, sf


class VideoTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.tmp=tempfile.TemporaryDirectory()
        cls.root=Path(cls.tmp.name)
        cls.audio=sample(cls)
        cls.binary=cls.root/'app/tools/ffmpeg.exe'
        cls.binary.parent.mkdir(parents=True)
        try:
            os.link(ROOT/'app/tools/ffmpeg.exe',cls.binary)
        except OSError:
            shutil.copyfile(ROOT/'app/tools/ffmpeg.exe',cls.binary)
        cls.directory=cls.root/'источник'
        cls.directory.mkdir()
        cls.video=cls.sample('звук из видео.mp4')
        cls.silent=cls.sample('без звука.mp4',silent=True)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @classmethod
    def sample(cls,name,silent=False):
        target=cls.directory/name
        web=target.suffix=='.webm'
        args=[str(cls.binary),'-hide_banner','-loglevel','error','-nostdin','-n',
              '-f','lavfi','-i','color=c=black:s=64x64:d=1:r=20']
        if not silent:
            args+=['-f','lavfi','-i','anoisesrc=duration=1:amplitude=0.02:seed=34',
                   '-f','lavfi','-i','anullsrc=d=1','-map','0:v:0','-map','1:a','-map','2:a',
                   '-c:a','libopus' if web else 'aac']
        args+=['-c:v','libvpx-vp9' if web else 'mpeg4',str(target)]
        subprocess.run(args,check=True,timeout=20,creationflags=subprocess.CREATE_NO_WINDOW)
        return target

    def test_formats_and_track(self):
        for ext in ('.mp4','.mkv','.mov','.avi','.webm'):
            with self.subTest(ext=ext):
                source=self.video if ext=='.mp4' else self.sample('клип'+ext)
                original=source.read_bytes()
                out=extract(None,self.root,source)
                data,rate=sf.read(str(out),always_2d=True)
                self.assertEqual(rate,48000)
                self.assertEqual(data.shape[1],2)
                self.assertAlmostEqual(len(data)/rate,1.,delta=.1)
                self.assertGreater(np.max(np.abs(data)),.0001)
                self.assertEqual(source.read_bytes(),original)

    def test_no_audio_or_broken(self):
        folder=self.root/'sounds/video'
        old=set(folder.glob('*'))
        with self.assertRaisesRegex(ValueError,'нет аудиодорожки'):
            extract(None,self.root,self.silent)
        broken=self.directory/'broken.mp4'
        broken.write_bytes(b'broken')
        with self.assertRaises(ValueError):
            extract(None,self.root,broken)
        self.assertEqual(set(folder.glob('*')),old)

    def test_cancel(self):
        folder=self.root/'sounds/video'
        old=set(folder.glob('*'))
        def abort():
            w=QApplication.activeModalWidget()
            if isinstance(w,Extraction):
                w.reject()
        QTimer.singleShot(2,abort)
        with self.assertRaises(ImportCancelled):
            extract(None,self.root,self.video)
        self.assertEqual(set(folder.glob('*')),old)

    def test_same_name(self):
        a=extract(None,self.root,self.video)
        original=a.read_bytes()
        b=extract(None,self.root,self.video)
        self.assertNotEqual(a,b)
        self.assertEqual(a.read_bytes(),original)

    def test_board_batch(self):
        with patch('pad.endpoints',devices), patch('pad.ROOT',self.root), patch('audio_engine.Bus.start'),patch('audio_engine.sd.InputStream'):
            state=self.root/'test-lib.json'
            board=Board(state,False)
            self.addCleanup(board.close)
            board.add([self.video,self.audio])
            self.assertEqual(board.pads[0]['name'],self.video.stem)
            self.assertEqual(Path(board.pads[0]['path']).suffix,'.flac')
            self.assertIsNone(board.playing)
            board.close()
            second=Board(state,False)
            self.addCleanup(second.close)
            self.assertEqual(second.pads[0]['path'],board.pads[0]['path'])
            second.trigger(0)
            self.assertEqual(second.playing,0)
            self.assertTrue(second.engine.effect_active)
            second.stop()
            self.assertFalse(second.engine.effect_active)

if __name__=='__main__':
    unittest.main(verbosity=2)
