#!/usr/bin/env python3
"""RapidQB Code Editor.

A lightweight code editor for RapidQB programs (.rp / .bas) built on the
RapidP wx runtime itself — no form designer, just editing and running:

    python codeeditor.py                 # empty editor
    python codeeditor.py program.rp     # open a file initially

Features: syntax-highlighted editing (wx StyledTextCtrl with a plain
fallback), File menu (New/Open/Save/Save As), F5 to run the current
program through the monolithic interpreter (rapidp.py) with the output
shown in a console panel, dirty-state tracking in the title, and
click-to-line error navigation.
"""

import os
import queue
import subprocess
import sys
import threading

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from rp_runtime.gui import (
    PForm, PMenuItem, PMainMenu, PCodeEditor, PRichEdit, PLabel,
    POpenDialog, PSaveDialog, PTimer, get_app,
)
from rp_runtime.builtins import showmessage, messagebox_func

FILE_PATTERNS = "RapidQB programs (*.rp;*.bas)|*.rp;*.bas|All Files|*.*"
MB_YESNO = 4

_KEY_F5 = 116


class RapidQBEditor:
    """Code editor application controller (headless-testable)."""

    def __init__(self, initial_file=None):
        self._filename = None
        self._dirty = False
        self._encoding = 'utf-8'
        self._output_queue = queue.Queue()
        self._running = False

        self.form = PForm()
        self.form.caption = "RapidQB Code Editor"
        self.form.width = 960
        self.form.height = 680

        self.editor = PCodeEditor(self.form)
        self.editor.left = 0
        self.editor.top = 0
        self.editor.width = 960
        self.editor.height = 600
        self.editor.fontname = "Consolas"
        self.editor.fontsize = 11
        self.editor.autocompletelist = self.editor._KEYWORDS

        self.output = PRichEdit(self.form)
        self.output.left = 0
        self.output.top = 604
        self.output.width = 960
        self.output.height = 56
        self.output.readonly = 1
        self.output.fontname = "Consolas"
        self.output.fontsize = 10

        self.status = PLabel(self.form)
        self.status.left = 0
        self.status.top = 662
        self.status.width = 960
        self.status.height = 20
        self.status.caption = "Ready"

        self._build_menu()

        self.editor.onchange = self._on_text_changed
        self.editor.onkeydown = self._on_key_down
        self.form.onclose = self._on_form_close
        self.form.onresize = self._on_form_resize

        # Drain run output into the console panel without blocking the UI.
        self._pump = PTimer()
        self._pump.interval = 100
        self._pump.ontimer = self._drain_output
        self._pump.enabled = True

        if initial_file:
            self.load_file(initial_file)
        self._update_title()

    # ── menu ──────────────────────────────────────────────────────────
    def _build_menu(self):
        self.menu = PMainMenu(self.form)

        self.mnu_file = PMenuItem(self.menu)
        self.mnu_file.caption = "&File"

        self.mnu_new = PMenuItem(self.mnu_file)
        self.mnu_new.caption = "&New"
        self.mnu_new.onclick = self.new_document

        self.mnu_open = PMenuItem(self.mnu_file)
        self.mnu_open.caption = "&Open..."
        self.mnu_open.onclick = self.open_dialog

        self.mnu_save = PMenuItem(self.mnu_file)
        self.mnu_save.caption = "&Save"
        self.mnu_save.onclick = self.save

        self.mnu_saveas = PMenuItem(self.mnu_file)
        self.mnu_saveas.caption = "Save &As..."
        self.mnu_saveas.onclick = self.save_as

        self.mnu_exit = PMenuItem(self.mnu_file)
        self.mnu_exit.caption = "E&xit"
        self.mnu_exit.onclick = self.close

        self.mnu_run = PMenuItem(self.menu)
        self.mnu_run.caption = "&Run"

        self.mnu_runnow = PMenuItem(self.mnu_run)
        self.mnu_runnow.caption = "&Run (F5)"
        self.mnu_runnow.shortcut = "F5"
        self.mnu_runnow.onclick = self.run_program

        self.mnu_help = PMenuItem(self.menu)
        self.mnu_help.caption = "&Help"

        self.mnu_about = PMenuItem(self.mnu_help)
        self.mnu_about.caption = "&About"
        self.mnu_about.onclick = self.show_about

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
        # The EVT_CLOSE path: confirm, then actually close.
        if self._dirty and not self._confirm_discard():
            return
        self._pump.enabled = False
        self.form.close()

    # ── run ───────────────────────────────────────────────────────────
    def run_program(self):
        if self._running:
            self.set_status("A program is already running")
            return False
        if self._dirty or self._filename is None:
            if not self.save():
                return False
        self._running = True
        self.set_status(f"Running {self._filename} ...")
        thread = threading.Thread(target=self._run_thread, daemon=True)
        thread.start()
        return True

    def _run_thread(self):
        repo = os.path.dirname(os.path.abspath(__file__))
        rapidp = os.path.join(repo, 'rapidp.py')
        try:
            proc = subprocess.run(
                [sys.executable, rapidp, self._filename],
                cwd=repo, capture_output=True, text=True,
                encoding='utf-8', errors='replace', timeout=60)
            self._output_queue.put(('out', proc.stdout))
            if proc.stderr:
                self._output_queue.put(('err', proc.stderr))
            self._output_queue.put(('done', f"[exit code {proc.returncode}]"))
        except subprocess.TimeoutExpired:
            self._output_queue.put(('err', "[program timed out after 60s]"))
            self._output_queue.put(('done', '[timeout]'))
        except Exception as exc:
            self._output_queue.put(('err', f"[cannot run: {exc}]"))
            self._output_queue.put(('done', '[error]'))

    def _drain_output(self):
        while True:
            try:
                kind, text = self._output_queue.get_nowait()
            except queue.Empty:
                return
            if kind == 'done':
                self._running = False
                self.set_status(f"Finished {text}")
                self.output.text = self.output.text + f"\n{text}\n"
            else:
                self.output.text = self.output.text + text

    # ── editor state ──────────────────────────────────────────────────
    def _on_text_changed(self):
        self._dirty = True
        self._update_title()

    def _on_key_down(self, key_code, shift):
        if key_code == _KEY_F5:
            self.run_program()
        self._update_caret_status()

    def _update_caret_status(self):
        line = self.editor.line
        col = self.editor.caretx
        self.set_status(f"Ln {line}, Col {col + 1}")

    def _on_form_resize(self):
        w = self.form.width
        self.editor.width = w
        self.output.width = w
        self.output.height = self.form.height - 620
        self.status.width = w

    def _update_title(self):
        name = os.path.basename(self._filename) if self._filename else "untitled.rp"
        star = "*" if self._dirty else ""
        self.form.caption = f"{star}{name} - RapidQB Code Editor"

    def set_status(self, text):
        self.status.caption = str(text)

    def show_about(self):
        showmessage("RapidQB Code Editor\n\nBuilt with the RapidP wx runtime.\n"
                    "F5 runs the current program via rapidp.py.")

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
