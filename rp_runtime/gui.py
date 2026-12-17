"""RapidP GUI runtime — DPI-aware wxPython backend.

Replaces the original Tkinter backend. wxWidgets is natively DPI-aware:
the application opts into the platform's DPI awareness before any window
is created, and every geometry value coming from RapidP code (which is
authored in 96-DPI design units) is converted through wx.FromDIP, so
forms keep their designed proportions on scaled displays (HiDPI/4K,
Windows display scaling, Linux fractional scaling).

The public API (class names, properties, events, methods) is unchanged
from the Tkinter backend, so transpiled code and the self-hosted IDE
keep working without modification.
"""

import os
import sys
import glob
import fnmatch
import weakref


def _set_process_dpi_aware():
    """Opt the OS process into per-monitor DPI awareness.

    This must happen before any window is created and before wx initializes
    its DPI handling: without it, Windows bitmap-scales the whole UI
    (blurry widgets, wrong mouse coordinates) at >100% display scaling,
    and wxEVT_DPI_CHANGED never fires. Tried newest-API-first:

    1. SetProcessDpiAwarenessContext(PER_MONITOR_AWARE_V2)  Win10 1703+
    2. shcore.SetProcessDpiAwareness(PER_MONITOR_DPI_AWARE)  Win 8.1+
    3. SetProcessDPIAware()                                  Vista+

    No-op on non-Windows platforms (GTK/macOS are resolution-independent).
    """
    if sys.platform != 'win32':
        return
    try:
        import ctypes
        user32 = ctypes.windll.user32
        shcore = ctypes.windll.shcore
    except Exception:
        return
    try:
        if user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            return
    except Exception:
        pass
    try:
        if shcore.SetProcessDpiAwareness(2) == 0:  # S_OK
            return
    except Exception:
        pass
    try:
        user32.SetProcessDPIAware()
    except Exception:
        pass


_set_process_dpi_aware()

import wx

try:
    import wx.html as _wx_html
except ImportError:
    _wx_html = None

try:
    import wx.grid as _wx_grid
except ImportError:
    _wx_grid = None

try:
    import wx.stc as _wx_stc
except ImportError:
    _wx_stc = None

try:
    from PIL import Image as _PILImage
    from PIL import ImageDraw as _PILDraw
except ImportError:
    _PILImage = None
    _PILDraw = None


def _get_pygame():
    """Import pygame lazily — only when MIDI/audio features are used."""
    try:
        import pygame
        return pygame
    except ImportError:
        return None


# ── DPI scaling helpers ─────────────────────────────────────────────────
# RapidP programs specify geometry in classic 96-DPI design pixels.
# wx.FromDIP converts them to the display's actual pixel density (it is
# an identity transform on backends that already work in logical units,
# such as GTK3 and macOS).

def _dip(value):
    """Scale a design-unit length/point/size to display pixels."""
    try:
        if isinstance(value, (tuple, list)):
            return wx.FromDIP(wx.Size(int(value[0]), int(value[1])))
        return int(wx.FromDIP(int(value)))
    except Exception:
        try:
            return int(value)
        except Exception:
            return value


def _undip(value):
    """Convert display pixels back to design units (for event coords)."""
    try:
        if isinstance(value, (tuple, list)):
            return wx.ToDIP(wx.Size(int(value[0]), int(value[1])))
        return int(wx.ToDIP(int(value)))
    except Exception:
        try:
            return int(value)
        except Exception:
            return value


def _sx(v):
    return int(_dip(v))


# ── Application singleton ───────────────────────────────────────────────
_app = None
_root_window = None
_main_form = None


class _PApp(wx.App):
    mainloop_running = False

    def OnInit(self):
        return True

    def MainLoop(self):
        self.mainloop_running = True
        try:
            return super().MainLoop()
        finally:
            self.mainloop_running = False


def _init_dpi():
    """Configure wx DPI handling. Must run before the wx.App exists:
    `msw.per-monitor-dpi` is only honored when set before app
    initialization on wxWidgets 3.3+ builds."""
    try:
        wx.SystemOptions.SetOption('msw.per-monitor-dpi', 1)
    except Exception:
        pass
    try:
        wx.SystemOptions.SetOption('msw.font.quality', 'cleartype')
    except Exception:
        pass


def get_dpi_scale(window=None):
    """Return the current display scale factor (1.0 = 96 DPI)."""
    try:
        return float(wx.GetDPIScaleFactor())
    except Exception:
        try:
            return float(window.GetDPIScaleFactor())
        except Exception:
            return 1.0


def _event_pos_design(widget, event):
    """Event position converted to design units, using the window's own
    scale factor (per-monitor correct, with a global fallback)."""
    pos = event.GetPosition()
    try:
        p = widget.ToDIP(pos)
        return int(p.x), int(p.y)
    except Exception:
        return _undip(pos.x), _undip(pos.y)


def get_app():
    """Return the single wx.App instance, creating it on first use."""
    global _app
    if _app is None:
        _init_dpi()
        _app = _PApp(False)
    return _app


def get_root():
    """Hidden owner window for widgets created without a parent.

    Mirrors the old hidden Tk root: it is never shown, it only exists so
    that orphan widgets (created before/without a form) have a parent.
    """
    global _root_window
    if _root_window is None:
        app = get_app()
        _root_window = wx.Frame(None, size=wx.Size(0, 0))
        _root_window.Hide()
    return _root_window


def doevents():
    """Process pending GUI events (RapidP DOEVENTS)."""
    try:
        app = wx.GetApp()
        if app is not None:
            app.ProcessPendingEvents()
            app.Yield(True)
    except Exception:
        pass


def _bgr_to_hex(value):
    """Convert RapidP BGR integer color to '#rrggbb'."""
    if isinstance(value, int):
        r = value & 0xFF
        g = (value >> 8) & 0xFF
        b = (value >> 16) & 0xFF
        return f'#{r:02x}{g:02x}{b:02x}'
    return None


def _to_wx_colour(value, default=None):
    """Convert a RapidP color (BGR int or '#rrggbb' string) to wx.Colour."""
    if value is None:
        return default
    if isinstance(value, int):
        r = value & 0xFF
        g = (value >> 8) & 0xFF
        b = (value >> 16) & 0xFF
        return wx.Colour(r, g, b)
    if isinstance(value, str) and value:
        try:
            return wx.Colour(value)
        except Exception:
            return default
    return default


def _vk_from_wx(key_code):
    """Map a wx keycode to the Windows virtual-key code RapidQ/RapidP expect."""
    if sys.platform == 'win32':
        return key_code
    # Most control keys already share their VK values in wx.
    if 0x08 <= key_code <= 0x5A:
        return key_code
    if 97 <= key_code <= 122:       # 'a'..'z' -> VK_A..VK_Z
        return key_code - 32
    if key_code == 314: return 37   # WXK_LEFT
    if key_code == 315: return 38   # WXK_UP
    if key_code == 316: return 39   # WXK_RIGHT
    if key_code == 317: return 40   # WXK_DOWN
    if 340 <= key_code <= 351:      # WXK_F1..F12 -> VK_F1..F12
        return key_code - 340 + 112
    return key_code


# ── live widget registry (used to re-layout on DPI changes) ────────────
_pwidgets = weakref.WeakSet()


def _relayout_toplevel(frame):
    """Re-apply the design-unit geometry of every live PWidget whose
    top-level window is *frame* (called after a DPI change)."""
    for pw in list(_pwidgets):
        w = getattr(pw, 'widget', None)
        if w is None:
            continue
        try:
            if w.GetTopLevelParent() is frame:
                pw._place_widget()
        except Exception:
            pass


class PObject:
    """Base class for all (non-visual included) RapidP objects."""

    def __init__(self):
        self._events = {}
        self._tag = 0

    def bind_event(self, event_name, callback):
        self._events[event_name.lower()] = callback

    def trigger_event(self, event_name, *args):
        cb = self._events.get(event_name.lower())
        if cb:
            try:
                return cb(*args)
            except Exception:
                import traceback
                traceback.print_exc()
        return None

    # ── tag (available on every component, visual or not) ─────────────
    @property
    def tag(self):
        return self._tag
    @tag.setter
    def tag(self, value):
        self._tag = value


_DEFAULT_FONT_FAMILY = "Segoe UI" if sys.platform == "win32" else "Helvetica"
_DEFAULT_FONT_SIZE = 9


class PFont(PObject):
    """RapidP PFont object — holds font attributes and applies them to a widget."""

    def __init__(self, owner=None):
        super().__init__()
        self._owner = owner
        self._name = _DEFAULT_FONT_FAMILY
        self._size = _DEFAULT_FONT_SIZE
        self._color = 0
        self._bold = 0
        self._italic = 0
        self._underline = 0
        self._strikeout = 0

    def _apply(self):
        if self._owner is not None:
            self._owner._apply_font()

    @property
    def name(self): return self._name
    @name.setter
    def name(self, value):
        self._name = str(value)
        self._apply()

    @property
    def size(self): return self._size
    @size.setter
    def size(self, value):
        self._size = int(value)
        self._apply()

    @property
    def color(self): return self._color
    @color.setter
    def color(self, value):
        self._color = int(value) if value else 0
        self._apply()

    @property
    def bold(self): return self._bold
    @bold.setter
    def bold(self, value):
        self._bold = int(value)
        self._apply()

    @property
    def italic(self): return self._italic
    @italic.setter
    def italic(self, value):
        self._italic = int(value)
        self._apply()

    @property
    def underline(self): return self._underline
    @underline.setter
    def underline(self, value):
        self._underline = int(value)
        self._apply()

    @property
    def strikeout(self): return self._strikeout
    @strikeout.setter
    def strikeout(self, value):
        self._strikeout = int(value)
        self._apply()

    def _wx_font(self):
        """Build a wx.Font from the current attributes (point size is
        resolution-independent, so no DPI conversion is needed here)."""
        style = wx.FONTSTYLE_NORMAL
        if self._italic:
            style = wx.FONTSTYLE_ITALIC
        weight = wx.FONTWEIGHT_BOLD if self._bold else wx.FONTWEIGHT_NORMAL
        try:
            font = wx.Font(int(self._size), wx.FONTFAMILY_DEFAULT, style,
                           weight, bool(self._underline), self._name)
        except Exception:
            font = wx.Font(int(self._size), wx.FONTFAMILY_DEFAULT, style, weight)
        return font


class PWidget(PObject):
    """Base class for all visual components (absolute positioning)."""

    _uses_command_click = False

    def __init__(self, parent=None):
        super().__init__()
        self._parent = parent
        self.widget = None

        self._left = 0
        self._top = 0
        self._width = 100
        self._height = 30
        self._caption = ""
        self._visible = True
        self._enabled = True
        self._color = None
        self._tag = 0
        self._font = PFont(owner=self)
        self._fontcolor = 0
        self._alignment = 0
        self._standard_events_bound = False

    # ── parent helpers ────────────────────────────────────────────────
    @staticmethod
    def _resolve_parent(parent):
        """Return the wx parent window for *parent* (a PWidget, a raw
        wx.Window such as a notebook page, or None)."""
        if parent is None:
            return None
        w = getattr(parent, 'widget', None)
        if w is not None:
            return w
        return parent

    def _parent_window(self):
        return self._resolve_parent(self._parent) or get_root()

    # ── standard event bindings ───────────────────────────────────────
    def _bind_standard_events(self):
        """Bind the common mouse/keyboard events to self.widget once."""
        if self._standard_events_bound or self.widget is None:
            return
        self._standard_events_bound = True
        w = self.widget
        if not isinstance(w, wx.EvtHandler):
            return
        w.Bind(wx.EVT_LEFT_DOWN, self._on_left_down)
        w.Bind(wx.EVT_MIDDLE_DOWN, lambda e: self._fire_mouse('onmousedown', 2, e))
        w.Bind(wx.EVT_RIGHT_DOWN, lambda e: self._fire_mouse('onmousedown', 3, e))
        w.Bind(wx.EVT_LEFT_UP, lambda e: self._fire_mouse('onmouseup', 1, e))
        w.Bind(wx.EVT_MIDDLE_UP, lambda e: self._fire_mouse('onmouseup', 2, e))
        w.Bind(wx.EVT_RIGHT_UP, lambda e: self._fire_mouse('onmouseup', 3, e))
        w.Bind(wx.EVT_MOTION, self._on_motion)
        w.Bind(wx.EVT_LEFT_DCLICK, lambda e: self.trigger_event('ondblclick'))
        w.Bind(wx.EVT_KEY_DOWN, self._on_key_down)
        w.Bind(wx.EVT_KEY_UP, self._on_key_up)
        w.Bind(wx.EVT_CHAR, self._on_char)

    def _bind_widget_events(self, target):
        """Bind the standard events to an inner widget (composite widgets)."""
        if isinstance(target, wx.EvtHandler):
            target.Bind(wx.EVT_LEFT_DOWN, self._on_left_down)
            target.Bind(wx.EVT_MIDDLE_DOWN, lambda e: self._fire_mouse('onmousedown', 2, e))
            target.Bind(wx.EVT_RIGHT_DOWN, lambda e: self._fire_mouse('onmousedown', 3, e))
            target.Bind(wx.EVT_LEFT_UP, lambda e: self._fire_mouse('onmouseup', 1, e))
            target.Bind(wx.EVT_MOTION, self._on_motion)
            target.Bind(wx.EVT_LEFT_DCLICK, lambda e: self.trigger_event('ondblclick'))
            target.Bind(wx.EVT_KEY_DOWN, self._on_key_down)
            target.Bind(wx.EVT_KEY_UP, self._on_key_up)
            target.Bind(wx.EVT_CHAR, self._on_char)

    def _on_left_down(self, event):
        if not self._uses_command_click:
            self.trigger_event('onclick')
        self._fire_mouse('onmousedown', 1, event)

    def _on_motion(self, event):
        shift = 0
        if getattr(event, 'ShiftDown', lambda: False)():
            shift |= 1
        if getattr(event, 'ControlDown', lambda: False)():
            shift |= 2
        x, y = _event_pos_design(self.widget, event)
        self.trigger_event('onmousemove', x, y, shift)

    def _fire_mouse(self, name, button, event):
        shift = 0
        if getattr(event, 'ShiftDown', lambda: False)():
            shift |= 1
        if getattr(event, 'ControlDown', lambda: False)():
            shift |= 2
        x, y = _event_pos_design(self.widget, event)
        self.trigger_event(name, button, x, y, shift)

    def _on_key_down(self, event):
        self.trigger_event('onkeydown', _vk_from_wx(event.GetKeyCode()),
                           1 if event.ShiftDown() else (2 if event.ControlDown() else 0))
        event.Skip()

    def _on_key_up(self, event):
        self.trigger_event('onkeyup', _vk_from_wx(event.GetKeyCode()),
                           1 if event.ShiftDown() else (2 if event.ControlDown() else 0))
        event.Skip()

    def _on_char(self, event):
        code = event.GetUnicodeKey()
        if code > 0:
            self.trigger_event('onkeypress', code)
        event.Skip()

    # ── placement / visibility ────────────────────────────────────────
    def _place_widget(self):
        if self.widget is None:
            return
        if self._visible:
            self.widget.SetPosition(wx.Point(_sx(self._left), _sx(self._top)))
            self.widget.SetSize(wx.Size(_sx(self._width), _sx(self._height)))
            if not self.widget.IsShown():
                self.widget.Show()
        else:
            self.widget.Hide()
        _pwidgets.add(self)

    def _bind_dpi_changed(self, frame):
        """Re-layout this frame's widgets when its display scale changes."""
        if frame is None or not hasattr(wx, 'EVT_DPI_CHANGED'):
            return

        def _dpi_changed(event):
            try:
                _relayout_toplevel(frame)
            finally:
                event.Skip()
        frame.Bind(wx.EVT_DPI_CHANGED, _dpi_changed)

    @property
    def visible(self):
        return 1 if self._visible else 0
    @visible.setter
    def visible(self, value):
        self._visible = bool(int(value))
        self._place_widget()

    # ── parent property ───────────────────────────────────────────────
    @property
    def parent(self): return self._parent
    @parent.setter
    def parent(self, new_parent):
        if new_parent is self._parent:
            return
        self._parent = new_parent
        if self.widget is not None:
            p = self._resolve_parent(new_parent) or get_root()
            try:
                self.widget.Reparent(p)
            except Exception:
                pass
            self._place_widget()

    # ── enabled ───────────────────────────────────────────────────────
    @property
    def enabled(self):
        return 1 if self._enabled else 0
    @enabled.setter
    def enabled(self, value):
        if isinstance(value, (int, float, bool)):
            self._enabled = bool(value)
        else:
            self._enabled = str(value).lower() not in ('0', 'false', '')
        if self.widget is not None:
            try:
                self.widget.Enable(self._enabled)
            except Exception:
                pass

    # ── colors ────────────────────────────────────────────────────────
    @property
    def color(self):
        return self._color if self._color else 0
    @color.setter
    def color(self, value):
        self._color = value
        if self.widget is not None:
            c = _to_wx_colour(value)
            if c is not None:
                try:
                    self.widget.SetBackgroundColour(c)
                    self.widget.Refresh()
                except Exception:
                    pass

    @property
    def fontcolor(self): return self._fontcolor
    @fontcolor.setter
    def fontcolor(self, value):
        self._fontcolor = int(value) if isinstance(value, (int, float)) else value
        if self.widget is not None:
            c = _to_wx_colour(self._fontcolor)
            if c is not None:
                try:
                    self.widget.SetForegroundColour(c)
                    self.widget.Refresh()
                except Exception:
                    pass

    # ── tag ───────────────────────────────────────────────────────────
    @property
    def tag(self):
        return self._tag
    @tag.setter
    def tag(self, value):
        self._tag = int(value) if value else 0

    # ── cursor (RapidQ cr* constants / wx.CURSOR_*) ───────────────────
    _CURSOR_MAP = {
        0: wx.CURSOR_ARROW, 'crdefault': wx.CURSOR_ARROW,
        1: wx.CURSOR_ARROW, 'crarrow': wx.CURSOR_ARROW,
        2: wx.CURSOR_CROSS, 'crcross': wx.CURSOR_CROSS,
        3: wx.CURSOR_IBEAM, 'cribeam': wx.CURSOR_IBEAM,
        4: wx.CURSOR_WAIT, 'crhourglass': wx.CURSOR_WAIT,
        5: wx.CURSOR_HAND, 'crhandpoint': wx.CURSOR_HAND,
    }

    @property
    def cursor(self):
        return getattr(self, '_cursor', 0)
    @cursor.setter
    def cursor(self, value):
        self._cursor = value
        if self.widget is not None:
            key = value
            if isinstance(value, str):
                key = value.lower()
            cursor_id = self._CURSOR_MAP.get(key, wx.CURSOR_ARROW)
            try:
                self.widget.SetCursor(wx.Cursor(cursor_id))
            except Exception:
                pass

    # ── hint / showhint ───────────────────────────────────────────────
    @property
    def hint(self):
        return getattr(self, '_hint', '')
    @hint.setter
    def hint(self, value):
        self._hint = str(value) if value else ''
        self._apply_hint()

    @property
    def showhint(self):
        return 1 if getattr(self, '_showhint', False) else 0
    @showhint.setter
    def showhint(self, value):
        self._showhint = bool(int(value))
        self._apply_hint()

    def _apply_hint(self):
        if self.widget is not None:
            try:
                if getattr(self, '_showhint', False) and self._hint:
                    self.widget.SetToolTip(self._hint)
                else:
                    self.widget.UnsetToolTip()
            except Exception:
                pass

    # ── popup menu (right-click context menu) ─────────────────────────
    @property
    def popupmenu(self):
        return getattr(self, '_popupmenu', None)
    @popupmenu.setter
    def popupmenu(self, menu):
        self._popupmenu = menu
        if self.widget is not None and isinstance(self.widget, wx.EvtHandler):
            self.widget.Bind(wx.EVT_CONTEXT_MENU, self._on_context_menu)

    def _on_context_menu(self, event):
        menu = getattr(self, '_popupmenu', None)
        if menu is not None and hasattr(menu, 'popup'):
            pos = wx.GetMousePosition()
            menu.popup(pos.x, pos.y)
        else:
            event.Skip()

    # ── tab order ─────────────────────────────────────────────────────
    @property
    def taborder(self):
        return getattr(self, '_taborder', 0)
    @taborder.setter
    def taborder(self, value):
        self._taborder = int(value) if value else 0

    # ── font ──────────────────────────────────────────────────────────
    @property
    def font(self):
        return self._font
    @font.setter
    def font(self, value):
        if isinstance(value, PFont):
            self._font = value
            self._font._owner = self
            self._apply_font()

    @property
    def fontname(self): return self._font.name
    @fontname.setter
    def fontname(self, value):
        self._font._name = str(value)
        self._apply_font()

    @property
    def fontsize(self): return self._font.size
    @fontsize.setter
    def fontsize(self, value):
        self._font._size = int(value)
        self._apply_font()

    def _apply_font(self):
        if self.widget is not None:
            try:
                self.widget.SetFont(self._font._wx_font())
                self.widget.Refresh()
            except Exception:
                pass
            if self._font._color:
                c = _to_wx_colour(self._font._color)
                if c is not None:
                    try:
                        self.widget.SetForegroundColour(c)
                    except Exception:
                        pass

    # ── geometry ──────────────────────────────────────────────────────
    @property
    def left(self): return self._left
    @left.setter
    def left(self, value):
        self._left = int(value)
        self._place_widget()

    @property
    def top(self): return self._top
    @top.setter
    def top(self, value):
        self._top = int(value)
        self._place_widget()

    @property
    def width(self): return self._width
    @width.setter
    def width(self, value):
        self._width = int(value)
        self._place_widget()

    @property
    def height(self): return self._height
    @height.setter
    def height(self, value):
        self._height = int(value)
        self._place_widget()

    # ── caption ───────────────────────────────────────────────────────
    @property
    def caption(self): return self._caption
    @caption.setter
    def caption(self, value):
        self._caption = str(value)
        if self.widget is not None:
            try:
                self.widget.SetLabel(self._caption)
            except Exception:
                pass

    # ── alignment (0=left, 1=right, 2=center) ─────────────────────────
    @property
    def alignment(self): return self._alignment
    @alignment.setter
    def alignment(self, value):
        self._alignment = int(value)
        self._apply_alignment()

    def _apply_alignment(self):
        pass  # overridden by text-bearing components

    # ── common event properties ───────────────────────────────────────
    @property
    def onclick(self): return self._events.get('onclick')
    @onclick.setter
    def onclick(self, value):
        self.bind_event('onclick', value)
        self._bind_standard_events()

    @property
    def ondblclick(self): return self._events.get('ondblclick')
    @ondblclick.setter
    def ondblclick(self, value):
        self.bind_event('ondblclick', value)
        self._bind_standard_events()

    @property
    def onmousedown(self): return self._events.get('onmousedown')
    @onmousedown.setter
    def onmousedown(self, value):
        self.bind_event('onmousedown', value)
        self._bind_standard_events()

    @property
    def onmouseup(self): return self._events.get('onmouseup')
    @onmouseup.setter
    def onmouseup(self, value):
        self.bind_event('onmouseup', value)
        self._bind_standard_events()

    @property
    def onmousemove(self): return self._events.get('onmousemove')
    @onmousemove.setter
    def onmousemove(self, value):
        self.bind_event('onmousemove', value)
        self._bind_standard_events()

    @property
    def onkeydown(self): return self._events.get('onkeydown')
    @onkeydown.setter
    def onkeydown(self, value):
        self.bind_event('onkeydown', value)
        self._bind_standard_events()

    @property
    def onkeypress(self): return self._events.get('onkeypress')
    @onkeypress.setter
    def onkeypress(self, value):
        self.bind_event('onkeypress', value)
        self._bind_standard_events()

    @property
    def onkeyup(self): return self._events.get('onkeyup')
    @onkeyup.setter
    def onkeyup(self, value):
        self.bind_event('onkeyup', value)
        self._bind_standard_events()

    # ── generic methods shared by most widgets ────────────────────────
    def setfocus(self):
        if self.widget is not None:
            self.widget.SetFocus()

    def repaint(self):
        if self.widget is not None:
            self.widget.Refresh()

    def refresh(self):
        if self.widget is not None:
            self.widget.Refresh()
            self.widget.Update()

    def bringtofront(self):
        if self.widget is not None:
            self.widget.Raise()

    def sendtoback(self):
        if self.widget is not None:
            self.widget.Lower()

    def update(self):
        if self.widget is not None:
            self.widget.Update()


