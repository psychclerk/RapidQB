#!/usr/bin/env python3
"""RapidQB Code Editor (pro).

A standalone code editor for RapidQB programs (.rp / .bas) built on the
RapidP wx runtime — no form designer.

    python codeeditor.py                 # empty editor
    python codeeditor.py program.rp     # open a file initially

Features:
- syntax-highlighted editing (wx StyledTextCtrl; container-based
  highlighting on Scintilla 5.x builds, plain fallback otherwise)
- function navigator on the right: live list of every SUB/FUNCTION;
  click to jump; a search bar above it filters functions and jumps
  to in-file matches
- F5 runs the program through the monolithic interpreter (rapidp.py)
  in its own console/window — no output capturing
- Ctrl+S save, Ctrl+N new, dirty-state tracking, close vetoing,
  status bar with caret position
"""

import os
import re
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rp_runtime.gui import (
    PForm, PMenuItem, PMainMenu, PCodeEditor, PEdit, PListBox, PLabel,
    POpenDialog, PSaveDialog, PTimer, get_app,
)
from rp_runtime.builtins import showmessage, messagebox_func

FILE_PATTERNS = "RapidQB programs (*.rp;*.bas)|*.rp;*.bas|All Files|*.*"
MB_YESNO = 4

KEY_F5 = 116
KEY_S = 83
KEY_N = 78
KEY_RETURN = 13

NAV_WIDTH = 220

_SUB_RE = re.compile(r'\s*(SUB|FUNCTION)\s+(\w+)', re.IGNORECASE)


def extract_subs(text):
    """Pure helper: [(name, line_number)] for each SUB/FUNCTION."""
    subs = []
    for i, line in enumerate(text.split('\n'), 1):
        m = _SUB_RE.match(line)
        if m:
            subs.append((m.group(2), i))
    return subs


def find_in_text(text, needle, from_line=0):
    """Pure helper: (line_number, column) of first case-insensitive match
    at or after *from_line*, or None."""
    if not needle:
        return None
    lines = text.split('\n')
    for i in range(max(0, from_line), len(lines)):
        col = lines[i].lower().find(needle.lower())
        if col >= 0:
            return (i + 1, col)
    return None


