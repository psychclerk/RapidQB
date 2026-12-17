"""GUI unit tests for the wxPython-based rp_runtime.gui.

Runs against real wxPython when available; in headless environments the
in-memory wx emulation (tests/wx_stubs.py, installed by conftest.py) is
used so the runtime's component logic and API surface are still verified.
"""

import os
import sys
import unittest

import wx

from rp_runtime.gui import (
    PForm, PButton, PLabel, PEdit, PCheckBox, PRadioButton, PComboBox,
    PListBox, PPanel, PCanvas, PTimer, PProgressBar, PStringList, PIni,
    PMemoryStream, PFileStream, PFont, PStatusBar, PMainMenu, PMenuItem,
    PPopupMenu, PTreeView, PListView, PTrackBar, PScrollBar, PCodeEditor,
    PImageList, PIcon, PLine, PStringGrid,
)


class TestLifecycleMembers(unittest.TestCase):
    """Members of the full widget lifecycle (props/methods/events the
    codegen COMPONENT_REGISTRY documents)."""

    def _form(self):
        return PForm()

    def test_widget_tag_cursor_hint(self):
        f = self._form()
        b = PButton(f)
        b.tag = 7
        self.assertEqual(b.tag, 7)
        b.cursor = 'crhourglass'
        self.assertEqual(b.cursor, 'crhourglass')
        b.hint = 'Click me'
        b.showhint = 1
        self.assertEqual(b.hint, 'Click me')
        self.assertEqual(b.showhint, 1)
        b.taborder = 2
        self.assertEqual(b.taborder, 2)
        f.close()

    def test_widget_popupmenu(self):
        f = self._form()
        b = PButton(f)
        pm = PPopupMenu()
        pm.additem('Cut')
        b.popupmenu = pm
        self.assertIs(b.popupmenu, pm)
        self.assertEqual(pm._items, ['Cut'])
        f.close()

    def test_pobject_tag(self):
        t = PTimer()
        t.tag = 'x'
        self.assertEqual(t.tag, 'x')

    def test_form_windowstate(self):
        f = self._form()
        f.windowstate = 2
        self.assertEqual(f.windowstate, 2)
        f.windowstate = 0
        self.assertEqual(f.windowstate, 0)
        f.close()

    def test_form_alphablend(self):
        f = self._form()
        f.alphablendvalue = 128
        self.assertEqual(f.alphablendvalue, 128)
        self.assertEqual(f.alphablend, 1)
        self.assertEqual(f.alphaBlend, 1)  # camelCase alias
        f.alphablend = 0
        self.assertEqual(f.alphablendvalue, 255)
        f.close()

    def test_form_lifecycle_events(self):
        f = self._form()
        called = []
        f.onclose = lambda: called.append('close')
        f.onshow = lambda: called.append('show')
        f.onactivate = lambda: called.append('activate')
        f.ondeactivate = lambda: called.append('deactivate')
        f.onpaint = lambda: called.append('paint')
        f.show()
        self.assertIn('show', called)
        f.close()

    def test_form_modal_disables_other_toplevels(self):
        """showmodal's modal mechanism must work on builds without the
        removed wx MakeModal API (wxWidgets 3.3+): other top-level
        windows are disabled while modal and re-enabled afterwards."""
        f1 = self._form()
        f2 = self._form()
        f1.show()
        self.assertTrue(f1.widget.IsEnabled())

        f2._set_modal(True)
        self.assertFalse(f1.widget.IsEnabled())
        self.assertTrue(f2.widget.IsEnabled())

        f2._set_modal(False)
        self.assertTrue(f1.widget.IsEnabled())
        f1.close()
        f2.close()

    def test_dpi_change_relayouts_widgets(self):
        """A DPI change must re-apply the design-unit geometry of every
        widget on the affected top-level window (per-monitor scaling)."""
        f = self._form()
        b = PButton(f)
        b.left = 10
        b.top = 20
        b.width = 120
        b.height = 40

        # Simulate a DPI change on the frame (wx >= 3.3 sends EVT_DPI_CHANGED)
        f.widget._dispatch(wx.EVT_DPI_CHANGED,
                           wx.Event(wx.EVT_DPI_CHANGED, f.widget))

        # Geometry is derived from design units again — unchanged values,
        # re-scaled through the (identity) stub DPI conversion.
        self.assertEqual((b.widget._pos.x, b.widget._pos.y), (10, 20))
        self.assertEqual((b.widget._size.x, b.widget._size.y), (120, 40))
        f.close()

    def test_dpi_awareness_helpers(self):
        from rp_runtime import gui
        self.assertTrue(callable(gui.get_dpi_scale))
        scale = gui.get_dpi_scale()
        self.assertGreaterEqual(scale, 1.0)

        # Event coordinate conversion: widget-qualified with fallback
        event = wx.MouseEvent(wx.EVT_LEFT_DOWN, None, 100, 50)
        x, y = gui._event_pos_design(self._form().widget, event)
        self.assertEqual((x, y), (100, 50))

    def test_process_dpi_aware_noop_on_non_windows(self):
        from rp_runtime import gui
        import platform
        if platform.system() != 'Windows':
            # must be a safe no-op where there is no user32/shcore
            self.assertIsNone(gui._set_process_dpi_aware())

    def test_process_dpi_aware_windows_cascade(self):
        """On win32 the newest awareness API is tried first and each
        failure falls back to the next-oldest one."""
        from rp_runtime import gui
        import types

        calls = []

        def make_ctypes(ctx_ok, shcore_ok, user32_ok):
            user32 = types.SimpleNamespace(
                SetProcessDpiAwarenessContext=lambda ctx: calls.append(
                    ('ctx', ctx)) or (ctx_ok),
                SetProcessDPIAware=lambda: calls.append(
                    ('dpiaware',)) or (user32_ok))
            shcore = types.SimpleNamespace(
                SetProcessDpiAwareness=lambda v: calls.append(
                    ('shcore', v)) or (0 if shcore_ok else 1))
            fake = types.ModuleType('ctypes')
            fake.windll = types.SimpleNamespace(user32=user32, shcore=shcore)
            fake.c_void_p = int
            return fake

        real_platform = gui.sys.platform
        try:
            gui.sys.platform = 'win32'

            # newest API succeeds
            calls.clear()
            saved = sys.modules.get('ctypes')
            sys.modules['ctypes'] = make_ctypes(1, 1, 1)
            try:
                gui._set_process_dpi_aware()
            finally:
                if saved is not None:
                    sys.modules['ctypes'] = saved
                else:
                    del sys.modules['ctypes']
            self.assertEqual(calls, [('ctx', -4)])

            # context API unavailable -> shcore path
            calls.clear()
            sys.modules['ctypes'] = make_ctypes(0, 1, 1)
            try:
                gui._set_process_dpi_aware()
            finally:
                del sys.modules['ctypes']
            self.assertEqual(calls, [('ctx', -4), ('shcore', 2)])

            # everything fails -> plain SetProcessDPIAware
            calls.clear()
            sys.modules['ctypes'] = make_ctypes(0, 0, 1)
            try:
                gui._set_process_dpi_aware()
            finally:
                del sys.modules['ctypes']
            self.assertEqual(calls, [('ctx', -4), ('shcore', 2),
                                     ('dpiaware',)])
        finally:
            gui.sys.platform = real_platform

    def test_dpi_options_set_before_app_creation(self):
        from rp_runtime import gui
        gui._init_dpi()
        self.assertEqual(wx.SystemOptions.GetOptionInt(
            'msw.per-monitor-dpi'), 1)

    def test_form_autosize_icon_help(self):
        f = self._form()
        f.autosize = 1
        self.assertEqual(f.autosize, 1)
        f.helpfile = 'help.hlp'
        f.helpcontext = 99
        self.assertEqual(f.helpfile, 'help.hlp')
        self.assertEqual(f.helpcontext, 99)
        f.borderstyle = 'bsdialog'
        f.formstyle = 'fsnormal'
        self.assertEqual(f.formstyle, 'fsnormal')
        f.close()

    def test_canvas_pen_brush_and_textout(self):
        import tempfile, os
        f = self._form()
        c = PCanvas(f)
        c.pencolor = 0xFF
        c.penwidth = 3
        c.brushcolor = 0xFF00
        self.assertEqual(c.pencolor, 0xFF)
        self.assertEqual(c.penwidth, 3)
        self.assertEqual(c.brushcolor, 0xFF00)
        c.textout(1, 1, 'hi')
        self.assertEqual(len(c._prims), 1)

        png = os.path.join(tempfile.gettempdir(), 'rapidp_canvas_test.png')
        try:
            c.savetofile(png)
            self.assertTrue(os.path.exists(png))
            c.cls()
            self.assertEqual(len(c._prims), 0)
            c.loadfromfile(png)
            self.assertEqual(len(c._prims), 1)
        finally:
            if os.path.exists(png):
                os.unlink(png)
        f.close()

    def test_canvas_onpaint_event(self):
        f = self._form()
        c = PCanvas(f)
        paints = []
        c.onpaint = lambda: paints.append(1)
        c.widget._dispatch(wx.EVT_PAINT, wx.PaintEvent(wx.EVT_PAINT, c.widget))
        self.assertEqual(paints, [1])
        f.close()

    def test_panel_bevels_and_onresize(self):
        f = self._form()
        p = PPanel(f)
        p.bevelinner = 1
        p.bevelouter = 2
        p.borderstyle = 1
        self.assertEqual(p.bevelinner, 1)
        self.assertEqual(p.bevelouter, 2)
        resizes = []
        p.onresize = lambda: resizes.append(1)
        self.assertIsNotNone(p.onresize)
        f.close()

    def test_edit_borderstyle_alignment(self):
        f = self._form()
        e = PEdit(f)
        e.borderstyle = 0
        self.assertEqual(e.borderstyle, 0)
        e.alignment = 2
        self.assertEqual(e.alignment, 2)
        e.passwordchar = '*'
        self.assertEqual(e.passwordchar, '*')
        f.close()

    def test_checkbox_state(self):
        f = self._form()
        c = PCheckBox(f)
        c.checked = 1
        self.assertEqual(c.state, 1)
        f.close()

    def test_listbox_multiselect_sorted(self):
        f = self._form()
        lb = PListBox(f)
        lb.multiselect = 1
        self.assertEqual(lb.multiselect, 1)
        self.assertEqual(lb.sorted, 0)  # creation-only style; defaults to unsorted
        f.close()

    def test_richedit_scrollbars_borderstyle(self):
        f = self._form()
        r = type(f)  # noqa
        from rp_runtime.gui import PRichEdit
        re_ = PRichEdit(f)
        re_.scrollbars = 2
        self.assertEqual(re_.scrollbars, 2)
        re_.borderstyle = 0
        self.assertEqual(re_.borderstyle, 0)
        self.assertGreaterEqual(re_.linecount, 1)
        f.close()

    def test_progressbar_min(self):
        f = self._form()
        pb = PProgressBar(f)
        pb.min = 10
        self.assertEqual(pb.min, 10)
        f.close()

    def test_scrollbar_kind_and_onchange(self):
        f = self._form()
        sb = PScrollBar(f)
        sb.kind = 1
        self.assertEqual(sb.kind, 1)
        events = []
        sb.onchange = lambda: events.append(1)
        self.assertIsNotNone(sb.onchange)
        f.close()

    def test_statusbar_panels(self):
        f = self._form()
        sb = PStatusBar(f)
        sb.panels = ['A', 'B']
        self.assertEqual(sb.panelcount, 2)
        self.assertEqual(sb.panels, ['A', 'B'])
        sb.addpanel('C')
        self.assertEqual(sb.panelcount, 3)
        sb.simplepanel = 1
        self.assertEqual(sb.simplepanel, 1)
        f.close()

    def test_menuitem_checked_shortcut_clear(self):
        f = self._form()
        mm = PMainMenu(f)
        mi = PMenuItem(mm)
        mi.caption = '&File'
        mi.shortcut = 'Ctrl+Q'
        self.assertEqual(mi.shortcut, 'Ctrl+Q')
        mi.checked = 1
        self.assertEqual(mi.checked, 1)
        mi.clear()
        f.close()

    def test_menuitem_empty_caption_at_creation(self):
        """PMenuItems created inside CREATE blocks get their caption AFTER
        construction; wx refuses empty menu titles, so the runtime must
        tolerate the empty-caption window (regression: wxAssertionError
        'can't append menu with empty title')."""
        f = self._form()
        mm = PMainMenu(f)
        file_menu = PMenuItem(mm)      # empty caption at this point
        new_item = PMenuItem(file_menu)
        save_item = PMenuItem(file_menu)
        file_menu.caption = '&File'
        new_item.caption = '&New'
        save_item.caption = '&Save'
        self.assertEqual(file_menu.caption, '&File')
        self.assertEqual(new_item.caption, '&New')
        self.assertEqual(len(mm.widget._menus), 1)
        self.assertEqual(mm.widget._menus[0][1], '&File')
        clicked = []
        new_item._wx_item  # leaf item exists
        f.close()

    def test_line_coordinates(self):
        f = self._form()
        l = PLine(f)
        l.x1 = 10
        l.y1 = 20
        l.width = 100
        l.height = 2
        self.assertEqual(l.x1, 10)
        self.assertEqual(l.y1, 20)
        self.assertEqual(l.x2, 110)
        self.assertEqual(l.y2, 22)
        f.close()

    def test_stream_read_write_nums(self):
        import tempfile
        fs = PFileStream()
        path = os.path.join(tempfile.gettempdir(), 'rapidp_stream_test.dat')
        fs.open(path, 1)
        fs.writenum(10)
        fs.writenum(20)
        fs.writeline('text')
        fs.close()
        fs.open(path, 0)
        self.assertEqual(fs.readnum(), 10)
        self.assertEqual(fs.readnum(), 20)
        self.assertGreater(fs.size, 0)
        self.assertEqual(fs.readline(), 'text')
        fs.position = 0
        self.assertEqual(fs.position, 0)
        fs.close()
        os.unlink(path)

    def test_icon_and_imagelist(self):
        ic = PIcon()
        ic.filename = 'app.ico'
        self.assertEqual(ic.filename, 'app.ico')
        il = PImageList(32, 32)
        self.assertEqual(il.width, 32)
        self.assertEqual(il.height, 32)
        il.addimages('a.png', 'b.png')
        self.assertEqual(il.count, 2)
        il.clear()
        self.assertEqual(il.count, 0)

    def test_treeview_events(self):
        f = self._form()
        tv = PTreeView(f)
        fired = []
        tv.onchange = lambda: fired.append('change')
        tv.onexpanded = lambda: fired.append('expanded')
        tv.oncollapsed = lambda: fired.append('collapsed')
        self.assertIsNotNone(tv.onchange)
        self.assertIsNotNone(tv.onexpanded)
        self.assertIsNotNone(tv.oncollapsed)
        f.close()

    def test_listview_view_props_and_events(self):
        f = self._form()
        lv = PListView(f)
        lv.columns = ['Name', 'Age']
        self.assertEqual(lv.columns, ['Name', 'Age'])
        lv.viewstyle = 0
        lv.multiselect = 0
        self.assertEqual(lv.multiselect, 0)
        lv.gridlines = 1
        self.assertEqual(lv.gridlines, 1)
        lv.sorttype = 0
        lv.sortcolumn = 1
        lv.checkboxes = 1
        self.assertEqual(lv.checkboxes, 1)
        for evt in ('onchange', 'oncolumnclick', 'onitemclick', 'onitemcheck', 'onclick'):
            setattr(lv, evt, lambda: None)
        self.assertIsNotNone(lv.oncolumnclick)
        self.assertIsNotNone(lv.onitemcheck)
        f.close()

    def test_trackbar_tickfrequency(self):
        f = self._form()
        tb = PTrackBar(f)
        tb.tickfrequency = 10
        self.assertEqual(tb.tickfrequency, 10)
        f.close()

    def test_codeeditor_selection_and_autocomplete(self):
        f = self._form()
        ce = PCodeEditor(f)
        ce.text = 'SUB Test\nEND SUB\n'
        ce.selstart = 0
        ce.sellength = 3
        self.assertEqual(ce.sellength, 3)
        self.assertEqual(ce.seltext, ce.text[:3])
        self.assertGreaterEqual(ce.linecount, 2)
        ce.autocompletelist = 'PRINT, INPUT, DIM'
        self.assertEqual(ce.autocompletelist, 'PRINT, INPUT, DIM')
        ce.highlighttypes = 'BASIC'
        self.assertEqual(ce.highlighttypes, 'BASIC')
        ce.wordwrap = 1
        self.assertEqual(ce.wordwrap, 1)
        ce.borderstyle = 0
        self.assertEqual(ce.borderstyle, 0)
        f.close()

    def test_stringgrid_lifecycle_members(self):
        f = self._form()
        g = PStringGrid(f)
        g.rowheight = 24
        self.assertEqual(g.rowheight, 24)
        g.fixedrows = 0
        g.fixedcols = 0
        self.assertEqual(g.fixedrows, 0)
        self.assertEqual(g.fixedcols, 0)
        g.gridlinewidth = 1
        self.assertEqual(g.gridlinewidth, 1)
        g.addrow('a', 'b')
        self.assertEqual(g.cells, [['a', 'b']])
        g.cells = [['x', 'y']]
        self.assertEqual(g.cell(0, 1), 'y')
        g.ondrawcell = lambda: None
        self.assertIsNotNone(g.ondrawcell)
        f.close()

    def test_registry_completeness(self):
        """Every member the codegen COMPONENT_REGISTRY documents must exist
        on the runtime class (instance-level)."""
        import re
        from compiler.codegen import COMPONENT_REGISTRY
        src = open(os.path.join(os.path.dirname(os.path.dirname(
            os.path.abspath(__file__))), 'compiler', 'codegen.py')).read()
        m = re.search(r"def visit_CreateStatementNode.*?gui_types = \{(.*?)\}",
                      src, re.S)
        typemap = dict(re.findall(r"'([A-Z0-9]+)':\s*'([A-Za-z]+)'", m.group(1)))

        f = self._form()
        for ctype, data in COMPONENT_REGISTRY.items():
            cname = typemap.get(ctype)
            cls = getattr(__import__('rp_runtime.gui', fromlist=['']),
                          cname, None) if cname else None
            if cls is None:
                continue
            if not issubclass(cls, PForm) or cname in ('PForm', 'PFormMDI',
                                                       'PDesignSurface'):
                inst = cls()
            else:
                inst = cls(parent=f)
            for member in data['props'] | data['methods'] | data['events']:
                self.assertTrue(hasattr(inst, member),
                                f"{ctype}: missing member '{member}'")
        f.close()