class PForm(PWidget):
    def __init__(self):
        super().__init__()
        app = get_app()
        self.widget = wx.Frame(None, title=self._caption,
                               size=_dip((self._width, self._height)))
        self.widget.Hide()  # Hidden until .Show() or .ShowModal()
        self.widget.Bind(wx.EVT_CLOSE, lambda e: self._on_close())

        self._width = 320
        self._height = 240
        self._caption = "Form1"
        self.widget.SetTitle(self._caption)
        self.widget.SetClientSize(_dip((self._width, self._height)))
        self._bind_dpi_changed(self.widget)

        global _main_form
        if _main_form is None:
            _main_form = self

    @property
    def caption(self): return self._caption
    @caption.setter
    def caption(self, value):
        self._caption = str(value)
        self.widget.SetTitle(self._caption)

    @property
    def width(self): return self._width
    @width.setter
    def width(self, value):
        self._width = int(value)
        self.widget.SetClientSize(_dip((self._width, self._height)))

    @property
    def height(self): return self._height
    @height.setter
    def height(self, value):
        self._height = int(value)
        self.widget.SetClientSize(_dip((self._width, self._height)))

    @property
    def left(self): return self._left
    @left.setter
    def left(self, value):
        self._left = int(value)
        self.widget.SetPosition(wx.Point(_sx(self._left), _sx(self._top)))

    @property
    def top(self): return self._top
    @top.setter
    def top(self, value):
        self._top = int(value)
        self.widget.SetPosition(wx.Point(_sx(self._left), _sx(self._top)))

    @property
    def alwaysontop(self):
        try:
            return 1 if (self.widget.GetWindowStyle() & wx.STAY_ON_TOP) else 0
        except Exception:
            return 0
    @alwaysontop.setter
    def alwaysontop(self, value):
        try:
            self.widget.ToggleWindowStyle(wx.STAY_ON_TOP)
        except Exception:
            pass

    # ── Grid support for design surface ───────────────────────────────
    @property
    def gridvisible(self): return getattr(self, '_gridvisible', 0)
    @gridvisible.setter
    def gridvisible(self, value):
        self._gridvisible = int(value)
        self._draw_grid()

    def _draw_grid(self):
        """Draw a dotted grid on the form background (like VB6 design surface)."""
        if not getattr(self, '_gridvisible', 0):
            if hasattr(self, '_grid_panel'):
                self._grid_panel.Hide()
            return
        if not hasattr(self, '_grid_panel'):
            self._grid_panel = wx.Panel(self.widget)
            try:
                self._grid_panel.SetBackgroundStyle(wx.BG_STYLE_PAINT)
            except Exception:
                pass
            self._grid_panel.Bind(wx.EVT_PAINT, self._paint_grid)
            if self._events.get('onmousedown'):
                self._grid_panel.Bind(wx.EVT_LEFT_DOWN,
                                      lambda e: self.trigger_event('onmousedown', 1,
                                                                   _undip(e.GetPosition().x),
                                                                   _undip(e.GetPosition().y), 1))
            self.widget.Bind(wx.EVT_SIZE, lambda e: self._grid_panel.SetSize(self.widget.GetClientSize()))
        self._grid_panel.SetSize(self.widget.GetClientSize())
        self._grid_panel.Show()
        self._grid_panel.Lower()
        self._grid_panel.Refresh()

    def _paint_grid(self, event):
        dc = wx.AutoBufferedPaintDC(self._grid_panel)
        dc.SetBackground(wx.Brush(wx.Colour(0xD4, 0xD0, 0xC8)))
        dc.Clear()
        dc.SetPen(wx.Pen(wx.Colour(0x88, 0x88, 0x88)))
        dc.SetBrush(wx.Brush(wx.Colour(0x88, 0x88, 0x88)))
        w, h = self._grid_panel.GetClientSize()
        for x in range(0, w, 8):
            for y in range(0, h, 8):
                dc.DrawCircle(x, y, 1)

    # PForm visible overrides PWidget (frames show/hide, they are not placed)
    @property
    def visible(self):
        return 1 if self._visible else 0
    @visible.setter
    def visible(self, value):
        self._visible = bool(int(value))
        if self._visible:
            self.widget.Show()
        else:
            self.widget.Hide()

    def show(self):
        self._visible = True
        self._show_event_fired = False
        self.widget.Show()
        self.widget.Raise()
        if not self._show_event_fired:
            self.trigger_event('onshow')

    def _set_modal(self, modal):
        """Make this form modal, blocking input to other top-level windows.

        wx MakeModal was removed in wxWidgets 3.3; fall back to disabling
        every other enabled top-level window for the modal's lifetime.
        """
        widget = getattr(self, 'widget', None)
        if widget is None:
            return
        if hasattr(widget, 'MakeModal'):
            try:
                widget.MakeModal(modal)
                return
            except Exception:
                pass
        try:
            others = [w for w in wx.GetTopLevelWindows() if w is not widget]
        except Exception:
            others = []
        if modal:
            self._modal_disabled = [w for w in others
                                    if getattr(w, 'IsEnabled', lambda: False)()]
            for w in self._modal_disabled:
                try:
                    w.Disable()
                except Exception:
                    pass
        else:
            for w in getattr(self, '_modal_disabled', []):
                try:
                    w.Enable()
                except Exception:
                    pass
            self._modal_disabled = []

    def showmodal(self):
        self.show()
        app = get_app()
        self._set_modal(True)
        try:
            if not app.mainloop_running:
                app.MainLoop()
            else:
                # Nested modal: pump events until this form is closed.
                while self._visible and self.widget:
                    try:
                        app.Yield(True)
                    except Exception:
                        break
                    wx.MilliSleep(10)
        finally:
            self._set_modal(False)

    def center(self):
        self.widget.Centre()

    def hide(self):
        self._visible = False
        self.widget.Hide()

    def close(self):
        global _main_form
        self._visible = False
        try:
            self.widget.Destroy()
        except Exception:
            pass
        if _main_form is self:
            app = wx.GetApp()
            if app is not None and app.mainloop_running:
                app.ExitMainLoop()

    def _on_close(self):
        """Window-close (X button): a user OnClose handler returning False
        vetoes the close."""
        handler = self._events.get('onclose')
        if handler is not None:
            try:
                if handler() is False:
                    return
            except Exception:
                import traceback
                traceback.print_exc()
        self.close()

    # ── OnResize event for PForm ──────────────────────────────────────
    @property
    def onresize(self): return self._events.get('onresize')
    @onresize.setter
    def onresize(self, value):
        self._events['onresize'] = value

        def _rs(event):
            size = event.GetSize()
            self._width = _undip(size.x)
            self._height = _undip(size.y)
            self.trigger_event('onresize')
            event.Skip()
        self.widget.Bind(wx.EVT_SIZE, _rs)

    # ── OnKeyDown / OnKeyPress for PForm ──────────────────────────────
    @property
    def onkeydown(self): return self._events.get('onkeydown')
    @onkeydown.setter
    def onkeydown(self, value):
        self.bind_event('onkeydown', value)
        self._bind_standard_events()

    @property
    def onkeypress(self): return self._events.get('onkeypress')
    @onkeypress.setter
    def onkeypress(self, value):
        self.bind_event('onkeypress', value)
        self._bind_standard_events()

    @property
    def onmousedown(self): return self._events.get('onmousedown')
    @onmousedown.setter
    def onmousedown(self, value):
        self.bind_event('onmousedown', value)
        self._bind_standard_events()

    @property
    def onmousemove(self): return self._events.get('onmousemove')
    @onmousemove.setter
    def onmousemove(self, value):
        self.bind_event('onmousemove', value)
        self._bind_standard_events()

    @property
    def onmouseup(self): return self._events.get('onmouseup')
    @onmouseup.setter
    def onmouseup(self, value):
        self.bind_event('onmouseup', value)
        self._bind_standard_events()

    # ── window state (0=normal, 1=minimized, 2=maximized) ─────────────
    @property
    def windowstate(self):
        if self.widget.IsIconized():
            return 1
        if self.widget.IsMaximized():
            return 2
        return 0
    @windowstate.setter
    def windowstate(self, value):
        state = int(value)
        if state == 1:
            self.widget.Iconize(True)
        elif state == 2:
            self.widget.Maximize(True)
        else:
            self.widget.Maximize(False)
            self.widget.Iconize(False)

    # ── border style (RapidQ bs* constants) ───────────────────────────
    _FORM_BORDER_MAP = {
        0: wx.BORDER_NONE, 'bsnone': wx.BORDER_NONE,
        1: wx.BORDER_SIMPLE, 'bssingle': wx.BORDER_SIMPLE,
        2: wx.BORDER_RAISED, 'bssizeable': wx.BORDER_RAISED,
        3: wx.BORDER_RAISED, 'bsdialog': wx.BORDER_RAISED,
        4: wx.BORDER_RAISED, 'bsmodal': wx.BORDER_RAISED,
    }

    @property
    def borderstyle(self):
        return getattr(self, '_borderstyle', 2)
    @borderstyle.setter
    def borderstyle(self, value):
        self._borderstyle = value
        key = value.lower() if isinstance(value, str) else value
        style_id = self._FORM_BORDER_MAP.get(key)
        if style_id is not None:
            try:
                style = self.widget.GetWindowStyleFlag()
                style = (style & ~wx.BORDER_MASK) | style_id
                self.widget.SetWindowStyleFlag(style)
            except Exception:
                pass

    # ── form style (RapidQ fs* constants; stored) ─────────────────────
    @property
    def formstyle(self):
        return getattr(self, '_formstyle', 'fsnormal')
    @formstyle.setter
    def formstyle(self, value):
        self._formstyle = str(value).lower()

    # ── alpha blending (window transparency) ──────────────────────────
    @property
    def alphablendvalue(self):
        return getattr(self, '_alphablendvalue', 255)
    @alphablendvalue.setter
    def alphablendvalue(self, value):
        self._alphablendvalue = max(0, min(255, int(value)))
        try:
            self.widget.SetTransparent(self._alphablendvalue)
        except Exception:
            pass

    @property
    def alphablend(self):
        return 1 if self.alphablendvalue < 255 else 0
    @alphablend.setter
    def alphablend(self, value):
        if not int(value):
            self.alphablendvalue = 255

    # RapidQ camelCase alias
    alphaBlend = alphablend

    # ── autosize ──────────────────────────────────────────────────────
    @property
    def autosize(self):
        return 1 if getattr(self, '_autosize', False) else 0
    @autosize.setter
    def autosize(self, value):
        self._autosize = bool(int(value))
        if self._autosize:
            try:
                self.widget.Fit()
                size = self.widget.GetClientSize()
                self._width = _undip(size.x)
                self._height = _undip(size.y)
            except Exception:
                pass

    # ── icon ──────────────────────────────────────────────────────────
    @property
    def icon(self):
        return getattr(self, '_icon', None)
    @icon.setter
    def icon(self, value):
        if isinstance(value, str) and value:
            try:
                icon = wx.Icon(value)
                if icon.IsOk():
                    self._icon = icon
                    self.widget.SetIcon(icon)
            except Exception:
                pass
        elif value is None:
            self._icon = None

    # ── help file/context (stored) ────────────────────────────────────
    @property
    def helpfile(self):
        return getattr(self, '_helpfile', '')
    @helpfile.setter
    def helpfile(self, value):
        self._helpfile = str(value) if value else ''

    @property
    def helpcontext(self):
        return getattr(self, '_helpcontext', 0)
    @helpcontext.setter
    def helpcontext(self, value):
        self._helpcontext = int(value) if value else 0

    # ── form lifecycle events ─────────────────────────────────────────
    @property
    def onclose(self): return self._events.get('onclose')
    @onclose.setter
    def onclose(self, value):
        self.bind_event('onclose', value)

    @property
    def onshow(self): return self._events.get('onshow')
    @onshow.setter
    def onshow(self, value):
        self.bind_event('onshow', value)
        self._bind_show_events()

    @property
    def onhide(self): return self._events.get('onhide')
    @onhide.setter
    def onhide(self, value):
        self.bind_event('onhide', value)
        self._bind_show_events()

    def _bind_show_events(self):
        if getattr(self, '_show_bound', False):
            return
        self._show_bound = True

        def _show(event):
            if event.IsShown():
                self._show_event_fired = True
                self.trigger_event('onshow')
            else:
                self.trigger_event('onhide')
            event.Skip()
        self.widget.Bind(wx.EVT_SHOW, _show)

    @property
    def onactivate(self): return self._events.get('onactivate')
    @onactivate.setter
    def onactivate(self, value):
        self.bind_event('onactivate', value)
        self._bind_activate_events()

    @property
    def ondeactivate(self): return self._events.get('ondeactivate')
    @ondeactivate.setter
    def ondeactivate(self, value):
        self.bind_event('ondeactivate', value)
        self._bind_activate_events()

    def _bind_activate_events(self):
        if getattr(self, '_activate_bound', False):
            return
        self._activate_bound = True

        def _act(event):
            self.trigger_event('onactivate' if event.GetActive() else 'ondeactivate')
            event.Skip()
        self.widget.Bind(wx.EVT_ACTIVATE, _act)

    @property
    def onpaint(self): return self._events.get('onpaint')
    @onpaint.setter
    def onpaint(self, value):
        self.bind_event('onpaint', value)

        def _paint(event):
            self.trigger_event('onpaint')
            event.Skip()
        self.widget.Bind(wx.EVT_PAINT, _paint)

    @property
    def ontimer(self): return self._events.get('ontimer')
    @ontimer.setter
    def ontimer(self, value):
        self.bind_event('ontimer', value)


class PFormMDI(PForm):
    def __init__(self):
        super().__init__()
        # In RapidP, MDI child window behavior maps to OS child instances natively


class PButton(PWidget):
    _uses_command_click = True

    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.Button(p, label=self._caption)
        self._place_widget()
        self._bind_standard_events()

    @property
    def caption(self): return getattr(self, '_caption', '')
    @caption.setter
    def caption(self, value):
        self._caption = str(value).replace('&', '')
        self.widget.SetLabel(self._caption)

    @property
    def onclick(self): return self._events.get('onclick')
    @onclick.setter
    def onclick(self, value):
        self.bind_event('onclick', value)
        self._bind_standard_events()
        self.widget.Bind(wx.EVT_BUTTON, lambda e: self.trigger_event('onclick'))

    def _on_left_down(self, event):
        self._fire_mouse('onmousedown', 1, event)