class RapidQBEditor:
    """Code editor application controller (headless-testable)."""

    def __init__(self, initial_file=None):
        self._filename = None
        self._dirty = False
        self._encoding = 'utf-8'
        self._subs = []          # [(name, line)] in the current document

        self.form = PForm()
        self.form.caption = "RapidQB Code Editor"
        self.form.width = 1100
        self.form.height = 700

        edit_width = self._edit_width()

        self.editor = PCodeEditor(self.form)
        self.editor.left = 0
        self.editor.top = 0
        self.editor.width = edit_width
        self.editor.height = self.form.height
        self.editor.fontname = "Consolas"
        self.editor.fontsize = 11
        self.editor.autocompletelist = PCodeEditor._KEYWORDS

        # ── right panel: function search + navigator ──────────────────
        self.nav_search = PEdit(self.form)
        self.nav_search.left = edit_width + 8
        self.nav_search.top = 8
        self.nav_search.width = NAV_WIDTH - 16
        self.nav_search.height = 24

        self.nav_list = PListBox(self.form)
        self.nav_list.left = edit_width + 8
        self.nav_list.top = 40
        self.nav_list.width = NAV_WIDTH - 16
        self.nav_list.height = self.form.height - 80

        self.status = PLabel(self.form)
        self.status.left = 0
        self.status.top = self.form.height - 22
        self.status.width = edit_width
        self.status.height = 20
        self.status.caption = "Ready"

        self._build_menu()

        self.editor.onchange = self._on_text_changed
        self.editor.onkeydown = self._on_key_down
        self.nav_search.onchange = self._on_search_changed
        self.nav_search.onkeydown = self._on_search_key
        self.nav_list.onclick = self._on_nav_click
        self.form.onclose = self._on_form_close
        self.form.onresize = self._on_form_resize

        # Debounce navigator refresh while typing.
        self._nav_timer = PTimer()
        self._nav_timer.interval = 250
        self._nav_timer.ontimer = self._refresh_navigator
        self._nav_timer.enabled = False
        self._nav_pending = False

        if initial_file:
            self.load_file(initial_file)
        self.refresh_navigator()
        self._update_title()

    # ── layout helpers ────────────────────────────────────────────────
    def _edit_width(self):
        return max(200, self.form.width - NAV_WIDTH)

    # ── menu ──────────────────────────────────────────────────────────
    def _build_menu(self):
        self.menu = PMainMenu(self.form)

        self.mnu_file = PMenuItem(self.menu)
        self.mnu_file.caption = "&File"

        self.mnu_new = PMenuItem(self.mnu_file)
        self.mnu_new.caption = "&New"
        self.mnu_new.shortcut = "Ctrl+N"
        self.mnu_new.onclick = self.new_document

        self.mnu_open = PMenuItem(self.mnu_file)
        self.mnu_open.caption = "&Open..."
        self.mnu_open.onclick = self.open_dialog

        self.mnu_save = PMenuItem(self.mnu_file)
        self.mnu_save.caption = "&Save"
        self.mnu_save.shortcut = "Ctrl+S"
        self.mnu_save.onclick = self.save

        self.mnu_saveas = PMenuItem(self.mnu_file)
        self.mnu_saveas.caption = "Save &As..."
        self.mnu_saveas.onclick = self.save_as

        self.mnu_sep = PMenuItem(self.mnu_file)
        self.mnu_sep.caption = "-"

        self.mnu_exit = PMenuItem(self.mnu_file)
        self.mnu_exit.caption = "E&xit"
        self.mnu_exit.onclick = self.close

        self.mnu_run = PMenuItem(self.menu)
        self.mnu_run.caption = "&Run"

        self.mnu_runnow = PMenuItem(self.mnu_run)
        self.mnu_runnow.caption = "&Run"
        self.mnu_runnow.shortcut = "F5"
        self.mnu_runnow.onclick = self.run_program

        self.mnu_help = PMenuItem(self.menu)
        self.mnu_help.caption = "&Help"

        self.mnu_about = PMenuItem(self.mnu_help)
        self.mnu_about.caption = "&About"
        self.mnu_about.onclick = self.show_about

    # ── function navigator ────────────────────────────────────────────
    def _on_text_changed(self):
        self._dirty = True
        self._update_title()
        self._nav_pending = True
        self._nav_timer.interval = 250
        self._nav_timer.enabled = True

    def _refresh_navigator(self):
        if self._nav_pending:
            self.refresh_navigator()

    def refresh_navigator(self):
        self._nav_timer.enabled = False
        self._nav_pending = False
        text = self.editor.text
        self._subs = extract_subs(text)
        needle = self.nav_search.text
        self.nav_list.clear()
        shown = 0
        for name, line in self._subs:
            if not needle or needle.lower() in name.lower():
                self.nav_list.additems(f"{name}  :{line}")
                shown += 1
        self.set_status(f"{len(self._subs)} functions" +
                        (f", {shown} shown" if shown != len(self._subs) else ""))

    def _on_nav_click(self):
        idx = self.nav_list.itemindex
        if idx < 0 or not self._subs:
            return
        entry = self.nav_list.item(idx)
        name = entry.split('  :')[0] if '  :' in entry else entry
        self.editor.gotosub(name)

    def _on_search_changed(self):
        self.refresh_navigator()

    def _on_search_key(self, key_code, shift):
        if key_code == KEY_RETURN:
            needle = self.nav_search.text
            if not needle:
                return
            # Jump to the first in-file match not already at the caret,
            # wrapping once around the document.
            text = self.editor.text
            start_line = max(0, getattr(self.editor, 'line', 1) - 1)
            hit = find_in_text(text, needle, from_line=start_line)
            if hit is None and start_line > 0:
                hit = find_in_text(text, needle, from_line=0)
            if hit is not None:
                self.editor.gotoline(hit[0])
                self.set_status(f"Found '{needle}' at line {hit[0]}, col {hit[1] + 1}")
            else:
                self.set_status(f"'{needle}' not found")
        elif key_code == KEY_F5:
            self.run_program()

    # ── file operations ───────────────────────────────────────────────
    def load_file(self, path):
        path = os.path.abspath(path)
        if not os.path.isfile(path):
            self.set_status(f"File not found: {path}")
            return False
        try:
            with open(path, 'r', encoding=self._encoding, errors='replace') as f:
                text = f.read()
        except OSError as exc:
            self.set_status(f"Cannot open: {exc}")
            return False
        self.editor.text = text
        self._filename = path
        self._dirty = False
        self._update_title()
        self.refresh_navigator()
        self.set_status(f"Opened {path}")
        return True

    def save(self):
        if self._filename is None:
            return self.save_as()
        return self.save_to(self._filename)

    def save_as(self):
        dlg = PSaveDialog()
        dlg.filter = FILE_PATTERNS
        if self._filename:
            dlg.filename = self._filename
        if not dlg.execute:
            return False
        return self.save_to(dlg.filename)

    def save_to(self, path):
        try:
            with open(path, 'w', encoding=self._encoding) as f:
                f.write(self.editor.text)
        except OSError as exc:
            self.set_status(f"Cannot save: {exc}")
            return False
        self._filename = os.path.abspath(path)
        self._dirty = False
        self._update_title()
        self.set_status(f"Saved {self._filename}")
        return True

    def new_document(self):
        if not self._confirm_discard():
            return False
        self.editor.text = ""
        self._filename = None
        self._dirty = False
        self._update_title()
        self.refresh_navigator()
        self.set_status("New program")
        return True

    def open_dialog(self):
        if not self._confirm_discard():
            return False
        dlg = POpenDialog()
        dlg.filter = FILE_PATTERNS
        if not dlg.execute:
            return False
        return self.load_file(dlg.filename)

    def _confirm_discard(self):
        if not self._dirty:
            return True
        result = messagebox_func(0, "Save changes to the current program?",
                                 "RapidQB Code Editor", MB_YESNO)
        if result == 6:  # IDYES
            return self.save()
        return True

    def close(self):
        if self._confirm_discard():
            self.form.close()

    def _on_form_close(self):
        # Return False vetoes the close (unsaved changes kept open).
        if self._dirty and not self._confirm_discard():
            return False
        self._nav_timer.enabled = False
        return True

    # ── run (detached — no output capture) ────────────────────────────
    def run_program(self):
        if self._dirty or self._filename is None:
            if not self.save():
                return False
        repo = os.path.dirname(os.path.abspath(__file__))
        rapidp = os.path.join(repo, 'rapidp.py')
        try:
            if os.name == 'nt':
                subprocess.Popen(
                    [sys.executable, rapidp, self._filename],
                    cwd=repo, creationflags=subprocess.CREATE_NEW_CONSOLE)
            else:
                subprocess.Popen(
                    [sys.executable, rapidp, self._filename],
                    cwd=repo, start_new_session=True)
        except Exception as exc:
            self.set_status(f"Cannot run: {exc}")
            return False
        self.set_status(f"Launched {self._filename}")
        return True

    # ── editor state ──────────────────────────────────────────────────
    def _on_key_down(self, key_code, shift):
        ctrl = (shift & 2) != 0
        if key_code == KEY_F5:
            self.run_program()
        elif ctrl and key_code == KEY_S:
            self.save()
        elif ctrl and key_code == KEY_N:
            self.new_document()
        self._update_caret_status()

    def _update_caret_status(self):
        line = getattr(self.editor, 'line', 1)
        col = getattr(self.editor, 'caretx', 0)
        self.set_status(f"Ln {line}, Col {col + 1}")

    def _on_form_resize(self):
        edit_width = self._edit_width()
        self.editor.width = edit_width
        self.editor.height = self.form.height
        self.nav_search.left = edit_width + 8
        self.nav_list.left = edit_width + 8
        self.nav_list.height = self.form.height - 80
        self.status.width = edit_width
        self.status.top = self.form.height - 22

    def _update_title(self):
        name = os.path.basename(self._filename) if self._filename else "untitled.rp"
        star = "*" if self._dirty else ""
        self.form.caption = f"{star}{name} - RapidQB Code Editor"

    def set_status(self, text):
        self.status.caption = str(text)

    def show_about(self):
        showmessage("RapidQB Code Editor\n\nBuilt with the RapidP wx runtime.\n"
                    "F5 runs the program in its own console.\n"
                    "Ctrl+S saves, Ctrl+N new, Enter in the search bar jumps to matches.")

    # ── app lifecycle ─────────────────────────────────────────────────
    def show(self):
        self.form.show()

    def run(self):
        self.form.showmodal()


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    initial = None
    if argv and not argv[0].startswith('-'):
        initial = argv[0]
    editor = RapidQBEditor(initial_file=initial)
    editor.show()
    editor.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