class TestGUI(unittest.TestCase):
    def test_pform(self):
        f = PForm()
        f.caption = "Test Form"
        f.width = 400
        f.height = 300

        self.assertEqual(f.widget.GetTitle(), "Test Form")
        self.assertEqual(f.width, 400)
        self.assertEqual(f.height, 300)

        f.close()

    def test_pbutton(self):
        f = PForm()
        b = PButton(f)
        b.caption = "Click Me"

        self.assertEqual(b.widget.GetLabel(), "Click Me")

        clicked = False

        def my_click():
            nonlocal clicked
            clicked = True

        b.onclick = my_click
        wx.click(b.widget)
        self.assertTrue(clicked)
        f.close()

    def test_pedit(self):
        f = PForm()
        e = PEdit(f)
        e.text = "Hello wxPython"
        self.assertEqual(e.text, "Hello wxPython")
        f.close()

    def test_plabel(self):
        f = PForm()
        l = PLabel(f)
        l.caption = "Label &Text"
        self.assertEqual(l.caption, "Label Text")
        self.assertEqual(l.widget.GetLabel(), "Label Text")
        f.close()

    def test_geometry(self):
        f = PForm()
        b = PButton(f)
        b.left = 10
        b.top = 20
        b.width = 120
        b.height = 40
        self.assertEqual(b.left, 10)
        self.assertEqual(b.top, 20)
        self.assertEqual(b.width, 120)
        self.assertEqual(b.height, 40)
        f.close()

    def test_visible_and_enabled(self):
        f = PForm()
        b = PButton(f)
        b.visible = 0
        self.assertEqual(b.visible, 0)
        b.visible = 1
        self.assertEqual(b.visible, 1)
        b.enabled = 0
        self.assertEqual(b.enabled, 0)
        b.enabled = 1
        self.assertEqual(b.enabled, 1)
        f.close()

    def test_checkbox_checked(self):
        f = PForm()
        c = PCheckBox(f)
        c.caption = "Enable"
        c.checked = True
        self.assertEqual(c.checked, 1)
        c.checked = False
        self.assertEqual(c.checked, 0)
        f.close()

    def test_radiobutton_checked(self):
        f = PForm()
        r = PRadioButton(f)
        r.checked = True
        self.assertEqual(r.checked, 1)
        f.close()

    def test_combobox(self):
        f = PForm()
        cb = PComboBox(f)
        cb.additems("One", "Two", "Three")
        self.assertEqual(cb.itemcount, 3)
        cb.text = "One"
        self.assertEqual(cb.text, "One")
        f.close()

    def test_listbox(self):
        f = PForm()
        lb = PListBox(f)
        lb.additems("A", "B", "C")
        self.assertEqual(lb.itemcount, 3)
        lb.itemindex = 1
        self.assertEqual(lb.itemindex, 1)
        self.assertEqual(lb.item(1), "B")
        lb.clear()
        self.assertEqual(lb.itemcount, 0)
        f.close()

    def test_edit_onchange_event(self):
        f = PForm()
        e = PEdit(f)
        changes = []

        def on_change():
            changes.append(e.text)

        e.onchange = on_change
        e.text = "changed"
        self.assertEqual(changes, ["changed"])
        f.close()

    def test_mouse_events(self):
        f = PForm()
        c = PPanel(f)
        events = []

        c.onmousedown = lambda btn, x, y, shift: events.append(('down', btn, x, y, shift))
        c.onmousemove = lambda x, y, shift: events.append(('move', x, y, shift))
        c.onmouseup = lambda btn, x, y, shift: events.append(('up', btn, x, y, shift))

        wx.click(c.widget, 5, 6)
        c.widget._dispatch(wx.EVT_MOTION,
                           wx.MouseEvent(wx.EVT_MOTION, c.widget, 7, 8))
        c.widget._dispatch(wx.EVT_LEFT_UP,
                           wx.MouseEvent(wx.EVT_LEFT_UP, c.widget, 7, 8))

        self.assertIn(('down', 1, 5, 6, 0), events)
        self.assertIn(('move', 7, 8, 0), events)
        self.assertIn(('up', 1, 7, 8, 0), events)
        f.close()

    def test_color_property(self):
        f = PForm()
        p = PPanel(f)
        p.color = 0xFF0000  # RapidP BGR layout: 0xFF0000 = blue
        self.assertEqual(p.color, 0xFF0000)
        self.assertEqual(p.widget.GetBackgroundColour(), wx.Colour(0, 0, 255))
        f.close()

    def test_font_properties(self):
        f = PForm()
        l = PLabel(f)
        l.font.name = "Arial"
        l.font.size = 12
        l.font.bold = 1
        self.assertEqual(l.fontname, "Arial")
        self.assertEqual(l.fontsize, 12)
        self.assertEqual(l.font.bold, 1)
        f.close()

    def test_pfont_object(self):
        font = PFont()
        font.name = "Courier New"
        font.size = 10
        self.assertEqual(font.name, "Courier New")
        self.assertEqual(font.size, 10)
        wx_font = font._wx_font()
        self.assertEqual(wx_font.GetFaceName(), "Courier New")
        self.assertEqual(wx_font.GetPointSize(), 10)

    def test_reparent(self):
        f = PForm()
        p1 = PPanel(f)
        p2 = PPanel(f)
        b = PButton(p1)
        self.assertIs(b.parent, p1)
        b.parent = p2
        self.assertIs(b.parent, p2)
        self.assertIs(b.widget.GetParent(), p2.widget)
        f.close()

    def test_timer(self):
        ticks = []
        t = PTimer()
        t.interval = 100
        t.ontimer = lambda: ticks.append(1)
        self.assertEqual(t.interval, 100)
        t.enabled = False
        self.assertEqual(t.enabled, 0)

    def test_progressbar(self):
        f = PForm()
        pb = PProgressBar(f)
        pb.max = 200
        pb.position = 100
        self.assertEqual(pb.max, 200)
        self.assertEqual(pb.position, 100)
        pb.stepit()
        self.assertEqual(pb.position, 101)
        f.close()

    def test_canvas_primitives(self):
        f = PForm()
        c = PCanvas(f)
        c.pset(5, 5, 0xFF)
        c.line(0, 0, 10, 10, 0xFF00)
        c.fillrect(0, 0, 5, 5, 0xFF0000)
        c.rectangle(1, 1, 9, 9)
        c.circle(10, 10, 5)
        c.drawtext(2, 2, "Hi", 0, 9)
        self.assertEqual(len(c._prims), 6)
        c.cls()
        self.assertEqual(len(c._prims), 0)
        f.close()

    def test_events_registry(self):
        f = PForm()
        calls = []
        f.onclick = lambda: calls.append('click')
        f.bind_event('onshow', lambda: calls.append('show'))
        f.trigger_event('onclick')
        f.trigger_event('onshow')
        self.assertEqual(calls, ['click', 'show'])
        f.close()

    def test_parent_property(self):
        f = PForm()
        self.assertIsNone(f.parent)
        f.close()


if __name__ == '__main__':
    unittest.main()
