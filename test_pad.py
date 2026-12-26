from test_support import sample, devices
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import numpy as np
import audio_engine as ae
from pad import Board, QApplication, Qt, ROOT, export_clip, Hotkeys, ctypes, wintypes

class Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        cls.source = sample(cls)

    def test_local_output(self):
        outputs = ae.endpoints()[0]
        if not outputs:
            self.skipTest('No WASAPI playback device')
        dev = outputs[0]
        engine = ae.Engine()
        try:
            engine.connect(dev,None,None,(0,0))
            engine.play(np.zeros((9600,2), np.float32),48000)
            ae.sd.sleep(500)
            self.assertEqual(engine.progress(),1.)
        finally:
            engine.close()

    def test_mix(self):
        dev, other = devices()[0]
        e = ae.Engine()
        e.connect(dev,other,None,(.25,.5))
        with patch.object(ae.Bus,'start'):
            e.play(np.ones((44100,1),np.float32),44100)
        out = np.empty((480,2),np.float32)
        monitor, second = e.buses
        second.feed(np.full_like(out,.25),480,None,None)
        monitor.render(out,480,None,None)
        self.assertTrue(np.allclose(out,.25))
        second.render(out,480,None,None)
        self.assertTrue(np.allclose(out,.75))
        e.seek(.5)
        self.assertAlmostEqual(e.progress(),.5)
        e.stop()
        second.render(out,480,None,None)
        self.assertTrue(np.allclose(out,0))
        e.close()

    def test_auto_mute(self):
        e = ae.Engine()
        monitor, cable = devices()[0]
        e.connect(monitor,cable,None,(.2,.4),auto_mute=True)
        speaker, chat = e.buses
        out = np.empty((480,2),np.float32)
        voice = np.full_like(out,.33)
        def read(bus,expected):
            bus.render(out,480,None,None)
            self.assertTrue(np.allclose(out,expected))
        chat.feed(voice,480,None,None)
        read(chat,.33)
        read(speaker,0)
        chat.feed(voice,480,None,None)
        with patch.object(ae.Bus,'start'):
            e.play(np.full_like(out,.5),48000)
            chat.feed(voice,480,None,None)
            read(chat,.2)
            read(speaker,.1)
            self.assertEqual(e.progress(),1.)
            e.stop(switching=True)
            chat.feed(voice,480,None,None)
            read(chat,0)
            e.stream_file(self.source)
            self.assertTrue(chat.silenced)
            chat.feed(voice,480,None,None)
            self.assertFalse(chat.frames)
        e.stop()
        read(chat,0)
        chat.feed(voice,480,None,None)
        read(chat,.33)
        e.manual_mute=True
        e.update_voice()
        e.stop(switching=True)
        e.stop()
        chat.feed(voice,480,None,None)
        read(chat,0)
        e.close()

    def test_voice_preferences(self):
        import json
        outs = [ae.Device(1,'Local',48000,2),ae.Device(2,'CABLE Input (VB-Audio Virtual Cable)',48000,2)]
        ins = [ae.Device(3,'Test Mic',48000,2)]
        with tempfile.TemporaryDirectory() as td, patch('pad.endpoints',return_value=(outs,ins)), \
              patch.object(ae.Bus,'start'), patch.object(ae.sd,'InputStream') as stream:
            state = Path(td)/'prefs.json'
            w = Board(state,False)
            w.add([self.source],0)
            w.auto_mute = True
            w.mic = ins[0]
            w.connect_audio()
            w.close()
            w = Board(state,False)
            self.assertEqual(w.mic,ins[0])
            self.assertTrue(w.engine.auto_mute)
            self.assertEqual(stream.call_args.kwargs['device'],3)
            w.trigger(0)
            self.assertTrue(w.engine.buses[1].silenced)
            self.assertIn('паузе',w.voice_button.text())
            w.engine.seek(1.)
            w.tick()
            self.assertFalse(w.engine.buses[1].silenced)
            w.toggle_voice()
            w.trigger(0)
            w.stop()
            self.assertTrue(w.engine.buses[1].silenced)
            w.close()
            self.assertTrue(json.loads(state.read_text(encoding='utf-8'))['manual_mute'])
            with patch('pad.endpoints',return_value=(outs,[])):
                w = Board(state,False)
                self.assertIsNone(w.mic)
                w.close()

    def test_hotkeys(self):
        calls = []
        keys = Hotkeys(calls.append, list(range(0x7c,0x88)))
        self.app.installNativeEventFilter(keys)
        try:
            print('Windows registered keys', sorted(keys.keys))
            self.assertIn(0,keys.keys)
            self.assertIn(9,keys.keys)
            for key in (0,9):
                ctypes.windll.user32.PostThreadMessageW(ctypes.windll.kernel32.GetCurrentThreadId(),0x0312,0x5250+key,0)
                self.app.processEvents()
            self.assertEqual(calls,[0,9])
        finally:
            self.app.removeNativeEventFilter(keys)
            keys.release()

    @patch('pad.endpoints', devices)
    def test_board(self):
        with tempfile.TemporaryDirectory() as td:
            state = Path(td)/'t.json'
            w = Board(state,False)
            w.setAttribute(Qt.WA_DontShowOnScreen)
            w.show()
            self.app.processEvents()
            self.assertIsNone(w.engine.mic)
            self.assertIsNone(w.playing)
            w.add([self.source],1)
            w.volume.setValue(22)
            with patch.object(ae.Bus,'start'):
                w.hotkey(1)
                self.assertEqual(w.playing,1)
                w.hotkey(9)
                self.assertIsNone(w.playing)
            w.close()
            second = Board(state,False)
            self.assertEqual(second.pads[1]['name'],self.source.stem)
            self.assertEqual(second.volume.value(),22)
            second.close()

    def test_export(self):
        with tempfile.TemporaryDirectory() as td:
            d = Path(td)/'тест.mp3'
            export_clip(self.source,d,2,5)
            self.assertTrue(4.8 < ae.inspect(d) <=5.)
            self.assertLess(d.stat().st_size,512*1024)

if __name__ == '__main__':
    unittest.main(verbosity=2)
