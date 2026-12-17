"""Tests for the RapidQB code editor (codeeditor.py).

Runs against real wxPython when available; headless environments use the
in-memory wx emulation installed by conftest.py.

The editor runs programs detached (no output capture), so the run tests
patch subprocess.Popen and assert on the launch, not on captured text.
"""

import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import wx  # conftest installs the stub if real wx is unavailable

import codeeditor
from codeeditor import extract_subs, find_in_text
from rp_runtime.gui import PForm


class TestPureHelpers(unittest.TestCase):
    def test_extract_subs(self):
        text = (
            "PRINT \"hi\"\n"
            "SUB Alpha\n"
            "END SUB\n"
            "  function beta(a AS INTEGER) AS STRING\n"
            "END FUNCTION\n"
            "' SUB not-a-sub (comment)\n"
        )
        subs = extract_subs(text)
        self.assertEqual(subs, [("Alpha", 2), ("beta", 4)])

    def test_extract_subs_empty(self):
        self.assertEqual(extract_subs(""), [])

    def test_find_in_text(self):
        text = "one\ntwo three\nthree"
        self.assertEqual(find_in_text(text, "three"), (2, 4))
        self.assertEqual(find_in_text(text, "three", from_line=2), (3, 0))
        self.assertIsNone(find_in_text(text, "missing"))
        self.assertIsNone(find_in_text(text, ""))

    def test_find_in_text_case_insensitive(self):
        self.assertEqual(find_in_text("Hello\nWORLD", "world"), (2, 0))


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

    def _write(self, name, content):
        path = os.path.join(self.tmp.name, name)
        with open(path, 'w', encoding='utf-8') as f:
            f.write(content)
        return path

    # ── file lifecycle ────────────────────────────────────────────────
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

    # ── detached run (no output capture) ─────────────────────────────
    def test_run_program_launches_detached(self):
        path = self._write('hello.rp', 'PRINT "editor run works"\n')
        self.editor.load_file(path)
        with mock.patch.object(codeeditor.subprocess, 'Popen') as popen:
            self.assertTrue(self.editor.run_program())
        self.assertEqual(popen.call_count, 1)
        args, kwargs = popen.call_args
        self.assertEqual(args[0][1:], [codeeditor.os.path.join(
            codeeditor.os.path.dirname(os.path.abspath(
                codeeditor.__file__)), 'rapidp.py'), path])
        self.assertIn('Launched', self.editor.status.caption)

    def test_run_program_no_output_capture(self):
        # Popen is called with pipes nowhere: stdout/stderr are inherited
        path = self._write('hello.rp', 'PRINT 1\n')
        self.editor.load_file(path)
        with mock.patch.object(codeeditor.subprocess, 'Popen') as popen:
            self.editor.run_program()
        kwargs = popen.call_args.kwargs
        self.assertNotIn('stdout', kwargs)
        self.assertNotIn('stderr', kwargs)
        self.assertNotIn('PIPE', repr(kwargs))

    def test_run_program_detached_flags(self):
        path = self._write('hello.rp', 'PRINT 1\n')
        self.editor.load_file(path)
        with mock.patch.object(codeeditor.subprocess, 'Popen') as popen:
            self.editor.run_program()
        kwargs = popen.call_args.kwargs
        if os.name == 'nt':
            self.assertIn('creationflags', kwargs)
        else:
            self.assertTrue(kwargs.get('start_new_session'))

    def test_run_program_unsaved_saves_first(self):
        self.editor.editor.text = 'PRINT 1\n'
        self.editor._dirty = True
        path = os.path.join(self.tmp.name, 'unsaved.rp')
        self.editor._filename = path
        with mock.patch.object(codeeditor.subprocess, 'Popen'):
            self.assertTrue(self.editor.run_program())
        self.assertFalse(self.editor._dirty)
        self.assertTrue(os.path.exists(path))

    # ── function navigator ───────────────────────────────────────────
    def test_navigator_populates_on_load(self):
        path = self._write('nav.rp', "PRINT 1\nSUB Foo\nEND SUB\n"
                                     "FUNCTION Bar() AS INTEGER\nEND FUNCTION\n")
        self.editor.load_file(path)
        self.assertEqual(self.editor._subs, [("Foo", 2), ("Bar", 4)])
        self.assertEqual(self.editor.nav_list.itemcount, 2)
        self.assertEqual(self.editor.nav_list.item(0), 'Foo  :2')
        self.assertEqual(self.editor.nav_list.item(1), 'Bar  :4')

    def test_navigator_search_filters(self):
        path = self._write('nav.rp', "SUB Alpha\nEND SUB\nSUB Beta\nEND SUB\n")
        self.editor.load_file(path)
        self.editor.nav_search.text = "alp"
        self.editor._on_search_changed()
        self.assertEqual(self.editor.nav_list.itemcount, 1)
        self.assertEqual(self.editor.nav_list.item(0), 'Alpha  :1')

    def test_navigator_debounce(self):
        path = self._write('nav.rp', "SUB Foo\nEND SUB\n")
        self.editor.load_file(path)
        self.editor.nav_list.clear()
        self.editor.editor.text = "SUB Foo\nEND SUB\nSUB NewOne\nEND SUB\n"
        self.editor._on_text_changed()
        # debounced: list not yet refreshed
        self.assertEqual(self.editor.nav_list.itemcount, 0)
        self.editor._refresh_navigator()
        self.assertEqual(self.editor.nav_list.itemcount, 2)

    def test_nav_click_jumps_to_sub(self):
        path = self._write('nav.rp', "SUB Foo\nEND SUB\n")
        self.editor.load_file(path)
        self.editor.nav_list.itemindex = 0
        self.editor._on_nav_click()
        self.assertEqual(self.editor.editor.line, 1)

    def test_search_enter_jumps_to_match(self):
        path = self._write('find.rp', "PRINT 1\nPRINT needle\n")
        self.editor.load_file(path)
        self.editor.nav_search.text = "needle"
        self.editor._on_search_key(codeeditor.KEY_RETURN, 0)
        self.assertEqual(self.editor.editor.line, 2)
        self.assertIn('line 2', self.editor.status.caption)

    # ── wiring ────────────────────────────────────────────────────────
    def test_editor_component_wiring(self):
        self.assertIsNotNone(self.editor.editor.onchange)
        self.assertIsNotNone(self.editor.editor.onkeydown)
        self.assertIsNotNone(self.editor.mnu_new.onclick)
        self.assertIsNotNone(self.editor.mnu_runnow.onclick)
        self.assertEqual(self.editor.mnu_runnow.shortcut, 'F5')
        self.assertEqual(self.editor.mnu_runnow.caption, '&Run')
        self.assertEqual(self.editor.nav_search.onchange,
                         self.editor._on_search_changed)
        self.assertEqual(self.editor.nav_list.onclick, self.editor._on_nav_click)

    def test_no_output_widget_exists(self):
        self.assertFalse(hasattr(self.editor, 'output'))


if __name__ == '__main__':
    unittest.main()
