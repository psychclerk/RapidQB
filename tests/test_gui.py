"""GUI unit tests for the wxPython-based rp_runtime.gui.

Runs against real wxPython when available; in headless environments the
in-memory wx emulation (tests/wx_stubs.py, installed by conftest.py) is
used so the runtime's component logic and API surface are still verified.
"""

import unittest

import wx

from rp_runtime.gui import (
    PForm, PButton, PLabel, PEdit, PCheckBox, PRadioButton, PComboBox,
    PListBox, PPanel, PCanvas, PTimer, PProgressBar, PStringList, PIni,
    PMemoryStream, PFileStream, PFont,
)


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