class PLabel(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.StaticText(p, label=self._caption,
                                    style=wx.ALIGN_LEFT)
        self._place_widget()
        self._bind_standard_events()

    @property
    def caption(self): return getattr(self, '_caption', '')
    @caption.setter
    def caption(self, value):
        self._caption = str(value).replace('&', '')
        self.widget.SetLabel(self._caption)

    def _apply_alignment(self):
        style_map = {0: wx.ALIGN_LEFT, 1: wx.ALIGN_RIGHT, 2: wx.ALIGN_CENTER_HORIZONTAL}
        style = style_map.get(int(self._alignment), wx.ALIGN_LEFT)
        try:
            self.widget.SetWindowStyleFlag(style)
            self.widget.SetLabel(self._caption)
        except Exception:
            pass

    @property
    def wordwrap(self): return getattr(self, '_wordwrap', 0)
    @wordwrap.setter
    def wordwrap(self, value):
        self._wordwrap = int(value)
        try:
            self.widget.Wrap(self._width if self._wordwrap else 0)
        except Exception:
            pass

    @property
    def autosize(self):
        return 1 if getattr(self, '_autosize', False) else 0
    @autosize.setter
    def autosize(self, value):
        self._autosize = bool(int(value))
        if self._autosize and self.widget is not None:
            try:
                size = self.widget.GetBestSize()
                self._width = _undip(size.x)
                self._height = _undip(size.y)
                self._place_widget()
            except Exception:
                pass

    @property
    def transparent(self):
        return 1 if getattr(self, '_transparent', False) else 0
    @transparent.setter
    def transparent(self, value):
        self._transparent = bool(int(value))
        if self.widget is not None:
            try:
                if self._transparent:
                    self.widget.SetBackgroundStyle(wx.BG_STYLE_TRANSPARENT)
                else:
                    self.widget.SetBackgroundStyle(wx.BG_STYLE_SYSTEM)
                self.widget.Refresh()
            except Exception:
                pass


class PEdit(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self._readonly = False
        self._passwordchar = ''
        self._maxlength = 0
        self.widget = wx.TextCtrl(p, value='', style=wx.TE_PROCESS_ENTER)
        self._place_widget()
        self._bind_standard_events()
        self._bind_change()

    def _bind_change(self):
        self.widget.Bind(wx.EVT_TEXT, lambda e: self.trigger_event('onchange'))

    @property
    def text(self):
        return self.widget.GetValue()
    @text.setter
    def text(self, value):
        self.widget.SetValue(str(value))

    @property
    def maxlength(self): return self._maxlength
    @maxlength.setter
    def maxlength(self, value):
        self._maxlength = int(value)
        self.widget.SetMaxLength(self._maxlength)

    @property
    def readonly(self): return 1 if self._readonly else 0
    @readonly.setter
    def readonly(self, value):
        self._readonly = bool(int(value))
        self.widget.SetEditable(not self._readonly)

    @property
    def passwordchar(self): return self._passwordchar
    @passwordchar.setter
    def passwordchar(self, value):
        self._passwordchar = str(value or '')[:1]
        if self._passwordchar:
            self.widget.SetWindowStyleFlag(self.widget.GetWindowStyle() | wx.TE_PASSWORD)
        else:
            self.widget.SetWindowStyleFlag(self.widget.GetWindowStyle() & ~wx.TE_PASSWORD)

    @property
    def selstart(self): return self.widget.GetInsertionPoint()
    @selstart.setter
    def selstart(self, value):
        length = self.sellength
        self.widget.SetSelection(int(value), int(value) + int(length))

    @property
    def sellength(self):
        a, b = self.widget.GetSelection()
        return b - a
    @sellength.setter
    def sellength(self, value):
        start = self.selstart
        self.widget.SetSelection(int(start), int(start) + int(value))

    @property
    def seltext(self):
        return self.widget.GetStringSelection()

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self.bind_event('onchange', value)

    @property
    def borderstyle(self):
        return getattr(self, '_borderstyle', 1)
    @borderstyle.setter
    def borderstyle(self, value):
        self._borderstyle = value
        self._restyle_text()

    def _restyle_text(self):
        """Rebuild the TextCtrl style flags (border/password are
        creation-only styles in wx)."""
        style = wx.TE_PROCESS_ENTER
        bs = getattr(self, '_borderstyle', 1)
        key = bs.lower() if isinstance(bs, str) else bs
        if key in (0, 'bsnone', '0'):
            style |= wx.NO_BORDER
        elif key in (2, 'bsraised', '2'):
            style |= wx.RAISED_BORDER
        elif key in (3, 'bssunken', '3'):
            style |= wx.SUNKEN_BORDER
        else:
            style |= wx.SIMPLE_BORDER
        if getattr(self, '_alignment', 0) == 1:
            style |= wx.TE_RIGHT
        elif getattr(self, '_alignment', 0) == 2:
            style |= wx.TE_CENTER
        if getattr(self, '_passwordchar', ''):
            style |= wx.TE_PASSWORD
        try:
            self.widget.SetWindowStyleFlag(style)
        except Exception:
            pass

    def _apply_alignment(self):
        self._restyle_text()

    def clear(self):
        self.widget.Clear()

    def selectall(self):
        self.widget.SelectAll()

    def copytoclipboard(self):
        self.widget.Copy()

    def cuttoclipboard(self):
        self.widget.Cut()

    def pastefromclipboard(self):
        self.widget.Paste()

    def undo(self):
        if self.widget.CanUndo():
            self.widget.Undo()

    def redo(self):
        if self.widget.CanRedo():
            self.widget.Redo()


class PCanvas(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self._prims = []
        self._pen_color = 0
        self._pen_width = 1
        self._brush_color = 0xFFFFFF  # white
        self.widget = wx.Panel(p)
        self.widget.SetBackgroundColour(wx.WHITE)
        try:
            self.widget.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        except Exception:
            pass
        self.widget.Bind(wx.EVT_PAINT, self._on_paint)
        self._place_widget()
        self._bind_standard_events()

    # ── pen/brush state (RapidP BGR colors) ───────────────────────────
    @property
    def pencolor(self): return self._pen_color
    @pencolor.setter
    def pencolor(self, value):
        self._pen_color = int(value) if value is not None else 0

    @property
    def penwidth(self): return self._pen_width
    @penwidth.setter
    def penwidth(self, value):
        self._pen_width = max(1, int(value))

    @property
    def brushcolor(self): return self._brush_color
    @brushcolor.setter
    def brushcolor(self, value):
        self._brush_color = int(value) if value is not None else 0

    # ── OnPaint event ─────────────────────────────────────────────────
    @property
    def onpaint(self): return self._events.get('onpaint')
    @onpaint.setter
    def onpaint(self, value):
        self.bind_event('onpaint', value)

    def _on_paint(self, event):
        dc = wx.AutoBufferedPaintDC(self.widget)
        dc.SetBackground(wx.Brush(self.widget.GetBackgroundColour()))
        dc.Clear()
        for kind, args in self._prims:
            try:
                if kind == 'pset':
                    x, y, c = args
                    dc.SetPen(wx.Pen(_to_wx_colour(c, wx.BLACK)))
                    dc.SetBrush(wx.Brush(_to_wx_colour(c, wx.BLACK)))
                    dc.DrawCircle(_sx(x), _sx(y), 1)
                elif kind == 'line':
                    x1, y1, x2, y2, c, w = args
                    dc.SetPen(wx.Pen(_to_wx_colour(c, wx.BLACK), _sx(max(1, w))))
                    dc.DrawLine(_sx(x1), _sx(y1), _sx(x2), _sx(y2))
                elif kind == 'fillrect':
                    x1, y1, x2, y2, c = args
                    col = _to_wx_colour(c, wx.BLACK)
                    dc.SetPen(wx.Pen(col))
                    dc.SetBrush(wx.Brush(col))
                    dc.DrawRectangle(_sx(x1), _sx(y1), _sx(x2 - x1), _sx(y2 - y1))
                elif kind == 'rectangle':
                    x1, y1, x2, y2, c, w = args
                    dc.SetPen(wx.Pen(_to_wx_colour(c, wx.BLACK), _sx(max(1, w))))
                    dc.SetBrush(wx.TRANSPARENT_BRUSH)
                    dc.DrawRectangle(_sx(x1), _sx(y1), _sx(x2 - x1), _sx(y2 - y1))
                elif kind == 'circle':
                    x, y, r, c, fill, w = args
                    dc.SetPen(wx.Pen(_to_wx_colour(c, wx.BLACK), _sx(max(1, w))))
                    if fill is None:
                        dc.SetBrush(wx.TRANSPARENT_BRUSH)
                    else:
                        dc.SetBrush(wx.Brush(_to_wx_colour(fill, wx.TRANSPARENT)))
                    dc.DrawCircle(_sx(x), _sx(y), _sx(r))
                elif kind == 'text':
                    x, y, text, c, size = args
                    dc.SetTextForeground(_to_wx_colour(c, wx.BLACK))
                    dc.SetFont(wx.Font(int(size), wx.FONTFAMILY_DEFAULT,
                                       wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL))
                    dc.DrawText(str(text), _sx(x), _sx(y))
                elif kind == 'image':
                    bitmap, x, y = args
                    dc.DrawBitmap(bitmap, _sx(x), _sx(y), True)
            except Exception:
                pass
        self.trigger_event('onpaint')

    def pset(self, x, y, color=0):
        self._prims.append(('pset', (x, y, color)))
        self.widget.Refresh()

    def line(self, x1, y1, x2, y2, color=0):
        self._prims.append(('line', (x1, y1, x2, y2, color, self._pen_width)))
        self.widget.Refresh()

    def fillrect(self, x1, y1, x2, y2, color=0):
        self._prims.append(('fillrect', (x1, y1, x2, y2, color)))
        self.widget.Refresh()

    def rectangle(self, x1, y1, x2, y2, color=0):
        self._prims.append(('rectangle', (x1, y1, x2, y2, color, self._pen_width)))
        self.widget.Refresh()

    def circle(self, x, y, radius, color=0):
        self._prims.append(('circle', (x, y, radius, color, None, self._pen_width)))
        self.widget.Refresh()

    def fillcircle(self, x, y, radius, color=0, fillcolor=None):
        self._prims.append(('circle', (x, y, radius, color, fillcolor, self._pen_width)))
        self.widget.Refresh()

    def drawtext(self, x, y, text, color=0, fontsize=9):
        self._prims.append(('text', (x, y, text, color, fontsize)))
        self.widget.Refresh()

    def textout(self, x, y, text, color=0):
        """RapidP Canvas.TextOut alias of DrawText with current font color."""
        self.drawtext(x, y, text, color if color else self._fontcolor or color)

    def cls(self):
        self._prims = []
        self.widget.Refresh()

    def paint(self):
        self.widget.Refresh()

    def textwidth(self, text):
        dc = wx.ClientDC(self.widget)
        w, h = dc.GetTextExtent(str(text))
        return _undip(w)

    def textheight(self, text):
        dc = wx.ClientDC(self.widget)
        w, h = dc.GetTextExtent(str(text))
        return _undip(h)

    def floodfill(self, x, y, color=0):
        """Flood-fill from (x, y): clears drawing over the area — wx supports
        native flood fill only from a DC, so this replaces the prim stack
        with a filled background rect of *color* (closest compatible
        behavior for the immediate-mode prim model)."""
        self._prims.append(('fillrect', (0, 0, self._width, self._height, color)))
        self.widget.Refresh()

    def draw(self, filename, x=0, y=0):
        """Draw an image file onto the canvas at (x, y)."""
        if _PILImage is None:
            return
        try:
            img = _PILImage.open(str(filename)).convert('RGB')
            self._prims.append(('image', (_pil_to_bitmap(img), x, y)))
            self.widget.Refresh()
        except Exception:
            pass

    def loadfromfile(self, filename):
        """Load an image file as the canvas background."""
        self.cls()
        self.draw(filename, 0, 0)

    def savetofile(self, filename):
        """Save the current canvas content as a PNG/JPEG image."""
        if _PILImage is None:
            return
        try:
            img = _PILImage.new('RGB', (max(1, self._width), max(1, self._height)),
                                (255, 255, 255))
            draw = _PILDraw.Draw(img)
            for kind, args in self._prims:
                self._draw_prim_pil(draw, kind, args)
            img.save(str(filename))
        except Exception:
            pass

    def _draw_prim_pil(self, draw, kind, args):
        color = lambda c: self._pil_color(c) if hasattr(self, '_pil_color') else '#000000'
        try:
            if kind == 'pset':
                x, y, c = args
                draw.point((int(x), int(y)), fill=self._pil_color(c))
            elif kind == 'line':
                x1, y1, x2, y2, c, w = args
                draw.line((int(x1), int(y1), int(x2), int(y2)),
                          fill=self._pil_color(c), width=max(1, int(w)))
            elif kind == 'fillrect':
                x1, y1, x2, y2, c = args
                draw.rectangle((int(x1), int(y1), int(x2), int(y2)),
                               fill=self._pil_color(c))
            elif kind == 'rectangle':
                x1, y1, x2, y2, c, w = args
                draw.rectangle((int(x1), int(y1), int(x2), int(y2)),
                               outline=self._pil_color(c), width=max(1, int(w)))
            elif kind == 'circle':
                x, y, r, c, fill, w = args
                draw.ellipse((int(x) - int(r), int(y) - int(r),
                              int(x) + int(r), int(y) + int(r)),
                             outline=self._pil_color(c),
                             fill=self._pil_color(fill) if fill is not None else None)
            elif kind == 'text':
                x, y, text, c, size = args
                draw.text((int(x), int(y)), str(text), fill=self._pil_color(c))
        except Exception:
            pass

    def _pil_color(self, color):
        if isinstance(color, int):
            return (color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF)
        if isinstance(color, str) and color.startswith('#'):
            return color
        return (0, 0, 0)

    def stretch(self, source, x, y, w, h):
        """Draw *source* (a PImage or file path) scaled to w×h at (x, y)."""
        try:
            if hasattr(source, '_pil_image') and source._pil_image is not None:
                img = source._pil_image.resize((int(w), int(h)), _PILImage.LANCZOS)
            elif isinstance(source, (str,)) and _PILImage is not None:
                img = _PILImage.open(str(source)).convert('RGB').resize(
                    (int(w), int(h)), _PILImage.LANCZOS)
            else:
                return
            self._prims.append(('image', (_pil_to_bitmap(img), x, y)))
            self.widget.Refresh()
        except Exception:
            pass

    def copyrect(self, source, x, y):
        """Draw *source* (a PImage or file path) 1:1 at (x, y)."""
        try:
            if isinstance(source, str):
                self.draw(source, x, y)
            elif hasattr(source, '_pil_image') and source._pil_image is not None:
                self._prims.append(('image', (_pil_to_bitmap(source._pil_image), x, y)))
                self.widget.Refresh()
        except Exception:
            pass


def _pil_to_bitmap(pil_image):
    """Convert a PIL image to wx.Bitmap."""
    w, h = pil_image.size
    image = wx.Image(w, h)
    image.SetData(pil_image.convert('RGB').tobytes())
    return wx.Bitmap(image)


class PPanel(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.Panel(p)
        self._bevelinner = 0
        self._bevelouter = 0
        self._place_widget()
        self._bind_standard_events()

    @property
    def caption(self): return self._caption
    @caption.setter
    def caption(self, value):
        self._caption = str(value)
        # Panels have no native label; render via tooltip-less static text
        # child is avoided — stored for codegen/design-surface parity.
        self._apply_panel_style()

    @property
    def bevelinner(self): return self._bevelinner
    @bevelinner.setter
    def bevelinner(self, value):
        self._bevelinner = int(value) if value else 0
        self._apply_panel_style()

    @property
    def bevelouter(self): return self._bevelouter
    @bevelouter.setter
    def bevelouter(self, value):
        self._bevelouter = int(value) if value else 0
        self._apply_panel_style()

    @property
    def borderstyle(self):
        return getattr(self, '_borderstyle', 0)
    @borderstyle.setter
    def borderstyle(self, value):
        self._borderstyle = value
        self._apply_panel_style()

    def _apply_panel_style(self):
        if self.widget is None:
            return
        try:
            style = wx.BORDER_NONE
            outer = self._bevelouter
            key = outer.lower() if isinstance(outer, str) else outer
            if key in (1, 'bvlowered', '1'):
                style = wx.BORDER_SUNKEN
            elif key in (2, 'bvraised', '2') or outer not in (0, 'bvnone', '0'):
                style = wx.BORDER_RAISED
            bs = getattr(self, '_borderstyle', None)
            if bs is not None:
                bkey = bs.lower() if isinstance(bs, str) else bs
                if bkey in (1, 'bssingle', '1'):
                    style = wx.BORDER_SIMPLE
                elif bkey in (2, 'bsraised', '2'):
                    style = wx.BORDER_RAISED
                elif bkey in (3, 'bssunken', '3'):
                    style = wx.BORDER_SUNKEN
            self.widget.SetWindowStyleFlag(style)
        except Exception:
            pass

    @property
    def onresize(self): return self._events.get('onresize')
    @onresize.setter
    def onresize(self, value):
        self.bind_event('onresize', value)
        if self.widget is not None:
            self.widget.Bind(wx.EVT_SIZE,
                             lambda e: (self.trigger_event('onresize'), e.Skip()))


class PCodeEditor(PWidget):
    _KEYWORDS = ("SUB FUNCTION END CREATE IF THEN ELSE ELSEIF DIM AS CONST DECLARE IMPORT TYPE "
                 "WITH SELECT CASE DO LOOP UNTIL WHILE WEND EXIT NOT AND OR XOR MOD FOR NEXT "
                 "TO STEP BYREF BYVAL RETURN GOTO GOSUB STATIC SHARED DEFINT DEFLNG DEFSNG "
                 "DEFDBL DEFSTR DATA READ RESTORE PRINT INPUT OPEN CLOSE WRITE APPEND OUTPUT "
                 "BINARY RANDOM LEN GET PUT EOF LOF SEEK LINE CALL CLASS PROPERTY METHOD NEW SET "
                 "TRUE FALSE INTEGER STRING SINGLE DOUBLE LONG BYTE SHORT WORD DWORD PFORM "
                 "PBUTTON PLABEL PEDIT PPANEL PCANVAS PCHECKBOX PCOMBOBOX PRADIOBUTTON PLISTBOX "
                 "PGROUPBOX PPROGRESSBAR PTIMER PRICHEDIT PMAINMENU PMENUITEM PTABCONTROL "
                 "PCODEEDITOR PSTRINGGRID PSAVEDIALOG POPENDIALOG PCOLORDIALOG PFONTDIALOG "
                 "PFILEDIALOG PFILESTREAM PMYSQL PSQLITE PSCROLLBAR PSTATUSBAR PIMAGE PICON "
                 "PLINE PHTML PMIDI PFILELISTBOX PLISTVIEW PTREEVIEW PSPLITTER PTRACKBAR "
                 "PSCROLLBOX PPOPUPMENU PINI PMEMORYSTREAM PSTRINGLIST PPRINTER")

    # container-lexer style ids (used when STC_LEX_* is unavailable)
    _STYLE_DEFAULT = 0
    _STYLE_KEYWORD = 1
    _STYLE_STRING = 2
    _STYLE_COMMENT = 3
    _STYLE_NUMBER = 4
    _STYLE_TYPE = 5

    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        if _wx_stc is not None:
            self.widget = _wx_stc.StyledTextCtrl(p)
            self._init_stc()
        else:
            self.widget = wx.TextCtrl(p, value='', style=wx.TE_MULTILINE)
        self._place_widget()
        self._bind_standard_events()

    def _init_stc(self):
        stc = _wx_stc
        w = self.widget
        base_style = "face:Courier New,size:11,fore:#D4D4D4,back:#1E1E1E"
        # Scintilla 5.x (wxWidgets 3.3+) removed the STC_LEX_* lexer
        # constants; degrade to plain styling when they are unavailable.
        self._container_lexing = False
        lex_basic = getattr(stc, 'STC_LEX_BASIC', None)
        if lex_basic is not None:
            w.SetLexer(lex_basic)
            w.SetKeyWords(0, self._KEYWORDS)
            w.StyleSetSpec(stc.STC_STYLE_DEFAULT, base_style)
            w.StyleClearAll()
            for style_name, spec in (
                    ('STC_B_DEFAULT', "face:Courier New,size:11,fore:#D4D4D4,back:#1E1E1E"),
                    ('STC_B_KEYWORD', "fore:#569CD6,bold"),
                    ('STC_B_KEYWORD2', "fore:#4EC9B0"),
                    ('STC_B_STRING', "fore:#CE9178"),
                    ('STC_B_COMMENT', "fore:#6A9955,italic"),
                    ('STC_B_NUMBER', "fore:#B5CEA8")):
                style_id = getattr(stc, style_name, None)
                if style_id is not None:
                    w.StyleSetSpec(style_id, spec)
        else:
            # Container-based highlighting (Scintilla 5.x / wx 3.3+ builds)
            self._container_lexing = True
            w.SetLexer(stc.STC_LEX_CONTAINER)
            w.StyleSetSpec(stc.STC_STYLE_DEFAULT, base_style)
            w.StyleClearAll()
            self._define_container_styles()
            w.Bind(stc.EVT_STC_STYLENEEDED, self._on_style_needed)
        w.SetCaretForeground(wx.WHITE)
        w.SetSelBackground(True, wx.Colour(0x26, 0x4F, 0x78))
        margin_number = getattr(stc, 'STC_MARGIN_NUMBER', 1)
        w.SetMarginType(0, margin_number)
        w.SetMarginWidth(0, _sx(40))
        w.SetMarginWidth(1, 0)
        wrap_none = getattr(stc, 'STC_WRAP_NONE', 0)
        w.SetWrapMode(wrap_none)
        w.SetTabWidth(4)
        w.Bind(stc.EVT_STC_MODIFIED, lambda e: self.trigger_event('onchange'))
        # Autocomplete: trigger on word characters while typing.
        w.Bind(stc.EVT_STC_CHARADDED, self._stc_char_added)
        if lex_basic is not None:
            w.Colourise(0, 1)

    def _stc_char_added(self, event):
        if not getattr(self, '_ac_words', ''):
            return
        ch = chr(event.GetKey())
        if not (ch.isalnum() or ch == '_'):
            return
        pos = self.widget.GetCurrentPos()
        start = pos
        while start > 0:
            ch_prev = chr(self.widget.GetCharAt(start - 1))
            if not (ch_prev.isalnum() or ch_prev == '_'):
                break
            start -= 1
        root = self.widget.GetTextRange(start, pos)
        if len(root) < 2:
            return
        words = self._ac_words.split()
        matches = [wd for wd in words
                   if wd.lower().startswith(root.lower()) and wd.lower() != root.lower()]
        if matches:
            self.widget.AutoCompShow(len(root), ' '.join(matches))

    def _define_container_styles(self):
        w = self.widget
        styles = {
            self._STYLE_KEYWORD: "fore:#569CD6,bold",
            self._STYLE_STRING: "fore:#CE9178",
            self._STYLE_COMMENT: "fore:#6A9955,italic",
            self._STYLE_NUMBER: "fore:#B5CEA8",
            self._STYLE_TYPE: "fore:#4EC9B0",
        }
        for style_id, spec in styles.items():
            w.StyleSetSpec(style_id, spec)

    _KW_RE = None

    def _compile_highlight_patterns(self):
        import re
        cls = PCodeEditor
        cls._KW_RE = re.compile(
            r'\b(SUB|FUNCTION|END|CREATE|IF|THEN|ELSE|ELSEIF|DIM|AS|CONST|DECLARE|'
            r'IMPORT|FROM|TYPE|WITH|SELECT|CASE|DO|LOOP|UNTIL|WHILE|WEND|EXIT|NOT|AND|'
            r'OR|XOR|MOD|FOR|NEXT|TO|STEP|BYREF|BYVAL|RETURN|GOTO|GOSUB|PRINT|INPUT|'
            r'OPEN|CLOSE|WRITE|APPEND|OUTPUT|BINARY|CALL|TRUE|FALSE)\b', re.IGNORECASE)
        cls._TYPE_RE = re.compile(r'\bP[A-Z][A-Za-z0-9]*\b')
        cls._NUM_RE = re.compile(r'\b\d+(?:\.\d+)?\b')
        cls._STR_RE = re.compile(r'"[^"\n]*"')

    def _on_style_needed(self, event):
        """Container-lexer highlighting: style from the last styled
        position to the end of the modified text."""
        if PCodeEditor._KW_RE is None:
            self._compile_highlight_patterns()
        w = self.widget
        try:
            first_line = w.LineFromPosition(w.GetEndStyled())
            last_line = w.LineFromPosition(w.GetTextLength())
        except Exception:
            return
        for line_no in range(first_line, last_line + 1):
            try:
                self._style_line(line_no)
            except Exception:
                pass

    def _style_line(self, line_no):
        w = self.widget
        pos = w.PositionFromLine(line_no)
        text = w.GetLine(line_no)
        if not text:
            return
        w.StartStyling(pos)
        w.SetStyling(len(text), self._STYLE_DEFAULT)

        occupied = bytearray(len(text))
        for m in self._STR_RE.finditer(text):
            w.StartStyling(pos + m.start())
            w.SetStyling(m.end() - m.start(), self._STYLE_STRING)
            for i in range(m.start(), m.end()):
                occupied[i] = 1
        ci = text.find("'")
        while ci != -1 and occupied[ci]:
            ci = text.find("'", ci + 1)
        if ci != -1:
            w.StartStyling(pos + ci)
            w.SetStyling(len(text) - ci, self._STYLE_COMMENT)
            for i in range(ci, len(text)):
                occupied[i] = 1
        for m in self._NUM_RE.finditer(text):
            if not any(occupied[m.start():m.end()]):
                w.StartStyling(pos + m.start())
                w.SetStyling(m.end() - m.start(), self._STYLE_NUMBER)
        for m in self._KW_RE.finditer(text):
            if not any(occupied[m.start():m.end()]):
                w.StartStyling(pos + m.start())
                w.SetStyling(m.end() - m.start(), self._STYLE_KEYWORD)
        for m in self._TYPE_RE.finditer(text):
            if not any(occupied[m.start():m.end()]):
                w.StartStyling(pos + m.start())
                w.SetStyling(m.end() - m.start(), self._STYLE_TYPE)

    def getsubs(self):
        """Return [(name, line_number)] for each SUB/FUNCTION in the text,
        in source order (navigator support)."""
        import re
        result = []
        for i, line in enumerate(self.text.split('\n'), 1):
            m = re.match(r'\s*(SUB|FUNCTION)\s+(\w+)', line, re.IGNORECASE)
            if m:
                result.append((m.group(2), i))
        return result

    @property
    def text(self): return self.widget.GetText() if _wx_stc else self.widget.GetValue()
    @text.setter
    def text(self, val):
        if _wx_stc:
            self.widget.SetText(str(val))
            self._highlight()
        else:
            self.widget.SetValue(str(val))

    def _highlight(self):
        if not _wx_stc:
            return
        # The BASIC lexer styles as-you-type; force a re-lex of the buffer.
        end = self.widget.GetLength()
        self.widget.Colourise(0, end)

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self.bind_event('onchange', value)
        if _wx_stc is None:
            self.widget.Bind(wx.EVT_TEXT, lambda e: self.trigger_event('onchange'))

    def clear(self):
        if _wx_stc:
            self.widget.ClearAll()
        else:
            self.widget.Clear()

    def selectall(self):
        self.widget.SelectAll()

    def copytoclipboard(self):
        self.widget.Copy()

    def cuttoclipboard(self):
        self.widget.Cut()

    def pastefromclipboard(self):
        self.widget.Paste()

    def undo(self):
        if self.widget.CanUndo():
            self.widget.Undo()

    def redo(self):
        if self.widget.CanRedo():
            self.widget.Redo()

    def addstrings(self, *lines):
        for line in lines:
            if _wx_stc:
                self.widget.AddText(str(line) + '\n')
            else:
                self.widget.AppendText(str(line) + '\n')

    def loadfromfile(self, filename):
        try:
            with open(str(filename), 'r', encoding='utf-8', errors='replace') as f:
                self.text = f.read()
        except Exception:
            pass

    def savetofile(self, filename):
        try:
            with open(str(filename), 'w', encoding='utf-8') as f:
                f.write(self.text)
        except Exception:
            pass

    def gotosub(self, name):
        import re
        target = str(name).strip().upper()
        for i in range(self.widget.GetNumberOfLines()):
            line = self.widget.GetLineText(i).strip().upper()
            if re.match(r'(SUB|FUNCTION)\s+' + re.escape(target) + r'\b', line):
                self.gotoline(i + 1)
                return True
        return False

    def gotoline(self, line_num):
        line_num = max(1, int(line_num))
        if _wx_stc:
            self.widget.GotoLine(line_num - 1)
            self.widget.SetFocus()
        else:
            self.widget.SetInsertionPoint(self.widget.XYToPosition(0, line_num - 1))

    @property
    def getsublist(self):
        import re
        names = []
        text = self.text
        for line in text.split('\n'):
            m = re.match(r'\s*(SUB|FUNCTION)\s+(\w+)', line, re.IGNORECASE)
            if m:
                names.append(m.group(2))
        return ','.join(names)

    @property
    def line(self): return self.widget.GetCurrentLine() + 1
    @property
    def linecount(self):
        if _wx_stc:
            return self.widget.GetLineCount()
        return self.widget.GetNumberOfLines()
    @property
    def caretx(self):
        if _wx_stc:
            return self.widget.GetColumn(self.widget.GetCurrentPos())
        return 0
    @property
    def carety(self): return self.widget.GetCurrentLine() if _wx_stc else 0

    @property
    def readonly(self):
        if _wx_stc:
            return 1 if self.widget.GetReadOnly() else 0
        return 0
    @readonly.setter
    def readonly(self, value):
        if _wx_stc:
            self.widget.SetReadOnly(bool(int(value)))

    @property
    def wordwrap(self):
        if _wx_stc:
            return 1 if self.widget.GetWrapMode() != _wx_stc.STC_WRAP_NONE else 0
        return 1 if (self.widget.GetWindowStyle() & wx.TE_WORDWRAP) else 0
    @wordwrap.setter
    def wordwrap(self, value):
        if _wx_stc:
            self.widget.SetWrapMode(
                _wx_stc.STC_WRAP_WORD if int(value) else _wx_stc.STC_WRAP_NONE)
        else:
            try:
                if int(value):
                    self.widget.SetWindowStyleFlag(
                        self.widget.GetWindowStyleFlag() | wx.TE_WORDWRAP)
                else:
                    self.widget.SetWindowStyleFlag(
                        self.widget.GetWindowStyleFlag() & ~wx.TE_WORDWRAP)
            except Exception:
                pass

    @property
    def selstart(self):
        if _wx_stc:
            return self.widget.GetSelectionStart()
        return self.widget.GetInsertionPoint()
    @selstart.setter
    def selstart(self, value):
        end = self.widget.GetSelectionEnd() if _wx_stc else self.sellength + int(value)
        self.widget.SetSelection(int(value), int(end))

    @property
    def sellength(self):
        if _wx_stc:
            return self.widget.GetSelectionEnd() - self.widget.GetSelectionStart()
        a, b = self.widget.GetSelection()
        return b - a
    @sellength.setter
    def sellength(self, value):
        if _wx_stc:
            start = self.widget.GetSelectionStart()
        else:
            start = self.widget.GetInsertionPoint()
        self.widget.SetSelection(int(start), int(start) + int(value))

    @property
    def seltext(self):
        if _wx_stc:
            return self.widget.GetSelectedText()
        return self.widget.GetStringSelection()

    @property
    def autocompletelist(self):
        return getattr(self, '_autocompletelist', '')
    @autocompletelist.setter
    def autocompletelist(self, value):
        self._autocompletelist = str(value) if value else ''
        if _wx_stc and self._autocompletelist:
            words = ' '.join(w.strip() for w in
                             self._autocompletelist.replace(',', ' ').split() if w.strip())
            self.widget.AutoCompSetSeparator(32)
            self.widget.AutoCompSetIgnoreCase(True)
            self._ac_words = words

    @property
    def highlighttypes(self):
        return getattr(self, '_highlighttypes', '')
    @highlighttypes.setter
    def highlighttypes(self, value):
        self._highlighttypes = str(value) if value else ''

    @property
    def borderstyle(self):
        return getattr(self, '_borderstyle', 1)
    @borderstyle.setter
    def borderstyle(self, value):
        self._borderstyle = value  # creation-only style in wx; stored

    @property
    def linenumbers(self): return getattr(self, '_linenumbers', 1)
    @linenumbers.setter
    def linenumbers(self, value):
        self._linenumbers = int(value)
        if _wx_stc:
            self.widget.SetMarginWidth(0, _sx(40) if self._linenumbers else 0)


class PTabControl(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.Notebook(p)
        self._tabs = []
        self._place_widget()
        self._bind_standard_events()

    def addtab(self, name):
        self.addtabs(name)

    def addtabs(self, *args):
        for name in args:
            page = wx.Panel(self.widget)
            self.widget.AddPage(page, str(name))
            self._tabs.append(page)

    def deletetab(self, index):
        idx = int(index)
        if 0 <= idx < len(self._tabs):
            self.widget.RemovePage(idx)
            self._tabs.pop(idx)

    def tab(self, index):
        """Return the tab page at index so children can parent to it."""
        idx = int(index)
        if 0 <= idx < len(self._tabs):
            return self._tabs[idx]
        return None

    @property
    def tabindex(self):
        return self.widget.GetSelection()
    @tabindex.setter
    def tabindex(self, val):
        idx = int(val)
        if 0 <= idx < len(self._tabs):
            self.widget.SetSelection(idx)

    @property
    def tabcount(self): return len(self._tabs)

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self._events['onchange'] = value
        self.widget.Bind(wx.EVT_NOTEBOOK_PAGE_CHANGED,
                         lambda e: self.trigger_event('onchange'))


class PGroupBox(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.StaticBox(p, label=self._caption)
        self._place_widget()
        self._bind_standard_events()


class PCheckBox(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.CheckBox(p, label=self._caption)
        self._place_widget()
        self._bind_standard_events()
        self.widget.Bind(wx.EVT_CHECKBOX, lambda e: self.trigger_event('onclick'))

    @property
    def checked(self): return 1 if self.widget.GetValue() else 0
    @checked.setter
    def checked(self, val): self.widget.SetValue(bool(val))

    @property
    def state(self):
        try:
            v = self.widget.Get3StateValue()
            if v == wx.CHK_CHECKED:
                return 1
            if v == wx.CHK_UNDETERMINED:
                return 2
            return 0
        except Exception:
            return 1 if self.widget.GetValue() else 0
    @state.setter
    def state(self, val):
        state = int(val)
        try:
            if state == 2:
                self.widget.Set3StateValue(wx.CHK_UNDETERMINED)
            elif state == 1:
                self.widget.Set3StateValue(wx.CHK_CHECKED)
            else:
                self.widget.Set3StateValue(wx.CHK_UNCHECKED)
        except Exception:
            self.widget.SetValue(bool(state))


class PRadioButton(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.RadioButton(p, label=self._caption)
        self._place_widget()
        self._bind_standard_events()

    @property
    def checked(self): return 1 if self.widget.GetValue() else 0
    @checked.setter
    def checked(self, val): self.widget.SetValue(bool(val))


class PComboBox(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.ComboBox(p, value='')
        self._place_widget()
        self._bind_standard_events()
        self.widget.Bind(wx.EVT_COMBOBOX, lambda e: self.trigger_event('onchange'))

    def additem(self, item):
        self.widget.Append(str(item))

    def additems(self, *items):
        for item in items:
            self.widget.Append(str(item))

    def clear(self):
        self.widget.SetValue('')
        self.widget.Clear()

    def deleteitem(self, index):
        idx = int(index)
        if 0 <= idx < self.widget.GetCount():
            self.widget.Delete(idx)

    @property
    def text(self): return self.widget.GetValue()
    @text.setter
    def text(self, val): self.widget.SetValue(str(val))

    @property
    def itemindex(self):
        return self.widget.GetSelection()
    @itemindex.setter
    def itemindex(self, val):
        idx = int(val)
        if 0 <= idx < self.widget.GetCount():
            self.widget.SetSelection(idx)

    @property
    def itemcount(self): return self.widget.GetCount()

    @property
    def sorted(self):
        return 1 if (self.widget.GetWindowStyle() & wx.CB_SORT) else 0
    @sorted.setter
    def sorted(self, value):
        pass  # wx.CB_SORT is a creation-only style

    @property
    def style(self): return getattr(self, '_style', 0)
    @style.setter
    def style(self, value):
        self._style = int(value) if value else 0

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self.bind_event('onchange', value)


class PListBox(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.ListBox(p)
        self._place_widget()
        self._bind_standard_events()
        self.widget.Bind(wx.EVT_LISTBOX, lambda e: self.trigger_event('onclick'))

    def additem(self, item):
        self.widget.Append(str(item))

    def additems(self, *items):
        for item in items:
            self.widget.Append(str(item))

    def clear(self):
        self.widget.Clear()

    def deleteitem(self, index):
        idx = int(index)
        if 0 <= idx < self.widget.GetCount():
            self.widget.Delete(idx)

    def item(self, index):
        idx = int(index)
        if 0 <= idx < self.widget.GetCount():
            return self.widget.GetString(idx)
        return ''

    @property
    def itemcount(self): return self.widget.GetCount()

    @property
    def itemindex(self):
        return self.widget.GetSelection()
    @itemindex.setter
    def itemindex(self, val):
        idx = int(val)
        if 0 <= idx < self.widget.GetCount():
            self.widget.SetSelection(idx)

    @property
    def onclick(self): return self._events.get('onclick')
    @onclick.setter
    def onclick(self, value):
        self.bind_event('onclick', value)

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self.bind_event('onchange', value)

    @property
    def sorted(self):
        return 1 if (self.widget.GetWindowStyle() & wx.LB_SORT) else 0
    @sorted.setter
    def sorted(self, value):
        pass  # wx.LB_SORT is a creation-only style

    @property
    def multiselect(self):
        return 1 if (self.widget.GetWindowStyle() & wx.LB_MULTIPLE) else 0
    @multiselect.setter
    def multiselect(self, value):
        try:
            if int(value):
                self.widget.SetWindowStyleFlag(
                    self.widget.GetWindowStyleFlag() | wx.LB_MULTIPLE)
            else:
                self.widget.SetWindowStyleFlag(
                    self.widget.GetWindowStyleFlag() & ~wx.LB_MULTIPLE)
        except Exception:
            pass


class PFileListBox(PListBox):
    def __init__(self, parent=None):
        super().__init__(parent)
        self._directory = "."
        self._mask = "*.*"
        self.showicons = False
        self._items = []
        self._update_list()

    @property
    def directory(self): return self._directory
    @directory.setter
    def directory(self, val):
        self._directory = str(val)
        self._update_list()

    @property
    def mask(self): return self._mask
    @mask.setter
    def mask(self, val):
        self._mask = str(val)
        self._update_list()

    @property
    def filename(self):
        idx = self.itemindex
        if idx >= 0 and self._items and len(self._items) > idx:
            return os.path.join(self._directory, self._items[idx])
        return ""

    def addfiletypes(self, *types): pass
    def delfiletypes(self, *types): pass
    def update(self): self._update_list()

    def _update_list(self):
        self.clear()
        self._items = []
        if os.path.isdir(self._directory):
            try:
                files = os.listdir(self._directory)
                for f in fnmatch.filter(files, self._mask):
                    self.additems(f)
                    self._items.append(f)
            except Exception:
                pass


class PMainMenu(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.MenuBar()
        if isinstance(p, wx.Frame):
            p.SetMenuBar(self.widget)


class PMenuItem(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.widget = None
        self._caption = ""
        self._menu = wx.Menu()
        self._owner_menubar = None
        self._owner_menu = None
        self._wx_item = None
        self._is_submenu = False

        parent_menu = None
        if isinstance(parent, PMainMenu):
            parent_menu = parent.widget
        elif isinstance(parent, PMenuItem):
            parent_menu = parent._menu if parent._is_submenu else (
                parent._owner_menu if parent._owner_menu is not None else None)
        else:
            pw = getattr(parent, 'widget', None)
            if isinstance(pw, (wx.MenuBar, wx.Menu)):
                parent_menu = pw

        if isinstance(parent_menu, wx.MenuBar):
            # wx refuses an empty menu title; a placeholder is used until
            # the caption is assigned (typically right after creation
            # inside a CREATE block).
            label = self._caption or ' '
            parent_menu.Append(self._menu, label)
            self._owner_menubar = parent_menu
            self._bar_index = parent_menu.GetMenuCount() - 1
            self._is_submenu = True
        elif isinstance(parent_menu, wx.Menu):
            label = self._caption or ' '
            self._wx_item = parent_menu.Append(-1, label)
            parent_menu.Bind(wx.EVT_MENU,
                             lambda e: self.trigger_event('onclick'), self._wx_item)
            self._owner_menu = parent_menu

    @property
    def caption(self): return self._caption
    @caption.setter
    def caption(self, value):
        # Menus keep '&' mnemonics (wx renders them as underlined accelerators)
        self._caption = str(value)
        if self._caption == '-' and self._wx_item is not None:
            # Separator idiom: a caption of '-' removes the plain item
            try:
                self._owner_menu.Delete(self._wx_item)
            except Exception:
                pass
            self._wx_item = None
            return
        if self._owner_menubar is not None:
            try:
                self._owner_menubar.SetMenuLabel(self._bar_index,
                                                 self._caption or ' ')
            except Exception:
                pass
        if self._wx_item is not None:
            try:
                label = self._caption
                shortcut = getattr(self, '_shortcut', '')
                if shortcut:
                    label = f"{label}\t{shortcut}"
                self._wx_item.SetItemLabel(label or ' ')
            except Exception:
                pass

    @property
    def checked(self):
        return 1 if getattr(self, '_checked', False) else 0
    @checked.setter
    def checked(self, value):
        self._checked = bool(int(value))
        if self._wx_item is not None:
            try:
                self._wx_item.Check(self._checked)
            except Exception:
                pass

    @property
    def shortcut(self):
        return getattr(self, '_shortcut', '')
    @shortcut.setter
    def shortcut(self, value):
        self._shortcut = str(value) if value else ''
        self.caption = self._caption  # re-apply label with accelerator

    def clear(self):
        """Remove all entries from this item's submenu."""
        self._menu = wx.Menu()
        if self._owner_menubar is not None:
            try:
                self._owner_menubar.Replace(self._bar_index, self._menu, self._caption)
            except Exception:
                pass


class PTimer(PObject):
    def __init__(self, parent=None):
        super().__init__()
        self._interval = 1000
        self._enabled = True
        self._timer = wx.Timer()

    @property
    def interval(self): return self._interval
    @interval.setter
    def interval(self, val):
        self._interval = int(val)
        self._restart()

    @property
    def enabled(self): return self._enabled
    @enabled.setter
    def enabled(self, val):
        self._enabled = bool(val)
        if self._enabled:
            self._restart()
        else:
            self._stop()

    @property
    def ontimer(self): return self._events.get('ontimer')
    @ontimer.setter
    def ontimer(self, val):
        self.bind_event('ontimer', val)
        self._restart()

    def _restart(self):
        self._stop()
        get_app()
        if self._enabled and self.ontimer:
            self._timer.Bind(wx.EVT_TIMER, lambda e: self._tick())
            self._timer.Start(self._interval, wx.TIMER_CONTINUOUS)

    def _stop(self):
        if self._timer.IsRunning():
            self._timer.Stop()

    def _tick(self):
        self.trigger_event('ontimer')
        if self._enabled and not self._timer.IsRunning():
            self._timer.Start(self._interval, wx.TIMER_CONTINUOUS)


class PProgressBar(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.Gauge(p, range=100)
        self._position = 0
        self._max = 100
        self._place_widget()
        self._bind_standard_events()

    @property
    def position(self): return self._position
    @position.setter
    def position(self, val):
        self._position = int(val)
        self.widget.SetValue(self._position)

    @property
    def min(self): return getattr(self, '_min', 0)
    @min.setter
    def min(self, val):
        self._min = int(val)  # wx.Gauge range starts at 0; stored for parity

    @property
    def max(self): return self._max
    @max.setter
    def max(self, val):
        self._max = int(val)
        self.widget.SetRange(self._max)

    def stepit(self, step=1):
        self.position = self._position + int(step)

    def stepby(self, step):
        self.stepit(step)


class PListView(PWidget):
    _VIEW_STYLES = {0: wx.LC_REPORT, 'vsreport': wx.LC_REPORT,
                    1: wx.LC_LIST, 'vslist': wx.LC_LIST}

    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.ListCtrl(p, style=wx.LC_REPORT)
        self._items = []
        self._columns = []
        self._place_widget()
        self._bind_standard_events()
        self._bind_list_events()

    def _bind_list_events(self):
        if self.widget is None or not isinstance(self.widget, wx.EvtHandler):
            return
        self.widget.Bind(wx.EVT_LIST_ITEM_SELECTED,
                         lambda e: self.trigger_event('onclick'))
        self.widget.Bind(wx.EVT_LIST_ITEM_ACTIVATED,
                         lambda e: self.trigger_event('ondblclick'))
        self.widget.Bind(wx.EVT_LIST_COL_CLICK,
                         lambda e: self.trigger_event('oncolumnclick',
                                                      getattr(e, 'GetColumn', lambda: 0)()))
        self.widget.Bind(wx.EVT_LIST_ITEM_CHECKED if hasattr(wx, 'EVT_LIST_ITEM_CHECKED')
                         else wx.EVT_LIST_ITEM_SELECTED,
                         lambda e: self.trigger_event('onitemcheck'))

    @property
    def viewstyle(self): return getattr(self, '_viewstyle', 0)
    @viewstyle.setter
    def viewstyle(self, value):
        self._viewstyle = value
        key = value.lower() if isinstance(value, str) else value
        style = self._VIEW_STYLES.get(key, wx.LC_REPORT)
        try:
            current = self.widget.GetWindowStyleFlag()
            current &= ~(wx.LC_REPORT | wx.LC_LIST)
            self.widget.SetWindowStyleFlag(current | style)
        except Exception:
            pass

    @property
    def multiselect(self):
        return 0 if (self.widget.GetWindowStyle() & wx.LC_SINGLE_SEL) else 1
    @multiselect.setter
    def multiselect(self, value):
        try:
            if not int(value):
                self.widget.SetWindowStyleFlag(
                    self.widget.GetWindowStyleFlag() | wx.LC_SINGLE_SEL)
            else:
                self.widget.SetWindowStyleFlag(
                    self.widget.GetWindowStyleFlag() & ~wx.LC_SINGLE_SEL)
        except Exception:
            pass

    @property
    def gridlines(self):
        return 1 if (self.widget.GetWindowStyle() & (wx.LC_HRULES | wx.LC_VRULES)) else 0
    @gridlines.setter
    def gridlines(self, value):
        try:
            if int(value):
                self.widget.SetWindowStyleFlag(
                    self.widget.GetWindowStyleFlag() | wx.LC_HRULES | wx.LC_VRULES)
            else:
                self.widget.SetWindowStyleFlag(
                    self.widget.GetWindowStyleFlag() & ~(wx.LC_HRULES | wx.LC_VRULES))
            self.widget.Refresh()
        except Exception:
            pass

    @property
    def checkboxes(self):
        return 1 if getattr(self, '_checkboxes', False) else 0
    @checkboxes.setter
    def checkboxes(self, value):
        self._checkboxes = bool(int(value))

    @property
    def rowselect(self):
        return 1 if getattr(self, '_rowselect', False) else 0
    @rowselect.setter
    def rowselect(self, value):
        self._rowselect = bool(int(value))
        try:
            if self._rowselect:
                self.widget.SetWindowStyleFlag(
                    self.widget.GetWindowStyleFlag() | wx.LC_HRULES)
        except Exception:
            pass

    @property
    def sorttype(self): return getattr(self, '_sorttype', 0)
    @sorttype.setter
    def sorttype(self, value): self._sorttype = int(value) if value else 0

    @property
    def sortcolumn(self): return getattr(self, '_sortcolumn', 0)
    @sortcolumn.setter
    def sortcolumn(self, value): self._sortcolumn = int(value) if value else 0

    @property
    def columns(self): return self._columns
    @columns.setter
    def columns(self, values):
        self._columns = [str(v) for v in values]
        for name in self._columns:
            self.addcolumn(name)

    @property
    def smallimages(self): return getattr(self, '_smallimages', None)
    @smallimages.setter
    def smallimages(self, value): self._smallimages = value

    @property
    def largeimages(self): return getattr(self, '_largeimages', None)
    @largeimages.setter
    def largeimages(self, value): self._largeimages = value

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self.bind_event('onchange', value)

    @property
    def oncolumnclick(self): return self._events.get('oncolumnclick')
    @oncolumnclick.setter
    def oncolumnclick(self, value):
        self.bind_event('oncolumnclick', value)

    @property
    def onitemcheck(self): return self._events.get('onitemcheck')
    @onitemcheck.setter
    def onitemcheck(self, value):
        self.bind_event('onitemcheck', value)

    def addcolumn(self, text, width=100):
        idx = self.widget.GetColumnCount()
        self.widget.InsertColumn(idx, str(text), width=int(width))

    def additem(self, text, *subitems):
        idx = self.widget.InsertItem(self.widget.GetItemCount(), str(text))
        for i, sub in enumerate(subitems):
            self.widget.SetItem(idx, i + 1, str(sub))
        self._items.append((text, subitems))
        return idx

    def additems(self, *items):
        for it in items:
            self.additem(it)

    def deleteitem(self, index):
        idx = int(index)
        if 0 <= idx < self.widget.GetItemCount():
            self.widget.DeleteItem(idx)

    def itemcheck(self, index, checked=1):
        pass  # requires wx.LC_SORT? no native checkbox; kept for API compat

    def subitem(self, index, sub, text):
        self.widget.SetItem(int(index), int(sub), str(text))

    def clear(self):
        self.widget.DeleteAllItems()
        self._items = []

    @property
    def itemcount(self): return self.widget.GetItemCount()

    @property
    def itemindex(self): return self.widget.GetFirstSelected()
    @itemindex.setter
    def itemindex(self, val):
        self.widget.Select(int(val))


class POpenDialog(PObject):
    def __init__(self):
        super().__init__()
        self._filename = ""
        self.filter = ""
        self.initialdir = ""
        self.title = "Open"
        self.filterindex = 0
        self.defaultext = ""

    @property
    def filename(self): return self._filename
    @filename.setter
    def filename(self, value):
        self._filename = str(value) if value else ""

    @property
    def execute(self):
        get_app()
        dlg = wx.FileDialog(get_root(), message=self.title or "Open",
                            defaultDir=self.initialdir or "",
                            wildcard=self.filter or "*.*",
                            style=wx.FD_OPEN | wx.FD_FILE_MUST_EXIST)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                self._filename = dlg.GetPath()
        finally:
            dlg.Destroy()
        return 1 if self._filename else 0

    @execute.setter
    def execute(self, val): pass


class PSaveDialog(PObject):
    def __init__(self):
        super().__init__()
        self._filename = ""
        self.filter = ""
        self.initialdir = ""
        self.title = "Save"
        self.filterindex = 0
        self.defaultext = ""

    @property
    def filename(self): return self._filename
    @filename.setter
    def filename(self, value):
        self._filename = str(value) if value else ""

    @property
    def execute(self):
        get_app()
        dlg = wx.FileDialog(get_root(), message=self.title or "Save",
                            defaultDir=self.initialdir or "",
                            wildcard=self.filter or "*.*",
                            style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT)
        try:
            if dlg.ShowModal() == wx.ID_OK:
                self._filename = dlg.GetPath()
        finally:
            dlg.Destroy()
        return 1 if self._filename else 0

    @execute.setter
    def execute(self, val): pass


class PFileDialog(PObject):
    def __init__(self, parent=None):
        super().__init__()
        self.filename = ""
        self.initialdir = ""
        self.filter = "All Files|*.*"
        self.filterindex = 0
        self.defaultext = ""
        self.title = ""
        self.multiselect = False
        self.mode = 0  # 0=Open, 1=Save
        self.files = []

    @property
    def execute(self):
        get_app()
        if int(self.mode) == 0:
            style = wx.FD_OPEN
            if self.multiselect:
                style |= wx.FD_MULTIPLE
            dlg = wx.FileDialog(get_root(), message=self.title or "Open",
                                defaultDir=self.initialdir or "",
                                wildcard=self.filter or "*.*", style=style)
            try:
                if dlg.ShowModal() == wx.ID_OK:
                    if self.multiselect:
                        paths = dlg.GetPaths()
                        self.files = [os.path.dirname(paths[0])] + list(paths)
                        self.filename = paths[0]
                    else:
                        self.filename = dlg.GetPath()
                    return 1
            finally:
                dlg.Destroy()
        elif int(self.mode) == 1:
            dlg = wx.FileDialog(get_root(), message=self.title or "Save",
                                defaultDir=self.initialdir or "",
                                wildcard=self.filter or "*.*",
                                style=wx.FD_SAVE | wx.FD_OVERWRITE_PROMPT)
            try:
                if dlg.ShowModal() == wx.ID_OK:
                    self.filename = dlg.GetPath()
                    return 1
            finally:
                dlg.Destroy()
        return 0

    @execute.setter
    def execute(self, val): pass

    @property
    def selcount(self): return len(self.files) - 1 if self.files else 0

    @property
    def filetitle(self):
        return os.path.basename(self.filename) if self.filename else ""


class PFileStream(PObject):
    def __init__(self):
        super().__init__()
        self.file = None

    def open(self, filename, mode):
        m = 'w' if int(mode) in (1, 65535) else 'r'
        self.file = open(str(filename), m)
        return 1

    @property
    def position(self):
        return self.file.tell() if self.file else 0
    @position.setter
    def position(self, val):
        if self.file:
            self.file.seek(int(val))

    @property
    def size(self):
        if self.file is None:
            return 0
        pos = self.file.tell()
        self.file.seek(0, 2)
        size = self.file.tell()
        self.file.seek(pos)
        return size

    def read(self, count=-1):
        if self.file:
            return self.file.read(int(count)) if count >= 0 else self.file.read()
        return ""

    def write(self, data):
        if self.file:
            self.file.write(str(data))
            return 1
        return 0

    def readnum(self):
        if not self.file:
            return 0
        start = self.file.tell()
        data = self.file.read()
        stripped = data.lstrip()
        offset = len(data) - len(stripped)
        token = stripped.split()[0] if stripped.split() else '0'
        self.file.seek(start + offset + len(token))
        try:
            return int(token)
        except ValueError:
            try:
                return float(token)
            except ValueError:
                return 0

    def writenum(self, value):
        if self.file:
            self.file.write(str(value) + ' ')
            return 1
        return 0

    def seek(self, position):
        if self.file:
            self.file.seek(int(position))
            return 1
        return 0

    def writeline(self, text):
        if self.file:
            self.file.write(str(text) + '\n')

    def readline(self):
        if self.file:
            return self.file.readline().strip()
        return ""

    def eof(self):
        if self.file:
            pos = self.file.tell()
            char = self.file.read(1)
            if not char: return 1
            self.file.seek(pos)
            return 0
        return 1

    def close(self):
        if self.file:
            self.file.close()
            self.file = None


class PLine(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.StaticLine(p, style=wx.LI_HORIZONTAL)
        self._place_widget()
        self._bind_standard_events()

    @property
    def x1(self): return self.left
    @x1.setter
    def x1(self, value): self.left = value

    @property
    def y1(self): return self.top
    @y1.setter
    def y1(self, value): self.top = value

    @property
    def x2(self): return self.left + self.width
    @x2.setter
    def x2(self, value):
        if int(value) >= self.left:
            self.width = int(value) - self.left

    @property
    def y2(self): return self.top + self.height
    @y2.setter
    def y2(self, value):
        if int(value) >= self.top:
            self.height = int(value) - self.top


class PIcon(PObject):
    """RapidP PIcon — icon resource loaded from a file."""

    def __init__(self):
        super().__init__()
        self._icon = None
        self._filename = ''

    @property
    def filename(self): return self._filename
    @filename.setter
    def filename(self, value):
        self.loadfromfile(value)

    @property
    def handle(self):
        return self._icon

    def loadfromfile(self, filename):
        self._filename = str(filename) if filename else ''
        try:
            icon = wx.Icon(self._filename)
            self._icon = icon if icon.IsOk() else None
        except Exception:
            self._icon = None
        return 1 if self._icon is not None else 0


class PImageList(PObject):
    """RapidP PImageList — simple collection of image file paths/bitmasks."""

    def __init__(self, width=16, height=16):
        super().__init__()
        self._width = int(width)
        self._height = int(height)
        self._images = []

    @property
    def width(self): return self._width
    @width.setter
    def width(self, value): self._width = int(value)

    @property
    def height(self): return self._height
    @height.setter
    def height(self, value): self._height = int(value)

    @property
    def count(self): return len(self._images)

    def addimage(self, image):
        self._images.append(image)
        return len(self._images) - 1

    def addimages(self, *images):
        for image in images:
            self.addimage(image)

    def clear(self):
        self._images.clear()


class PHTML(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        if _wx_html is not None:
            self.widget = _wx_html.HtmlWindow(p)
            self.widget.SetPage("<h1>PHTML</h1>")
        else:
            self.widget = wx.TextCtrl(p, value="wx.html not available",
                                      style=wx.TE_MULTILINE | wx.TE_READONLY)
        self._place_widget()
        self._bind_standard_events()

    def loadfromstring(self, html_str):
        if _wx_html is not None and isinstance(self.widget, _wx_html.HtmlWindow):
            self.widget.SetPage(str(html_str))


class Pmidi(PObject):
    def __init__(self):
        super().__init__()
        self._filename = ""
        try:
            import pygame
            pygame.mixer.init()
        except Exception:
            pass

    @property
    def filename(self): return self._filename
    @filename.setter
    def filename(self, val):
        self._filename = str(val)

    def play(self):
        try:
            import pygame
            pygame.mixer.music.load(self._filename)
            pygame.mixer.music.play()
        except Exception:
            pass

    def stop(self):
        try:
            import pygame
            pygame.mixer.music.stop()
        except Exception:
            pass


class PStatusBar(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.StatusBar(p)
        if isinstance(p, wx.Frame):
            p.SetStatusBar(self.widget)

    @property
    def left(self): return 0
    @left.setter
    def left(self, val): pass
    @property
    def top(self): return 0
    @top.setter
    def top(self, val): pass
    @property
    def width(self): return 0
    @width.setter
    def width(self, val): pass
    @property
    def height(self): return 0
    @height.setter
    def height(self, val): pass

    @property
    def simpletext(self): return self.widget.GetStatusText()
    @simpletext.setter
    def simpletext(self, val):
        self.widget.SetStatusText(str(val))

    # ── multi-panel support ───────────────────────────────────────────
    @property
    def simplepanel(self):
        return 1 if self.widget.GetFieldsCount() <= 1 else 0
    @simplepanel.setter
    def simplepanel(self, value):
        if int(value):
            self.widget.SetFieldsCount(1)

    @property
    def panelcount(self): return self.widget.GetFieldsCount()

    @property
    def panels(self):
        return [self.widget.GetStatusText(i)
                for i in range(self.widget.GetFieldsCount())]
    @panels.setter
    def panels(self, values):
        values = [str(v) for v in values]
        self.widget.SetFieldsCount(len(values))
        for i, v in enumerate(values):
            self.widget.SetStatusText(v, i)

    def addpanel(self, text='', width=0):
        count = self.widget.GetFieldsCount() + 1
        self.widget.SetFieldsCount(count)
        idx = count - 1
        if width:
            try:
                widths = self.widget.GetStatusWidths() if hasattr(self.widget, 'GetStatusWidths') else None
            except Exception:
                widths = None
            self.widget.SetStatusWidths([-1] * idx + [int(width)] if idx else [int(width)])
        self.widget.SetStatusText(str(text), idx)
        return idx


class PColorDialog(PObject):
    """RapidP-style color picker backed by wx.ColourDialog."""

    def __init__(self):
        super().__init__()
        self._color = 0
        self._hex = ''

    @property
    def color(self): return self._color
    @color.setter
    def color(self, val): self._color = int(val) if val else 0

    def execute(self):
        get_app()
        data = wx.ColourData()
        initial = _to_wx_colour(self._color)
        if initial is not None:
            data.SetColour(initial)
        dlg = wx.ColourDialog(get_root(), data)
        dlg.SetTitle('Choose Color')
        try:
            if dlg.ShowModal() == wx.ID_OK:
                c = dlg.GetColourData().GetColour()
                self._hex = c.GetAsString(wx.C2S_HTML_SYNTAX)
                self._color = int(c.Red()) | (int(c.Green()) << 8) | (int(c.Blue()) << 16)
                return True
        finally:
            dlg.Destroy()
        return False


class PFontDialog(PObject):
    """Font selection dialog backed by wx.FontDialog."""

    def __init__(self):
        super().__init__()
        self._fontname = ''
        self._fontsize = 9
        self._result = False

    @property
    def fontname(self): return self._fontname
    @fontname.setter
    def fontname(self, val): self._fontname = str(val)

    @property
    def fontsize(self): return self._fontsize
    @fontsize.setter
    def fontsize(self, val): self._fontsize = int(val) if val else 9

    @property
    def fontcolor(self):
        return getattr(self, '_fontcolor', 0)
    @fontcolor.setter
    def fontcolor(self, val):
        self._fontcolor = int(val) if val else 0

    @property
    def fontstyle(self):
        return getattr(self, '_fontstyle', 0)
    @fontstyle.setter
    def fontstyle(self, val):
        self._fontstyle = int(val) if val else 0

    def execute(self):
        get_app()
        initial = wx.Font(max(1, self._fontsize), wx.FONTFAMILY_DEFAULT,
                          wx.FONTSTYLE_NORMAL, wx.FONTWEIGHT_NORMAL,
                          False, self._fontname or _DEFAULT_FONT_FAMILY)
        data = wx.FontData()
        data.SetInitialFont(initial)
        dlg = wx.FontDialog(get_root(), data)
        dlg.SetTitle('Choose Font')
        try:
            if dlg.ShowModal() == wx.ID_OK:
                font = dlg.GetFontData().GetChosenFont()
                self._fontname = font.GetFaceName()
                self._fontsize = font.GetPointSize()
                self._result = True
        finally:
            dlg.Destroy()
        return self._result


class PScrollBar(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.ScrollBar(p, style=wx.SB_VERTICAL)
        self._kind = 0  # 0=vertical, 1=horizontal
        self._place_widget()
        self._bind_standard_events()
        self._bind_scroll_events()

    def _bind_scroll_events(self):
        if self.widget is None or not isinstance(self.widget, wx.EvtHandler):
            return
        for evt in (wx.EVT_SCROLL_CHANGED, wx.EVT_SCROLL_THUMBTRACK,
                    wx.EVT_SCROLL_LINEUP, wx.EVT_SCROLL_LINEDOWN,
                    wx.EVT_SCROLL_PAGEUP, wx.EVT_SCROLL_PAGEDOWN):
            self.widget.Bind(evt, lambda e: self.trigger_event('onchange'))

    @property
    def kind(self): return self._kind
    @kind.setter
    def kind(self, val):
        self._kind = int(val)
        self._rebuild()

    def _rebuild(self):
        p = self.widget.GetParent()
        self.widget.Destroy()
        style = wx.SB_HORIZONTAL if self._kind else wx.SB_VERTICAL
        self.widget = wx.ScrollBar(p, style=style)
        self._place_widget()
        self._bind_standard_events()
        self._bind_scroll_events()

    @property
    def min(self): return getattr(self, '_min', 0)
    @min.setter
    def min(self, val): self._min = int(val)

    @property
    def max(self): return getattr(self, '_max', 100)
    @max.setter
    def max(self, val):
        self._max = int(val)
        self._apply_scrollbar()

    @property
    def position(self): return self.widget.GetThumbPosition()
    @position.setter
    def position(self, val):
        self.widget.SetThumbPosition(int(val))

    @property
    def smallchange(self): return getattr(self, '_smallchange', 1)
    @smallchange.setter
    def smallchange(self, val): self._smallchange = int(val)

    @property
    def largechange(self): return getattr(self, '_largechange', 10)
    @largechange.setter
    def largechange(self, val): self._largechange = int(val)

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self.bind_event('onchange', value)

    def _apply_scrollbar(self):
        self.widget.SetScrollbar(self.widget.GetThumbPosition(),
                                 max(1, self._largechange),
                                 max(1, self._max), max(1, self._largechange))


class PTreeView(PWidget):
    """RapidP PTreeView — wraps wx.TreeCtrl with a hidden root so multiple
    top-level items are possible, matching the Tk behavior."""

    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        frame = wx.Panel(p)
        self._tree = wx.TreeCtrl(frame, style=wx.TR_HAS_BUTTONS | wx.TR_HIDE_ROOT)
        self.widget = frame
        self._root = self._tree.AddRoot('(hidden)')
        self._items = {}
        self._item_count = 0
        self._place_widget()
        self._bind_widget_events(self._tree)
        self._bind_standard_events()

    def additem(self, text, parent_key=''):
        self._item_count += 1
        key = self._item_count
        parent_id = self._items.get(int(parent_key) if parent_key != '' else 0, self._root)
        iid = self._tree.AppendItem(parent_id, str(text))
        self._items[key] = iid
        return self._item_count

    def addchild(self, parent_index, text):
        return self.additem(text, parent_index)

    def clear(self):
        self._tree.DeleteChildren(self._root)
        self._items.clear()
        self._item_count = 0

    def expandall(self):
        self._tree.ExpandAllChildren(self._root)

    def collapseall(self):
        self._tree.CollapseAllChildren(self._root)

    @property
    def itemcount(self):
        return self._item_count

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self.bind_event('onchange', value)
        self._tree.Bind(wx.EVT_TREE_SEL_CHANGED,
                        lambda e: self.trigger_event('onchange'))

    @property
    def oncollapsed(self): return self._events.get('oncollapsed')
    @oncollapsed.setter
    def oncollapsed(self, value):
        self.bind_event('oncollapsed', value)
        self._tree.Bind(wx.EVT_TREE_ITEM_COLLAPSED,
                        lambda e: self.trigger_event('oncollapsed'))

    @property
    def onexpanded(self): return self._events.get('onexpanded')
    @onexpanded.setter
    def onexpanded(self, value):
        self.bind_event('onexpanded', value)
        self._tree.Bind(wx.EVT_TREE_ITEM_EXPANDED,
                        lambda e: self.trigger_event('onexpanded'))


class PImage(PWidget):
    """RapidP PImage — image display widget backed by PIL + wx.Panel."""

    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.Panel(p)
        self.widget.SetBackgroundColour(wx.WHITE)
        try:
            self.widget.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        except Exception:
            pass
        self._bitmap = None
        self._pil_image = None
        self._autosize = 0
        self._stretch = 0
        self.widget.Bind(wx.EVT_PAINT, self._on_paint)
        self._place_widget()
        self._bind_standard_events()

    def _on_paint(self, event):
        dc = wx.AutoBufferedPaintDC(self.widget)
        dc.SetBackground(wx.Brush(self.widget.GetBackgroundColour()))
        dc.Clear()
        if self._bitmap is not None:
            dc.DrawBitmap(self._bitmap, 0, 0, True)

    def _update_bitmap(self):
        if self._pil_image is not None:
            try:
                self._bitmap = _pil_to_bitmap(self._pil_image)
            except Exception:
                self._bitmap = None
        self.widget.Refresh()

    def loadfromfile(self, filename):
        filename = str(filename)
        if _PILImage is None:
            return
        try:
            self._pil_image = _PILImage.open(filename).convert('RGB')
            if self._stretch:
                self._pil_image = self._pil_image.resize(
                    (int(self.width), int(self.height)), _PILImage.LANCZOS)
            elif self._autosize:
                self._width = self._pil_image.width
                self._height = self._pil_image.height
                self._place_widget()
            self._update_bitmap()
        except Exception:
            self._pil_image = None

    def savetofile(self, filename):
        if self._pil_image:
            try:
                self._pil_image.save(str(filename))
            except Exception:
                pass

    @property
    def autosize(self): return self._autosize
    @autosize.setter
    def autosize(self, val): self._autosize = int(val)

    @property
    def stretch(self): return self._stretch
    @stretch.setter
    def stretch(self, val): self._stretch = int(val)

    def cls(self):
        if _PILImage is not None:
            self._pil_image = _PILImage.new('RGB', (max(1, self._width), max(1, self._height)),
                                            (255, 255, 255))
            self._update_bitmap()

    def pset(self, x, y, color=0):
        self._draw_pil('point', x, y, color)

    def line(self, x1, y1, x2, y2, color=0):
        self._draw_pil('line', x1, y1, x2, y2, color)

    def circle(self, x, y, radius, color=0):
        self._draw_pil('circle', x, y, radius, color)

    def textout(self, x, y, text, color=0):
        self._draw_pil('text', x, y, text, color)

    def fillrect(self, x1, y1, x2, y2, color=0):
        self._draw_pil('rect', x1, y1, x2, y2, color)

    def _pil_color(self, color):
        if isinstance(color, int):
            return (color & 0xFF, (color >> 8) & 0xFF, (color >> 16) & 0xFF)
        if isinstance(color, str) and color.startswith('#'):
            return color
        return (0, 0, 0)

    def _ensure_pil(self):
        if self._pil_image is None and _PILImage is not None:
            self._pil_image = _PILImage.new('RGB', (max(1, self._width), max(1, self._height)),
                                            (255, 255, 255))
        return self._pil_image

    def _draw_pil(self, kind, *args):
        if _PILDraw is None:
            return
        img = self._ensure_pil()
        if img is None:
            return
        draw = _PILDraw.Draw(img)
        try:
            if kind == 'point':
                x, y, color = args
                draw.point((int(x), int(y)), fill=self._pil_color(color))
            elif kind == 'line':
                x1, y1, x2, y2, color = args
                draw.line((int(x1), int(y1), int(x2), int(y2)), fill=self._pil_color(color))
            elif kind == 'circle':
                x, y, radius, color = args
                r = int(radius)
                draw.ellipse((int(x) - r, int(y) - r, int(x) + r, int(y) + r),
                             outline=self._pil_color(color))
            elif kind == 'text':
                x, y, text, color = args
                draw.text((int(x), int(y)), str(text), fill=self._pil_color(color))
            elif kind == 'rect':
                x1, y1, x2, y2, color = args
                draw.rectangle((int(x1), int(y1), int(x2), int(y2)),
                               fill=self._pil_color(color))
        except Exception:
            pass
        self._update_bitmap()

    @property
    def image(self):
        return self._pil_image

    @image.setter
    def image(self, value):
        if isinstance(value, str) and value:
            self.loadfromfile(value)

    def loadfromplot(self, pmatplotlib):
        """Load image from a PMatPlotLib plot buffer."""
        if _PILImage is None:
            return
        try:
            buf = pmatplotlib.saveto_buffer()
            self._pil_image = _PILImage.open(buf).convert('RGB')
            if self._stretch:
                self._pil_image = self._pil_image.resize(
                    (int(self.width), int(self.height)), _PILImage.LANCZOS)
            elif self._autosize:
                self._width = self._pil_image.width
                self._height = self._pil_image.height
                self._place_widget()
            self._update_bitmap()
        except Exception:
            pass

    @property
    def bmpwidth(self):
        if self._pil_image:
            return self._pil_image.width
        return 0

    @property
    def bmpheight(self):
        if self._pil_image:
            return self._pil_image.height
        return 0


class PSplitter(PWidget):
    """RapidP PSplitter — wraps wx.SplitterWindow."""

    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self._orientation = 'horizontal'
        self.widget = wx.SplitterWindow(p, style=wx.SP_3D)
        self.widget.SetMinimumPaneSize(20)
        self._control1 = None
        self._control2 = None
        self._place_widget()
        self._bind_standard_events()

    @property
    def orientation(self): return 0 if self._orientation == 'horizontal' else 1
    @orientation.setter
    def orientation(self, val):
        self._orientation = 'vertical' if int(val) else 'horizontal'
        self._try_split()

    def _try_split(self):
        if self._control1 is None or self._control2 is None:
            return
        w1 = getattr(self._control1, 'widget', self._control1)
        w2 = getattr(self._control2, 'widget', self._control2)
        try:
            if self._orientation == 'horizontal':
                self.widget.SplitVertically(w1, w2)
            else:
                self.widget.SplitHorizontally(w1, w2)
        except Exception:
            pass

    @property
    def control1(self): return self._control1
    @control1.setter
    def control1(self, widget):
        self._control1 = widget
        self._try_split()

    @property
    def control2(self): return self._control2
    @control2.setter
    def control2(self, widget):
        self._control2 = widget
        self._try_split()


class PTrackBar(PWidget):
    """RapidP PTrackBar — wraps wx.Slider."""

    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self._min = 0
        self._max = 100
        self._orientation = 'horizontal'
        self.widget = wx.Slider(p, value=0, minValue=0, maxValue=100,
                                style=wx.SL_HORIZONTAL)
        self.widget.Bind(wx.EVT_SLIDER, lambda e: self.trigger_event('onchange'))
        self._place_widget()
        self._bind_standard_events()

    @property
    def position(self): return self.widget.GetValue()
    @position.setter
    def position(self, val): self.widget.SetValue(int(val))

    @property
    def min(self): return self._min
    @min.setter
    def min(self, val):
        self._min = int(val)
        self._rebuild()

    @property
    def max(self): return self._max
    @max.setter
    def max(self, val):
        self._max = int(val)
        self._rebuild()

    @property
    def orientation(self): return 0 if self._orientation == 'horizontal' else 1
    @orientation.setter
    def orientation(self, val):
        self._orientation = 'vertical' if int(val) else 'horizontal'
        self._rebuild()

    @property
    def tickfrequency(self):
        return getattr(self, '_tickfrequency', 1)
    @tickfrequency.setter
    def tickfrequency(self, value):
        self._tickfrequency = int(value) if value else 1
        try:
            self.widget.SetTickFrequency(self._tickfrequency)
        except Exception:
            pass

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self.bind_event('onchange', value)

    def _rebuild(self):
        p = self.widget.GetParent()
        old_pos = self.widget.GetValue()
        style = wx.SL_VERTICAL if self._orientation == 'vertical' else wx.SL_HORIZONTAL
        self.widget.Destroy()
        self.widget = wx.Slider(p, value=old_pos, minValue=self._min, maxValue=self._max,
                                style=style)
        self.widget.Bind(wx.EVT_SLIDER, lambda e: self.trigger_event('onchange'))
        self._place_widget()
        self._bind_standard_events()


class PScrollBox(PWidget):
    """RapidP PScrollBox — scrollable container using wx.ScrolledWindow."""

    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self.widget = wx.ScrolledWindow(p)
        self.widget.SetScrollRate(8, 8)
        self._place_widget()
        self._bind_standard_events()


class PPopupMenu(PObject):
    """RapidP PPopupMenu — wraps wx.Menu."""

    def __init__(self, parent=None):
        super().__init__()
        self._win = getattr(parent, 'widget', parent) if parent else get_root()
        self.widget = wx.Menu()
        self._items = []

    def additem(self, label, callback=None):
        if str(label) == '-':
            self.widget.AppendSeparator()
        else:
            item = self.widget.Append(-1, str(label))
            if callback is not None:
                self.widget.Bind(wx.EVT_MENU, lambda e: callback(), item)
        self._items.append(label)

    def additems(self, *labels):
        for label in labels:
            self.additem(label)

    def popup(self, x=None, y=None):
        try:
            win = self._win if isinstance(self._win, wx.Window) else get_root()
            if x is None:
                x, y = wx.GetMousePosition()
            pos = win.ScreenToClient(wx.Point(int(x), int(y)))
            win.PopupMenu(self.widget, pos)
        except Exception:
            pass

    def clear(self):
        self.widget = wx.Menu()
        self._items.clear()


class PIni(PObject):
    """RapidP PIni — INI file reader/writer using configparser."""

    def __init__(self, parent=None):
        super().__init__()
        import configparser
        self._parser = configparser.ConfigParser()
        self._filename = ''
        self._section = 'DEFAULT'

    @property
    def filename(self): return self._filename
    @filename.setter
    def filename(self, val):
        self._filename = str(val)
        if os.path.isfile(self._filename):
            self._parser.read(self._filename)

    @property
    def section(self): return self._section
    @section.setter
    def section(self, val): self._section = str(val)

    def readstring(self, key, default=''):
        try:
            return self._parser.get(self._section, str(key))
        except Exception:
            return str(default)

    def writestring(self, key, value):
        if not self._parser.has_section(self._section) and self._section != 'DEFAULT':
            self._parser.add_section(self._section)
        self._parser.set(self._section, str(key), str(value))
        if self._filename:
            with open(self._filename, 'w') as f:
                self._parser.write(f)

    def readinteger(self, key, default=0):
        try:
            return int(self._parser.get(self._section, str(key)))
        except Exception:
            return int(default)

    def writeinteger(self, key, value):
        self.writestring(key, str(int(value)))

    def deletesection(self, section=None):
        section = section or self._section
        self._parser.remove_section(str(section))
        if self._filename:
            with open(self._filename, 'w') as f:
                self._parser.write(f)

    def deletekey(self, key, section=None):
        section = section or self._section
        self._parser.remove_option(str(section), str(key))
        if self._filename:
            with open(self._filename, 'w') as f:
                self._parser.write(f)


class PMemoryStream(PObject):
    """RapidP PMemoryStream — wraps io.BytesIO."""

    def __init__(self, parent=None):
        super().__init__()
        import io
        self._stream = io.BytesIO()

    @property
    def position(self): return self._stream.tell()
    @position.setter
    def position(self, val): self._stream.seek(int(val))

    @property
    def size(self): return len(self._stream.getvalue())

    def write(self, data):
        if isinstance(data, str):
            self._stream.write(data.encode('latin-1'))
        else:
            self._stream.write(bytes(data))

    def read(self, count=-1):
        if count < 0:
            return self._stream.read().decode('latin-1', errors='replace')
        return self._stream.read(int(count)).decode('latin-1', errors='replace')

    def readbyte(self):
        b = self._stream.read(1)
        return b[0] if b else 0

    def writebyte(self, val):
        self._stream.write(bytes([int(val) & 0xFF]))

    def savetofile(self, filename):
        with open(str(filename), 'wb') as f:
            f.write(self._stream.getvalue())

    def loadfromfile(self, filename):
        import io
        with open(str(filename), 'rb') as f:
            self._stream = io.BytesIO(f.read())

    def clear(self):
        import io
        self._stream = io.BytesIO()

    def copyto(self, dest_stream):
        if hasattr(dest_stream, '_stream'):
            dest_stream._stream.write(self._stream.getvalue())


class PStringList(PObject):
    """RapidP PStringList — list of strings with helper methods."""

    def __init__(self, parent=None):
        super().__init__()
        self._items = []

    @property
    def count(self): return len(self._items)

    @property
    def text(self):
        return '\n'.join(self._items)
    @text.setter
    def text(self, val):
        self._items = str(val).split('\n')

    def add(self, item):
        self._items.append(str(item))

    def delete(self, index):
        index = int(index)
        if 0 <= index < len(self._items):
            del self._items[index]

    def clear(self):
        self._items.clear()

    def sort(self):
        self._items.sort()

    def indexof(self, item):
        try:
            return self._items.index(str(item))
        except ValueError:
            return -1

    def insert(self, index, item):
        self._items.insert(int(index), str(item))

    def exchange(self, i, j):
        i, j = int(i), int(j)
        self._items[i], self._items[j] = self._items[j], self._items[i]

    def loadfromfile(self, filename):
        with open(str(filename), 'r', encoding='latin-1') as f:
            self._items = f.read().splitlines()

    def savetofile(self, filename):
        with open(str(filename), 'w', encoding='latin-1') as f:
            f.write('\n'.join(self._items))

    def item(self, index):
        index = int(index)
        if 0 <= index < len(self._items):
            return self._items[index]
        return ''

    def setitem(self, index, value):
        index = int(index)
        if 0 <= index < len(self._items):
            self._items[index] = str(value)


class PPrinter(PObject):
    """RapidP PPrinter — basic printing support."""

    def __init__(self, parent=None):
        super().__init__()
        self._lines = []
        self._current_page = []
        self._pages = []

    def begindoc(self):
        self._lines = []
        self._current_page = []
        self._pages = []

    def enddoc(self):
        if self._current_page:
            self._pages.append(self._current_page)
        try:
            import tempfile
            with tempfile.NamedTemporaryFile(suffix='.txt', delete=False, mode='w') as f:
                for page in self._pages:
                    for line in page:
                        f.write(line + '\n')
                    f.write('\f')  # form feed
                tmp_path = f.name
            import platform
            if platform.system() == 'Windows':
                os.startfile(tmp_path, 'print')
            else:
                os.system(f'lpr "{tmp_path}"')
        except Exception:
            pass

    def newpage(self):
        self._pages.append(self._current_page)
        self._current_page = []

    def textout(self, x, y, text):
        self._current_page.append(str(text))

    def printline(self, text):
        self._current_page.append(str(text))


class PRichEdit(PWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self._readonly = False
        self.widget = wx.TextCtrl(p, value='', style=wx.TE_MULTILINE)
        self._place_widget()
        self._bind_standard_events()
        self.widget.Bind(wx.EVT_TEXT, lambda e: self.trigger_event('onchange'))

    @property
    def text(self): return self.widget.GetValue()
    @text.setter
    def text(self, val):
        self.widget.SetValue(str(val))

    @property
    def readonly(self): return 1 if self._readonly else 0
    @readonly.setter
    def readonly(self, value):
        self._readonly = bool(int(value))
        self.widget.SetEditable(not self._readonly)

    @property
    def wordwrap(self): return 1 if (self.widget.GetWindowStyle() & wx.TE_WORDWRAP) else 0
    @wordwrap.setter
    def wordwrap(self, value):
        if int(value):
            self.widget.SetWindowStyleFlag(self.widget.GetWindowStyle() | wx.TE_WORDWRAP)
        else:
            self.widget.SetWindowStyleFlag(self.widget.GetWindowStyle() & ~wx.TE_WORDWRAP)

    @property
    def line(self): return self.widget.GetCurrentLine() + 1
    @property
    def linecount(self): return self.widget.GetNumberOfLines()

    @property
    def selstart(self): return self.widget.GetInsertionPoint()
    @selstart.setter
    def selstart(self, value):
        length = self.sellength
        self.widget.SetSelection(int(value), int(value) + int(length))

    @property
    def sellength(self):
        a, b = self.widget.GetSelection()
        return b - a
    @sellength.setter
    def sellength(self, value):
        start = self.selstart
        self.widget.SetSelection(int(start), int(start) + int(value))

    @property
    def seltext(self): return self.widget.GetStringSelection()

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self.bind_event('onchange', value)

    @property
    def scrollbars(self):
        return getattr(self, '_scrollbars', 2)
    @scrollbars.setter
    def scrollbars(self, value):
        self._scrollbars = int(value) if value else 0
        try:
            style = self.widget.GetWindowStyleFlag()
            style &= ~(wx.HSCROLL | wx.VSCROLL)
            ss = self._scrollbars
            if ss in (2, 'ssboth'):
                style |= wx.HSCROLL | wx.VSCROLL
            elif ss in (1, 'ssvertical'):
                style |= wx.VSCROLL
            elif ss in (3, 'sshorizontal'):
                style |= wx.HSCROLL
            self.widget.SetWindowStyleFlag(style)
        except Exception:
            pass

    @property
    def borderstyle(self):
        return getattr(self, '_borderstyle', 1)
    @borderstyle.setter
    def borderstyle(self, value):
        self._borderstyle = value
        try:
            key = value.lower() if isinstance(value, str) else value
            border = wx.BORDER_NONE if key in (0, 'bsnone', '0') else \
                wx.BORDER_SIMPLE if key in (1, 'bssingle', '1') else \
                wx.BORDER_SUNKEN
            self.widget.SetWindowStyleFlag(
                (self.widget.GetWindowStyleFlag() & ~wx.BORDER_MASK) | border)
        except Exception:
            pass

    def clear(self):
        self.widget.Clear()

    def selectall(self):
        self.widget.SelectAll()

    def copytoclipboard(self):
        self.widget.Copy()

    def cuttoclipboard(self):
        self.widget.Cut()

    def pastefromclipboard(self):
        self.widget.Paste()

    def undo(self):
        if self.widget.CanUndo():
            self.widget.Undo()

    def addstrings(self, *lines):
        for line in lines:
            self.widget.AppendText(str(line) + '\n')

    def loadfromfile(self, filename):
        try:
            with open(str(filename), 'r', encoding='utf-8', errors='replace') as f:
                self.text = f.read()
        except Exception:
            pass

    def savetofile(self, filename):
        try:
            with open(str(filename), 'w', encoding='utf-8') as f:
                f.write(self.text)
        except Exception:
            pass


class PStringGrid(PWidget):
    """RapidP PStringGrid — spreadsheet-style grid backed by wx.grid.Grid.

    The row data model (_data, list of rows) mirrors the Tk backend so the
    runtime API (cell, setcell, addrow, ...) behaves identically.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        p = self._parent_window()
        self._data = []  # list of lists
        self._cols = 2
        self._col_widths = [100, 150]
        self._row_height = 22
        self._selected_row = -1
        self._selected_col = -1
        self._edit_row = -1
        self._edit_col = -1
        self._editorenabled = True
        self._suggestions = []  # For event grid: list of existing SUB names
        self.widget = _wx_grid.Grid(p) if _wx_grid is not None else wx.Panel(p)
        if _wx_grid is not None:
            self._create_grid()
        self._place_widget()
        self._bind_standard_events()

    def _create_grid(self):
        self.widget.CreateGrid(max(1, len(self._data)), max(1, self._cols))
        self._sync_grid()
        self.widget.Bind(_wx_grid.EVT_GRID_CELL_LEFT_CLICK, self._on_click)
        self.widget.Bind(_wx_grid.EVT_GRID_CELL_LEFT_DCLICK, self._on_dblclick)
        self.widget.Bind(_wx_grid.EVT_GRID_CELL_CHANGED, self._on_cell_changed)
        self.widget.Bind(_wx_grid.EVT_GRID_SELECT_CELL, self._on_select_cell)

    def _sync_grid(self):
        if _wx_grid is None or self.widget is None:
            return
        rows_needed = len(self._data)
        cols_needed = max(1, self._cols)
        rows = self.widget.GetNumberRows()
        cols = self.widget.GetNumberCols()
        if rows < rows_needed:
            self.widget.AppendRows(rows_needed - rows)
        elif rows > rows_needed:
            self.widget.DeleteRows(rows_needed, rows - rows_needed)
        if cols < cols_needed:
            self.widget.AppendCols(cols_needed - cols)
        elif cols > cols_needed:
            self.widget.DeleteCols(cols_needed, cols - cols_needed)
        for r, row in enumerate(self._data):
            for c in range(min(self._cols, len(row))):
                self.widget.SetCellValue(r, c, str(row[c]))
        if not self._col_widths:
            self._col_widths = [100] * self._cols
        for c in range(cols_needed):
            w = self._col_widths[c] if c < len(self._col_widths) else 100
            if self.widget.GetColSize(c) != _sx(w):
                self.widget.SetColSize(c, _sx(w))
        if self.widget.GetNumberRows():
            self.widget.SetRowSize(0, _sx(self._row_height))

    # ── data model ────────────────────────────────────────────────────
    @property
    def cols(self): return self._cols
    @cols.setter
    def cols(self, val):
        self._cols = max(1, int(val))
        self._col_widths = (self._col_widths + [100] * self._cols)[:self._cols]
        self._sync_grid()

    @property
    def rows(self): return len(self._data)

    @property
    def rowcount(self): return len(self._data)

    @property
    def colcount(self): return self._cols

    @property
    def colwidth(self): return self._col_widths[0] if self._col_widths else 100
    @colwidth.setter
    def colwidth(self, val):
        w = int(val)
        self._col_widths = [w] * self._cols
        self._sync_grid()

    @property
    def defaultcolwidth(self): return self.colwidth
    @defaultcolwidth.setter
    def defaultcolwidth(self, val): self.colwidth = val

    @property
    def defaultrowheight(self): return self._row_height
    @defaultrowheight.setter
    def defaultrowheight(self, val):
        self._row_height = int(val)
        if _wx_grid is not None:
            self.widget.SetDefaultRowSize(_sx(self._row_height))

    @property
    def rowheight(self): return self._row_height
    @rowheight.setter
    def rowheight(self, val):
        self._row_height = int(val)
        if _wx_grid is not None:
            self.widget.SetDefaultRowSize(_sx(self._row_height))

    @property
    def fixedcols(self): return self._fixedcols if hasattr(self, '_fixedcols') else 1
    @fixedcols.setter
    def fixedcols(self, val):
        self._fixedcols = int(val)
        if _wx_grid is not None:
            # The first grid column doubles as the fixed/label column
            self.widget.SetColLabelSize(_sx(self._row_height) if int(val) else 0)

    @property
    def fixedrows(self): return self._fixedrows if hasattr(self, '_fixedrows') else 1
    @fixedrows.setter
    def fixedrows(self, val):
        self._fixedrows = int(val)
        if _wx_grid is not None:
            self.widget.SetColLabelSize(_sx(self._row_height) if int(val) else 0)

    @property
    def gridlinewidth(self): return getattr(self, '_gridlinewidth', 1)
    @gridlinewidth.setter
    def gridlinewidth(self, val):
        self._gridlinewidth = int(val)
        if _wx_grid is not None:
            self.widget.EnableGridLines(bool(int(val)))

    @property
    def flat(self):
        return 1 if getattr(self, '_flat', False) else 0
    @flat.setter
    def flat(self, value):
        self._flat = bool(int(value))

    @property
    def cells(self):
        """The full grid contents as a list of rows."""
        return [list(row) for row in self._data]
    @cells.setter
    def cells(self, rows):
        self._data = [list(row)[:self._cols] for row in rows]
        self._sync_grid()

    @property
    def options(self): return getattr(self, '_options', 0)
    @options.setter
    def options(self, value):
        self._options = value  # RapidQ grid option set; stored for parity

    @property
    def scrollbars(self): return getattr(self, '_scrollbars', 2)
    @scrollbars.setter
    def scrollbars(self, value):
        self._scrollbars = int(value) if value else 0

    @property
    def borderstyle(self):
        return getattr(self, '_borderstyle', 1)
    @borderstyle.setter
    def borderstyle(self, value):
        self._borderstyle = value
        try:
            key = value.lower() if isinstance(value, str) else value
            border = wx.BORDER_NONE if key in (0, 'bsnone', '0') else \
                wx.BORDER_SIMPLE if key in (1, 'bssingle', '1') else \
                wx.BORDER_SUNKEN
            self.widget.SetWindowStyleFlag(
                (self.widget.GetWindowStyleFlag() & ~wx.BORDER_MASK) | border)
        except Exception:
            pass

    @property
    def ondrawcell(self): return self._events.get('ondrawcell')
    @ondrawcell.setter
    def ondrawcell(self, value):
        self.bind_event('ondrawcell', value)

    @property
    def editorenabled(self): return 1 if self._editorenabled else 0
    @editorenabled.setter
    def editorenabled(self, val):
        self._editorenabled = bool(int(val))
        if _wx_grid is not None:
            self.widget.EnableEditing(self._editorenabled)

    def addrow(self, *values):
        row = list(values) + [''] * (self._cols - len(values))
        self._data.append(row[:self._cols])
        self._sync_grid()

    def insertrow(self, index, *values):
        idx = max(0, int(index))
        row = list(values) + [''] * (self._cols - len(values))
        self._data.insert(idx, row[:self._cols])
        self._sync_grid()

    def deleterow(self, index):
        idx = int(index)
        if 0 <= idx < len(self._data):
            self._data.pop(idx)
            self._sync_grid()

    @property
    def row(self):
        return self._edit_row if self._edit_row >= 0 else self._selected_row
    @row.setter
    def row(self, val):
        self._selected_row = int(val)
        if _wx_grid is not None:
            self.widget.SetGridCursor(self._selected_row, max(0, self._selected_col))

    @property
    def col(self):
        return self._edit_col if self._edit_col >= 0 else self._selected_col
    @col.setter
    def col(self, val):
        self._selected_col = int(val)
        if _wx_grid is not None:
            self.widget.SetGridCursor(max(0, self._selected_row), self._selected_col)

    @property
    def selectedrow(self):
        return self._selected_row

    @property
    def rowsel(self): return self._selected_row
    @property
    def colsel(self): return self._selected_col

    @property
    def ondblclick(self): return self._events.get('ondblclick')
    @ondblclick.setter
    def ondblclick(self, value):
        self.bind_event('ondblclick', value)

    @property
    def onclick(self): return self._events.get('onclick')
    @onclick.setter
    def onclick(self, value):
        self.bind_event('onclick', value)

    @property
    def onchange(self): return self._events.get('onchange')
    @onchange.setter
    def onchange(self, value):
        self.bind_event('onchange', value)

    @property
    def onselectcell(self): return self._events.get('onselectcell')
    @onselectcell.setter
    def onselectcell(self, value):
        self.bind_event('onselectcell', value)

    @property
    def onrowselect(self): return self._events.get('onrowselect')
    @onrowselect.setter
    def onrowselect(self, value):
        self.bind_event('onrowselect', value)

    def setsuggestions(self, text):
        """Set suggestion items (comma-separated string) for event-like property editing."""
        if text:
            self._suggestions = [s.strip() for s in str(text).replace('\n', ',').split(',') if s.strip()]
        else:
            self._suggestions = []

    def clear(self):
        self._data.clear()
        self._sync_grid()

    def cell(self, row, col):
        r, c = int(row), int(col)
        if 0 <= r < len(self._data) and 0 <= c < self._cols:
            return self._data[r][c]
        return ''

    def getcell(self, row, col):
        return self.cell(row, col)

    def setcell(self, row, col, text):
        r, c = int(row), int(col)
        while len(self._data) <= r:
            self._data.append([''] * self._cols)
        if 0 <= c < self._cols:
            self._data[r][c] = str(text)
            self._sync_grid()

    def setcolwidth(self, index, width):
        idx = int(index)
        while len(self._col_widths) <= idx:
            self._col_widths.append(100)
        self._col_widths[idx] = int(width)
        self._sync_grid()

    # ── grid events ───────────────────────────────────────────────────
    def _on_select_cell(self, event):
        self._selected_row = event.GetRow()
        self._selected_col = event.GetCol()
        self.trigger_event('onselectcell')
        self.trigger_event('onrowselect')
        event.Skip()

    def _on_click(self, event):
        self._selected_row = event.GetRow()
        self._selected_col = event.GetCol()
        self.trigger_event('onclick')
        event.Skip()

    def _on_dblclick(self, event):
        self._selected_row = event.GetRow()
        self._selected_col = event.GetCol()
        self.trigger_event('ondblclick')
        event.Skip()

    def _on_cell_changed(self, event):
        r, c = event.GetRow(), event.GetCol()
        while len(self._data) <= r:
            self._data.append([''] * self._cols)
        while len(self._data[r]) <= c:
            self._data[r].append('')
        self._data[r][c] = self.widget.GetCellValue(r, c)
        self.trigger_event('onchange')
        event.Skip()


class PDesignSurface(PWidget):
    """Visual design surface for IDE — real wx widgets, design-time
    selection, drag, resize, and double-click behaviour."""

    _DEFAULT_SIZES = {
        'PBUTTON': (80, 30), 'PLABEL': (100, 20), 'PEDIT': (120, 24),
        'PCHECKBOX': (100, 24), 'PCOMBOBOX': (120, 24), 'PPANEL': (200, 150),
        'PRADIOBUTTON': (100, 24), 'PLISTBOX': (120, 100), 'PGROUPBOX': (200, 150),
        'PPROGRESSBAR': (150, 20), 'PTIMER': (32, 32), 'PRICHEDIT': (200, 120),
        'PCANVAS': (200, 150), 'PMYSQL': (32, 32), 'PSQLITE': (32, 32),
        'PTREEVIEW': (150, 150), 'PIMAGE': (100, 100), 'PTRACKBAR': (150, 25),
        'PSPLITTER': (300, 200), 'PSTRINGGRID': (200, 120), 'PSCROLLBOX': (200, 150),
    }

    _HANDLE_CURSORS = [
        wx.CURSOR_SIZENWSE, wx.CURSOR_SIZENS, wx.CURSOR_SIZENESW,
        wx.CURSOR_SIZEWE, wx.CURSOR_SIZENWSE, wx.CURSOR_SIZENS,
        wx.CURSOR_SIZENESW, wx.CURSOR_SIZEWE,
    ]

    def __init__(self, parent=None):
        super().__init__(parent)
        self._form_caption = 'Form1'

        self._toplevel = wx.Frame(None, title=self._form_caption,
                                  size=_dip((self._width, self._height)))
        self._toplevel.Bind(wx.EVT_CLOSE, self._on_wm_close)
        self._bind_dpi_changed(self._toplevel)

        self.widget = wx.Panel(self._toplevel)
        self.widget.SetBackgroundColour(wx.Colour(0xD4, 0xD0, 0xC8))
        try:
            self.widget.SetBackgroundStyle(wx.BG_STYLE_PAINT)
        except Exception:
            pass
        self.widget.Bind(wx.EVT_PAINT, self._paint_grid)
        self.widget.Bind(wx.EVT_LEFT_DOWN, self._bg_press)

        self._handles = []
        self._handle_size = 6

        self._comps = []
        self._selected = -1

        self._dragging = False
        self._resizing = -1
        self._drag_sx = 0
        self._drag_sy = 0
        self._drag_ox = 0
        self._drag_oy = 0
        self._drag_ow = 0
        self._drag_oh = 0

        self._on_select = None
        self._on_move = None
        self._on_dblclick = None
        self._on_bgclick = None

    def _on_wm_close(self, event=None):
        self._toplevel.Hide()
        self._visible = False

    def _bind_dpi_changed(self, frame):
        super()._bind_dpi_changed(frame)
        if frame is None or not hasattr(wx, 'EVT_DPI_CHANGED'):
            return

        def _dpi_changed(event):
            try:
                for c in self._comps:
                    c['widget'].SetPosition(wx.Point(_sx(c['x']), _sx(c['y'])))
                    c['widget'].SetSize(wx.Size(_sx(c['w']), _sx(c['h'])))
                if self._selected >= 0:
                    self._show_handles(self._selected)
            finally:
                event.Skip()
        frame.Bind(wx.EVT_DPI_CHANGED, _dpi_changed)

    # ── placement ─────────────────────────────────────────────────────
    def _place_widget(self):
        if self._visible:
            self._toplevel.Show()
        else:
            self._toplevel.Hide()

    @property
    def visible(self):
        return 1 if self._visible else 0
    @visible.setter
    def visible(self, value):
        self._visible = bool(int(value))
        self._place_widget()

    # ── grid ──────────────────────────────────────────────────────────
    def _paint_grid(self, event):
        dc = wx.AutoBufferedPaintDC(self.widget)
        dc.SetBackground(wx.Brush(wx.Colour(0xD4, 0xD0, 0xC8)))
        dc.Clear()
        dc.SetPen(wx.Pen(wx.Colour(0x99, 0x99, 0x99)))
        dc.SetBrush(wx.Brush(wx.Colour(0x99, 0x99, 0x99)))
        w, h = self.widget.GetClientSize()
        for x in range(0, w, 8):
            for y in range(0, h, 8):
                dc.DrawCircle(x, y, 1)

    def _draw_grid(self):
        self.widget.Refresh()

    # ── size overrides ────────────────────────────────────────────────
    @property
    def width(self): return self._width
    @width.setter
    def width(self, v):
        self._width = int(v)
        self._toplevel.SetClientSize(_dip((self._width, self._height)))
        self._draw_grid()

    @property
    def height(self): return self._height
    @height.setter
    def height(self, v):
        self._height = int(v)
        self._toplevel.SetClientSize(_dip((self._width, self._height)))
        self._draw_grid()

    # ── form caption ──────────────────────────────────────────────────
    @property
    def formcaption(self): return self._form_caption
    @formcaption.setter
    def formcaption(self, value):
        self._form_caption = str(value)
        self._toplevel.SetTitle(self._form_caption)

    def show(self):
        self._visible = True
        self._toplevel.Show()
        self._toplevel.Raise()

    def hide(self):
        self._visible = False
        self._toplevel.Hide()

    # ── callbacks (event properties) ──────────────────────────────────
    @property
    def onselect(self): return self._on_select
    @onselect.setter
    def onselect(self, v): self._on_select = v

    @property
    def onmove(self): return self._on_move
    @onmove.setter
    def onmove(self, v): self._on_move = v

    @property
    def ondblclick(self): return self._on_dblclick
    @ondblclick.setter
    def ondblclick(self, v): self._on_dblclick = v

    @property
    def onbgclick(self): return self._on_bgclick
    @onbgclick.setter
    def onbgclick(self, v): self._on_bgclick = v

    @property
    def selected(self): return self._selected

    @property
    def compcount(self): return len(self._comps)

    # ── snap helper ───────────────────────────────────────────────────
    @staticmethod
    def _snap(v):
        return round(int(v) / 8) * 8

    # ── component creation ────────────────────────────────────────────
    def addcomponent(self, comp_type, name, x, y, w, h):
        """Create a real widget on the surface. Returns the 0-based index."""
        ct = str(comp_type).upper()
        x, y, w, h = int(x), int(y), int(w), int(h)
        wid = self._make_widget(ct, str(name))
        wid.SetPosition(wx.Point(_sx(x), _sx(y)))
        wid.SetSize(wx.Size(_sx(w), _sx(h)))
        idx = len(self._comps)
        comp = {'type': ct, 'name': str(name), 'widget': wid,
                'x': x, 'y': y, 'w': w, 'h': h,
                'props': {'caption': str(name)}, 'events': {}}
        self._comps.append(comp)
        self._bind_design(wid, idx)
        self.widget.Refresh()
        return idx

    def _make_widget(self, ct, name):
        f = self.widget
        if ct == 'PBUTTON':
            return wx.Button(f, label=name)
        elif ct == 'PLABEL':
            return wx.StaticText(f, label=name)
        elif ct == 'PEDIT':
            e = wx.TextCtrl(f, value=name)
            return e
        elif ct == 'PCHECKBOX':
            return wx.CheckBox(f, label=name)
        elif ct == 'PCOMBOBOX':
            return wx.ComboBox(f, value=name)
        elif ct == 'PPANEL':
            pnl = wx.Panel(f)
            pnl.SetBackgroundColour(wx.Colour(0xD4, 0xD0, 0xC8))
            wx.StaticText(pnl, label=name, pos=_dip((2, 2)))
            return pnl
        elif ct == 'PRADIOBUTTON':
            return wx.RadioButton(f, label=name)
        elif ct == 'PLISTBOX':
            lb = wx.ListBox(f)
            lb.Append('(ListBox)')
            return lb
        elif ct == 'PGROUPBOX':
            return wx.StaticBox(f, label=name)
        elif ct == 'PPROGRESSBAR':
            g = wx.Gauge(f, range=100)
            g.SetValue(50)
            return g
        elif ct == 'PTIMER':
            lbl = wx.StaticText(f, label='\u23f1 ' + name)
            lbl.SetBackgroundColour(wx.Colour(0xFF, 0xFF, 0xCC))
            return lbl
        elif ct == 'PRICHEDIT':
            t = wx.TextCtrl(f, value=name, style=wx.TE_MULTILINE)
            return t
        elif ct == 'PCANVAS':
            c = wx.Panel(f)
            c.SetBackgroundColour(wx.WHITE)
            return c
        elif ct == 'PMYSQL':
            lbl = wx.StaticText(f, label='\U0001F5C4 MySQL\n' + name)
            lbl.SetBackgroundColour(wx.Colour(0xE8, 0xE8, 0xFF))
            return lbl
        elif ct == 'PSQLITE':
            lbl = wx.StaticText(f, label='\U0001F5C4 SQLite\n' + name)
            lbl.SetBackgroundColour(wx.Colour(0xE8, 0xFF, 0xE8))
            return lbl
        elif ct == 'PTREEVIEW':
            tv = wx.TreeCtrl(f, style=wx.TR_HAS_BUTTONS | wx.TR_HIDE_ROOT)
            root = tv.AddRoot('(hidden)')
            tv.AppendItem(root, '(TreeView)')
            return tv
        elif ct == 'PIMAGE':
            c = wx.Panel(f)
            c.SetBackgroundColour(wx.Colour(0xF0, 0xF0, 0xF0))
            return c
        elif ct == 'PTRACKBAR':
            return wx.Slider(f, value=0, minValue=0, maxValue=100)
        elif ct == 'PSPLITTER':
            pnl = wx.Panel(f)
            pnl.SetBackgroundColour(wx.Colour(0xE0, 0xE0, 0xE0))
            lbl = wx.StaticText(pnl, label='\u2194 ' + name, pos=_dip((2, 2)))
            lbl.SetBackgroundColour(wx.Colour(0xE0, 0xE0, 0xE0))
            return pnl
        elif ct == 'PSTRINGGRID':
            fr = wx.Panel(f)
            fr.SetBackgroundColour(wx.WHITE)
            lbl = wx.StaticText(fr, label='\u2637 ' + name, pos=_dip((2, 2)))
            lbl.SetBackgroundColour(wx.WHITE)
            return fr
        elif ct == 'PSCROLLBOX':
            fr = wx.Panel(f)
            fr.SetBackgroundColour(wx.Colour(0xF8, 0xF8, 0xF8))
            lbl = wx.StaticText(fr, label='\u2195 ' + name, pos=_dip((2, 2)))
            lbl.SetBackgroundColour(wx.Colour(0xF8, 0xF8, 0xF8))
            return fr
        else:
            lbl = wx.StaticText(f, label=name)
            lbl.SetWindowStyleFlag(wx.SIMPLE_BORDER)
            return lbl

    # ── design-time bindings ──────────────────────────────────────────
    def _bind_design(self, wid, idx):
        for w in [wid] + self._all_children(wid):
            w.Bind(wx.EVT_LEFT_DOWN, lambda e, i=idx: self._comp_press(e, i))
            w.Bind(wx.EVT_MOTION, lambda e, i=idx: self._comp_motion(e, i))
            w.Bind(wx.EVT_LEFT_UP, lambda e, i=idx: self._comp_release(e, i))
            w.Bind(wx.EVT_LEFT_DCLICK, lambda e, i=idx: self._comp_dblclick(e, i))

    @staticmethod
    def _all_children(win):
        out = []
        for child in list(win.GetChildren()):
            out.append(child)
            out.extend(PDesignSurface._all_children(child))
        return out

    # ── mouse handlers ────────────────────────────────────────────────
    def _bg_press(self, event):
        pos = event.GetPosition()
        if self._on_bgclick:
            self._on_bgclick(_undip(pos.x), _undip(pos.y))
        else:
            self._selected = -1
            self._hide_handles()
            if self._on_select:
                self._on_select(-1)

    def _screen_mouse(self):
        pos = wx.GetMousePosition()
        client = self.widget.ScreenToClient(pos)
        return _undip(client.x), _undip(client.y)

    def _comp_press(self, e, idx):
        self._selected = idx
        comp = self._comps[idx]
        self._dragging = True
        self._resizing = -1
        self._drag_sx, self._drag_sy = self._screen_mouse()
        self._drag_ox = comp['x']
        self._drag_oy = comp['y']
        self._drag_ow = comp['w']
        self._drag_oh = comp['h']
        try:
            e.GetEventObject().CaptureMouse()
        except Exception:
            pass
        self._show_handles(idx)
        if self._on_select:
            self._on_select(idx)

    def _comp_motion(self, e, idx):
        if not self._dragging or self._selected != idx:
            return
        mx, my = self._screen_mouse()
        dx = mx - self._drag_sx
        dy = my - self._drag_sy
        comp = self._comps[idx]
        comp['x'] = self._snap(self._drag_ox + dx)
        comp['y'] = self._snap(self._drag_oy + dy)
        comp['widget'].SetPosition(wx.Point(_sx(comp['x']), _sx(comp['y'])))
        self._move_handles(idx)

    def _comp_release(self, e, idx):
        if self._dragging:
            self._dragging = False
            try:
                obj = e.GetEventObject()
                if obj.HasCapture():
                    obj.ReleaseMouse()
            except Exception:
                pass
            if self._on_move:
                c = self._comps[idx]
                self._on_move(idx, c['x'], c['y'], c['w'], c['h'])

    def _comp_dblclick(self, e, idx):
        self._selected = idx
        self._show_handles(idx)
        if self._on_select:
            self._on_select(idx)
        if self._on_dblclick:
            self._on_dblclick(idx)

    # ── selection handles ─────────────────────────────────────────────
    def _handle_positions(self, idx):
        """Compute the 8 handle positions for the given component."""
        c = self._comps[idx]
        x, y, w, h = c['x'], c['y'], c['w'], c['h']
        hs = self._handle_size
        return [
            (x - hs // 2, y - hs // 2),                  # 0 TL
            (x + w // 2 - hs // 2, y - hs // 2),         # 1 T
            (x + w - hs // 2, y - hs // 2),              # 2 TR
            (x + w - hs // 2, y + h // 2 - hs // 2),    # 3 R
            (x + w - hs // 2, y + h - hs // 2),         # 4 BR
            (x + w // 2 - hs // 2, y + h - hs // 2),    # 5 B
            (x - hs // 2, y + h - hs // 2),             # 6 BL
            (x - hs // 2, y + h // 2 - hs // 2),        # 7 L
        ]

    def _ensure_handles(self):
        if self._handles:
            return
        for hi in range(8):
            hf = wx.Panel(self.widget, size=_dip((self._handle_size, self._handle_size)))
            hf.SetBackgroundColour(wx.BLACK)
            hf.SetCursor(wx.Cursor(self._HANDLE_CURSORS[hi]))
            hf.Bind(wx.EVT_LEFT_DOWN, lambda e, h=hi: self._hnd_press(e, h))
            hf.Bind(wx.EVT_MOTION, lambda e, h=hi: self._hnd_motion(e, h))
            hf.Bind(wx.EVT_LEFT_UP, lambda e, h=hi: self._hnd_release(e, h))
            self._handles.append(hf)

    def _show_handles(self, idx):
        self._ensure_handles()
        if idx < 0 or idx >= len(self._comps):
            self._hide_handles()
            return
        positions = self._handle_positions(idx)
        hs = self._handle_size
        for hi, (hx, hy) in enumerate(positions):
            hf = self._handles[hi]
            hf.SetPosition(wx.Point(_sx(hx), _sx(hy)))
            hf.SetSize(_dip((hs, hs)))
            hf.Show()
            hf.Raise()
        self.widget.Refresh()

    def _hide_handles(self):
        for hf in self._handles:
            hf.Hide()

    def _move_handles(self, idx):
        """Update handle positions without recreating them (safe during drag)."""
        if idx < 0 or idx >= len(self._comps) or len(self._handles) != 8:
            self._show_handles(idx)
            return
        positions = self._handle_positions(idx)
        for i, (hx, hy) in enumerate(positions):
            self._handles[i].SetPosition(wx.Point(_sx(hx), _sx(hy)))

    def _hnd_press(self, e, hi):
        self._resizing = hi
        self._dragging = False
        self._drag_sx, self._drag_sy = self._screen_mouse()
        c = self._comps[self._selected]
        self._drag_ox = c['x']
        self._drag_oy = c['y']
        self._drag_ow = c['w']
        self._drag_oh = c['h']
        try:
            e.GetEventObject().CaptureMouse()
        except Exception:
            pass

    def _hnd_motion(self, e, hi):
        if self._selected < 0:
            return
        mx, my = self._screen_mouse()
        dx = mx - self._drag_sx
        dy = my - self._drag_sy
        ox, oy, ow, oh = self._drag_ox, self._drag_oy, self._drag_ow, self._drag_oh
        x, y, w, h = ox, oy, ow, oh
        if hi == 0:
            x = self._snap(ox + dx); y = self._snap(oy + dy)
            w = ow - (x - ox); h = oh - (y - oy)
        elif hi == 1:
            y = self._snap(oy + dy); h = oh - (y - oy)
        elif hi == 2:
            y = self._snap(oy + dy); w = self._snap(ow + dx); h = oh - (y - oy)
        elif hi == 3:
            w = self._snap(ow + dx)
        elif hi == 4:
            w = self._snap(ow + dx); h = self._snap(oh + dy)
        elif hi == 5:
            h = self._snap(oh + dy)
        elif hi == 6:
            x = self._snap(ox + dx); w = ow - (x - ox); h = self._snap(oh + dy)
        elif hi == 7:
            x = self._snap(ox + dx); w = ow - (x - ox)
        if w < 8:
            w = 8
        if h < 8:
            h = 8
        c = self._comps[self._selected]
        c['x'] = x; c['y'] = y; c['w'] = w; c['h'] = h
        c['widget'].SetPosition(wx.Point(_sx(x), _sx(y)))
        c['widget'].SetSize(wx.Size(_sx(w), _sx(h)))
        self._move_handles(self._selected)

    def _hnd_release(self, e, hi):
        self._resizing = -1
        try:
            obj = e.GetEventObject()
            if obj.HasCapture():
                obj.ReleaseMouse()
        except Exception:
            pass
        if self._on_move and self._selected >= 0:
            c = self._comps[self._selected]
            self._on_move(self._selected, c['x'], c['y'], c['w'], c['h'])

    # ── public API callable from RapidP ───────────────────────────────
    def selectcomp(self, index):
        self._selected = int(index)
        if 0 <= self._selected < len(self._comps):
            self._show_handles(self._selected)
        else:
            self._hide_handles()

    def getname(self, index):
        return self._comps[int(index)]['name'] if 0 <= int(index) < len(self._comps) else ''
    def setname(self, index, name):
        idx = int(index)
        if 0 <= idx < len(self._comps):
            self._comps[idx]['name'] = str(name)
    def gettype(self, index):
        return self._comps[int(index)]['type'] if 0 <= int(index) < len(self._comps) else ''

    def getcompx(self, index):
        return self._comps[int(index)]['x'] if 0 <= int(index) < len(self._comps) else 0
    def getcompy(self, index):
        return self._comps[int(index)]['y'] if 0 <= int(index) < len(self._comps) else 0
    def getcompw(self, index):
        return self._comps[int(index)]['w'] if 0 <= int(index) < len(self._comps) else 0
    def getcomph(self, index):
        return self._comps[int(index)]['h'] if 0 <= int(index) < len(self._comps) else 0

    def setcompbounds(self, index, x, y, w, h):
        idx = int(index)
        if 0 <= idx < len(self._comps):
            c = self._comps[idx]
            c['x'] = int(x); c['y'] = int(y); c['w'] = int(w); c['h'] = int(h)
            c['widget'].SetPosition(wx.Point(_sx(c['x']), _sx(c['y'])))
            c['widget'].SetSize(wx.Size(_sx(c['w']), _sx(c['h'])))
            if self._selected == idx:
                self._show_handles(idx)

    def getprop(self, index, prop_name):
        idx = int(index)
        if 0 <= idx < len(self._comps):
            return self._comps[idx]['props'].get(str(prop_name).lower(), '')
        return ''

    def setprop(self, index, prop_name, value):
        idx = int(index)
        if idx < 0 or idx >= len(self._comps):
            return
        c = self._comps[idx]
        pn = str(prop_name).lower()
        c['props'][pn] = value
        wid = c['widget']
        try:
            if pn in ('caption', 'text'):
                if pn == 'caption':
                    c['name'] = str(value)
                if hasattr(wid, 'SetLabel'):
                    wid.SetLabel(str(value))
                elif isinstance(wid, wx.TextCtrl):
                    wid.SetValue(str(value))
                elif isinstance(wid, wx.ComboBox):
                    wid.SetValue(str(value))
            elif pn == 'color':
                col = _to_wx_colour(int(value)) if value != '' else None
                if col is not None:
                    wid.SetBackgroundColour(col)
                    wid.Refresh()
            elif pn == 'fontcolor':
                col = _to_wx_colour(int(value)) if value != '' else None
                if col is not None:
                    wid.SetForegroundColour(col)
                    wid.Refresh()
            elif pn in ('font.name', 'font.size', 'font.bold', 'font.italic'):
                self._apply_font(c)
            elif pn == 'enabled':
                on = str(value).lower() in ('1', 'true', '-1')
                wid.Enable(on)
            elif pn == 'visible':
                vis = str(value).lower() in ('1', 'true', '-1')
                if vis:
                    wid.SetPosition(wx.Point(_sx(c['x']), _sx(c['y'])))
                    wid.SetSize(wx.Size(_sx(c['w']), _sx(c['h'])))
                    wid.Show()
                else:
                    wid.Hide()
            elif pn == 'borderstyle':
                style_map = {'0': wx.NO_BORDER, '1': wx.SIMPLE_BORDER,
                             '2': wx.RAISED_BORDER, '3': wx.SUNKEN_BORDER,
                             'bsnone': wx.NO_BORDER, 'bssingle': wx.SIMPLE_BORDER,
                             'bsdialog': wx.DOUBLE_BORDER}
                style = style_map.get(str(value).lower())
                if style is not None:
                    wid.SetWindowStyleFlag(style)
            elif pn == 'alignment':
                pass  # stored only; applied by component at runtime
            elif pn == 'checked':
                if isinstance(wid, wx.CheckBox):
                    wid.SetValue(str(value).lower() in ('1', 'true', '-1'))
            elif pn == 'readonly':
                if isinstance(wid, wx.TextCtrl):
                    wid.SetEditable(str(value).lower() not in ('1', 'true', '-1'))
            elif pn == 'wordwrap':
                pass  # stored only
            elif pn in ('bevelinner', 'bevelouter'):
                pass  # stored only
        except Exception:
            pass

    def _apply_font(self, c):
        """Apply font properties from the component's props dict to its widget."""
        wid = c['widget']
        font_name = c['props'].get('font.name', _DEFAULT_FONT_FAMILY)
        try:
            font_size = int(c['props'].get('font.size', _DEFAULT_FONT_SIZE))
        except (ValueError, TypeError):
            font_size = _DEFAULT_FONT_SIZE
        bold = str(c['props'].get('font.bold', '0')).lower() in ('1', '-1', 'true')
        italic = str(c['props'].get('font.italic', '0')).lower() in ('1', '-1', 'true')
        try:
            font = wx.Font(max(1, font_size), wx.FONTFAMILY_DEFAULT,
                           wx.FONTSTYLE_ITALIC if italic else wx.FONTSTYLE_NORMAL,
                           wx.FONTWEIGHT_BOLD if bold else wx.FONTWEIGHT_NORMAL,
                           False, font_name)
            wid.SetFont(font)
            wid.Refresh()
        except Exception:
            pass

    def getevent(self, index, event_name):
        idx = int(index)
        if 0 <= idx < len(self._comps):
            return self._comps[idx]['events'].get(str(event_name).lower(), '')
        return ''

    def setevent(self, index, event_name, value):
        idx = int(index)
        if 0 <= idx < len(self._comps):
            self._comps[idx]['events'][str(event_name).lower()] = str(value)

    def removecomponent(self, index):
        idx = int(index)
        if 0 <= idx < len(self._comps):
            self._comps[idx]['widget'].Destroy()
            self._comps.pop(idx)
            self._hide_handles()
            self._selected = -1

    def clearall(self):
        for c in self._comps:
            c['widget'].Destroy()
        self._comps.clear()
        self._hide_handles()
        self._selected = -1


# ── lowercase aliases (README convention: component classes must have
#    lowercase aliases so generated code resolves case-insensitively) ──
pobject = PObject
pfont = PFont
pwidget = PWidget
pform = PForm
pformmdi = PFormMDI
pbutton = PButton
plabel = PLabel
pedit = PEdit
pcanvas = PCanvas
ppanel = PPanel
pcodeeditor = PCodeEditor
ptabcontrol = PTabControl
pgroupbox = PGroupBox
pcheckbox = PCheckBox
pradiobutton = PRadioButton
pcombobox = PComboBox
plistbox = PListBox
pfilelistbox = PFileListBox
pmainmenu = PMainMenu
pmenuitem = PMenuItem
pdesignsurface = PDesignSurface
pstringgrid = PStringGrid
prichedit = PRichEdit
ptimer = PTimer
pprogressbar = PProgressBar
plistview = PListView
popendialog = POpenDialog
psavedialog = PSaveDialog
pfiledialog = PFileDialog
pfilestream = PFileStream
pline = PLine
picon = PIcon
pimagelist = PImageList
phtml = PHTML
pmidi = Pmidi
pstatusbar = PStatusBar
pcolordialog = PColorDialog
pfontdialog = PFontDialog
pscrollbar = PScrollBar
ptreeview = PTreeView
pimage = PImage
psplitter = PSplitter
ptrackbar = PTrackBar
pscrollbox = PScrollBox
ppopupmenu = PPopupMenu
pini = PIni
pmemorystream = PMemoryStream
pstringlist = PStringList
pprinter = PPrinter
