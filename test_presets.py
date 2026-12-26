from test_support import sample, devices
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from pad import Board, QApplication, Qt, ROOT, QMessageBox, QInputDialog, QTimer, QLineEdit

class Presets(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])
        cls.source=sample(cls)
        cls.item=Board.item(cls.source)

    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.state=Path(temp.name)/'library.json'
        self.original=[dict(self.item,name=f'Sound {i}') for i in range(9)]
        self.state.write_text(json.dumps(dict(volume=38,gain2=22,pads=self.original,
            monitor=None,second=None,prefer_cable=True,manual_mute=False,auto_mute=True)),encoding='utf-8')
        for target in ['audio_engine.Bus.start','audio_engine.sd.InputStream']:
            obj=patch(target)
            obj.start()
            self.addCleanup(obj.stop)
        self.enterContext(patch('pad.endpoints',devices))
        self.w=self.board()

    def board(self):
        w=Board(self.state,False)
        self.addCleanup(w.close)
        w.setAttribute(Qt.WA_DontShowOnScreen)
        return w

    def test_legacy_and_bulk_add(self):
        w=self.w
        self.assertEqual(w.pads,self.original)
        with patch.object(Board,'item',side_effect=lambda p:dict(self.item,name=str(p))):
            w.add([str(i) for i in range(1000)])
        self.assertEqual(len(w.presets),113)
        self.assertEqual(w.presets[0]['pads'],self.original)
        self.assertEqual(w.pads[0]['name'],'999')
        self.assertEqual(sum(bool(x) for b in w.presets for x in b['pads']),1009)
        w.close()
        next_w=self.board()
        self.assertEqual(next_w.page,112)
        self.assertEqual(next_w.presets,w.presets)
        self.assertEqual(next_w.gain2,22)
        self.assertEqual(next_w.volume.value(),38)
        next_w.hotkey(11)
        self.assertEqual(next_w.page,0)
        next_w.hotkey(10)
        self.assertEqual(next_w.page,112)

    def test_switch_keeps_voice_muted(self):
        w=self.w
        with patch.object(Board,'ask_name',return_value='Игры'):
            w.new_preset(True)
        w.pads[0]['name']='Дубль'
        self.assertNotEqual(w.presets[0]['pads'][0]['name'],'Дубль')
        w.hotkey(0)
        w.hotkey(10)
        self.assertFalse(w.on_selected_page())
        self.assertTrue(w.engine.buses[1].silenced)
        w.tick()
        w.hotkey(0)
        self.assertEqual(w.playing,0)
        self.assertTrue(w.on_selected_page())
        self.assertTrue(w.engine.buses[1].silenced)
        w.hotkey(11)
        w.replay()
        self.assertIsNone(w.playing)
        self.assertFalse(w.engine.buses[1].silenced)
        self.assertTrue(w.on_selected_page())

    def test_move_delete(self):
        w=self.w
        with patch.object(Board,'ask_name',return_value='Warcraft'):
            w.new_preset()
        w.step_page(-1)
        w.hotkey(4)
        with patch.object(QInputDialog,'getItem',return_value=('Warcraft',True)):
            w.move_pad(4)
        self.assertEqual(w.page,1)
        self.assertEqual(w.playing,0)
        self.assertIsNone(w.presets[0]['pads'][4])
        self.assertEqual(w.pads[0]['name'],'Sound 4')
        with patch.object(QMessageBox,'question',return_value=QMessageBox.No):
            w.delete_preset()
        self.assertEqual(len(w.presets),2)
        with patch.object(QMessageBox,'question',return_value=QMessageBox.Yes):
            w.delete_preset()
            w.delete_preset()
        self.assertEqual(len(w.presets),1)
        self.assertIsNone(w.playing)
        self.assertTrue(self.source.is_file())

    def test_search(self):
        w=self.w
        with patch.object(Board,'ask_name',return_value='Empty'):
            w.new_preset()
        def search_for():
            box=QApplication.activeModalWidget().findChild(QLineEdit)
            box.setText('sound 6')
            box.returnPressed.emit()
        QTimer.singleShot(0,search_for)
        w.search()
        self.assertEqual((w.page,w.selected),(0,6))
        self.assertIsNone(w.playing)

if __name__=='__main__':
    unittest.main()
