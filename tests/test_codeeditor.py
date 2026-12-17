"""Tests for the RapidQB code editor (codeeditor.py).

Runs against real wxPython when available; headless environments use the
in-memory wx emulation installed by conftest.py.
"""

import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import wx  # conftest installs the stub if real wx is unavailable

import codeeditor
from rp_runtime.gui import PForm


class TestCodeEditor(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.editor = codeeditor.RapidQBEditor()
        self.addCleanup(self.tmp.cleanup)

    def tearDown(self):
        try:
            self.editor.form.close()
        except Exception:
            pass
        # allow the output pump timer to stop
        time.sleep(0)

    def _write(self, name, content):
        path = os.path.join(self.tmp.name, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return path

    def test_new_document(self):
        path = self._write('before.rp', 'PRINT 1\n')
        self.editor.load_file(path)
        self.editor.editor.text = "PRINT 2"
        self.editor._dirty = True
        self.assertTrue(self.editor.new_document())
        self.assertEqual(self.editor.editor.text, "")
        self.assertIsNone(self.editor._filename)
        self.assertFalse(self.editor._dirty)
        self.assertEqual(self.editor.form.caption,
                         "untitled.rp - RapidQB Code Editor")
        # the discard prompt auto-answers YES, so changes were saved
        with open(path, encoding='utf-8') as f:
            self.assertEqual(f.read(), "PRINT 2")

    def test_load_and_save(self):
        path = self._write('prog.rp', 'PRINT "hi"\n')
        self.assertTrue(self.editor.load_file(path))
        self.assertEqual(self.editor.editor.text, 'PRINT "hi"\n')
        self.assertFalse(self.editor._dirty)
        self.assertIn('prog.rp', self.editor.form.caption)

        self.editor.editor.text = 'PRINT "changed"\n'
        self.editor._dirty = True
        self.assertTrue(self.editor.save())
        self.assertFalse(self.editor._dirty)
        with open(path, encoding='utf-8') as f:
            self.assertEqual(f.read(), 'PRINT "changed"\n')

    def test_save_to_new_file(self):
        self.editor.editor.text = 'PRINT "x"\n'
        path = os.path.join(self.tmp.name, 'new.rp')
        self.assertTrue(self.editor.save_to(path))
        self.assertEqual(self.editor._filename, os.path.abspath(path))
        self.assertTrue(os.path.exists(path))

    def test_load_missing_file(self):
        self.assertFalse(self.editor.load_file(
            os.path.join(self.tmp.name, 'nope.rp')))

    def test_dirty_flag_on_change(self):
        self.assertFalse(self.editor._dirty)
        self.editor._on_text_changed()
        self.assertTrue(self.editor._dirty)
        self.assertTrue(self.editor.form.caption.startswith('*'))

    def test_vetoed_close_keeps_form(self):
        self.editor._dirty = True
        # simulate the user cancelling the save prompt on close
        self.editor._confirm_discard = lambda: False
        self.editor._on_form_close()
        self.assertTrue(self.editor.form._visible)

    def test_run_program_outputs(self):
        path = self._write('hello.rp', 'PRINT "editor run works"\n')
        self.editor.load_file(path)
        self.assertTrue(self.editor.run_program())
        deadline = time.time() + 30
        while time.time() < deadline and self.editor._running:
            self.editor._drain_output()
            time.sleep(0.05)
        self.editor._drain_output()
        self.assertIn('editor run works', self.editor.output.text)
        self.assertIn('[exit code 0]', self.editor.output.text)
        self.assertFalse(self.editor._running)

    def test_editor_component_wiring(self):
        self.assertIsNotNone(self.editor.editor.onchange)
        self.assertIsNotNone(self.editor.mnu_new.onclick)
        self.assertIsNotNone(self.editor.mnu_runnow.onclick)
        self.assertEqual(self.editor.mnu_runnow.shortcut, 'F5')
        self.assertEqual(self.editor.mnu_runnow.caption, '&Run (F5)')


if __name__ == '__main__':
    unittest.main()
