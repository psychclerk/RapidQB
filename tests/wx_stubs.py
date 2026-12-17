"""Minimal in-memory wx emulation for headless test environments.

This is NOT a real GUI toolkit. It is installed into sys.modules by
tests/conftest.py only when the real wxPython cannot be imported (e.g.
headless CI without GUI libraries). It implements the subset of the wx
API that rp_runtime.gui.py uses, with real state, so the runtime's
component logic can be exercised headlessly. When real wxPython is
available it is used instead and this module is never loaded.
"""

import sys
import time


# ── constants ───────────────────────────────────────────────────────────
ID_OK = 5100
ID_CANCEL = 5101
ID_YES = 5103
ID_NO = 5104
OK = ID_OK
CANCEL = ID_CANCEL
YES = ID_YES
NO = ID_NO

ICON_INFORMATION = 4400
ICON_QUESTION = 4401
ICON_WARNING = 4402
ICON_ERROR = 4403

YES_NO = 0x4
OK_CANCEL = 0x8

FD_OPEN = 1
FD_SAVE = 2
FD_OVERWRITE_PROMPT = 4
FD_MULTIPLE = 8
FD_FILE_MUST_EXIST = 16

FONTFAMILY_DEFAULT = 70
FONTSTYLE_NORMAL = 90
FONTSTYLE_ITALIC = 93
FONTWEIGHT_NORMAL = 400
FONTWEIGHT_BOLD = 700

ALIGN_LEFT = 1
ALIGN_RIGHT = 2
ALIGN_CENTER = 4
ALIGN_CENTER_HORIZONTAL = 4

TE_MULTILINE = 32
TE_READONLY = 512
TE_PASSWORD = 2048
TE_PROCESS_ENTER = 4096
TE_WORDWRAP = 32768
TE_LEFT = 0
TE_RIGHT = 8192
TE_CENTER = 16384

LC_REPORT = 4
TR_HAS_BUTTONS = 1
TR_HIDE_ROOT = 8192
SB_VERTICAL = 1
SB_HORIZONTAL = 0
SL_HORIZONTAL = 4
SL_VERTICAL = 16
LI_HORIZONTAL = 0
SP_3D = 4
STAY_ON_TOP = 32768

NO_BORDER = 2097152
SIMPLE_BORDER = 33554432
DOUBLE_BORDER = 67108864
RAISED_BORDER = 134217728
SUNKEN_BORDER = 128
BORDER_NONE = NO_BORDER
BORDER_SIMPLE = SIMPLE_BORDER
BORDER_RAISED = RAISED_BORDER
BORDER_SUNKEN = SUNKEN_BORDER
BORDER_MASK = 0xF0000000

BG_STYLE_SYSTEM = 0
BG_STYLE_TRANSPARENT = 1
BG_STYLE_PAINT = 2

HSCROLL = 0x40000000
VSCROLL = 0x80000000

CB_SORT = 0x10
LB_SORT = 0x08
LB_MULTIPLE = 0x40
LC_SINGLE_SEL = 0x80
LC_REPORT = 4
LC_LIST = 0x10
LC_HRULES = 0x100
LC_VRULES = 0x200

CHK_UNCHECKED = 0
CHK_CHECKED = 1
CHK_UNDETERMINED = 2

TIMER_CONTINUOUS = 2

CURSOR_SIZENWSE = 4
CURSOR_SIZENS = 5
CURSOR_SIZEWE = 6
CURSOR_SIZENESW = 7
CURSOR_ARROW = 1
CURSOR_CROSS = 2
CURSOR_IBEAM = 3
CURSOR_WAIT = 8
CURSOR_HAND = 9

# MessageBox results (records calls for tests)
_messagebox_log = []


class _EventType:
    _counter = [0]

    def __init__(self, name):
        _EventType._counter[0] += 1
        self._id = _EventType._counter[0]
        self.name = name

    def __repr__(self):
        return f"<EVT {self.name}>"


def EVT(name):
    return _EventType(name)


EVT_BUTTON = EVT('EVT_BUTTON')
EVT_CHECKBOX = EVT('EVT_CHECKBOX')
EVT_COMBOBOX = EVT('EVT_COMBOBOX')
EVT_LISTBOX = EVT('EVT_LISTBOX')
EVT_SLIDER = EVT('EVT_SLIDER')
EVT_TEXT = EVT('EVT_TEXT')
EVT_LEFT_DOWN = EVT('EVT_LEFT_DOWN')
EVT_MIDDLE_DOWN = EVT('EVT_MIDDLE_DOWN')
EVT_RIGHT_DOWN = EVT('EVT_RIGHT_DOWN')
EVT_LEFT_UP = EVT('EVT_LEFT_UP')
EVT_MIDDLE_UP = EVT('EVT_MIDDLE_UP')
EVT_RIGHT_UP = EVT('EVT_RIGHT_UP')
EVT_MOTION = EVT('EVT_MOTION')
EVT_LEFT_DCLICK = EVT('EVT_LEFT_DCLICK')
EVT_KEY_DOWN = EVT('EVT_KEY_DOWN')
EVT_KEY_UP = EVT('EVT_KEY_UP')
EVT_CHAR = EVT('EVT_CHAR')
EVT_PAINT = EVT('EVT_PAINT')
EVT_SIZE = EVT('EVT_SIZE')
EVT_CLOSE = EVT('EVT_CLOSE')
EVT_NOTEBOOK_PAGE_CHANGED = EVT('EVT_NOTEBOOK_PAGE_CHANGED')
EVT_TIMER = EVT('EVT_TIMER')
EVT_MENU = EVT('EVT_MENU')
EVT_GRID_CELL_LEFT_CLICK = EVT('EVT_GRID_CELL_LEFT_CLICK')
EVT_GRID_CELL_LEFT_DCLICK = EVT('EVT_GRID_CELL_LEFT_DCLICK')
EVT_GRID_CELL_CHANGED = EVT('EVT_GRID_CELL_CHANGED')
EVT_GRID_SELECT_CELL = EVT('EVT_GRID_SELECT_CELL')
EVT_CONTEXT_MENU = EVT('EVT_CONTEXT_MENU')
EVT_SHOW = EVT('EVT_SHOW')
EVT_ACTIVATE = EVT('EVT_ACTIVATE')
EVT_SCROLL_CHANGED = EVT('EVT_SCROLL_CHANGED')
EVT_SCROLL_THUMBTRACK = EVT('EVT_SCROLL_THUMBTRACK')
EVT_SCROLL_LINEUP = EVT('EVT_SCROLL_LINEUP')
EVT_SCROLL_LINEDOWN = EVT('EVT_SCROLL_LINEDOWN')
EVT_SCROLL_PAGEUP = EVT('EVT_SCROLL_PAGEUP')
EVT_SCROLL_PAGEDOWN = EVT('EVT_SCROLL_PAGEDOWN')
EVT_TREE_SEL_CHANGED = EVT('EVT_TREE_SEL_CHANGED')
EVT_TREE_ITEM_COLLAPSED = EVT('EVT_TREE_ITEM_COLLAPSED')
EVT_TREE_ITEM_EXPANDED = EVT('EVT_TREE_ITEM_EXPANDED')
EVT_LIST_ITEM_SELECTED = EVT('EVT_LIST_ITEM_SELECTED')
EVT_LIST_ITEM_ACTIVATED = EVT('EVT_LIST_ITEM_ACTIVATED')
EVT_LIST_COL_CLICK = EVT('EVT_LIST_COL_CLICK')
EVT_LIST_ITEM_CHECKED = EVT('EVT_LIST_ITEM_CHECKED')
EVT_DPI_CHANGED = EVT('EVT_DPI_CHANGED')


class Size:
    def __init__(self, x=0, y=0):
        self.x, self.y = int(x), int(y)

    def __repr__(self):
        return f"Size({self.x}, {self.y})"

    def __eq__(self, other):
        return isinstance(other, Size) and (self.x, self.y) == (other.x, other.y)


class Point:
    def __init__(self, x=0, y=0):
        self.x, self.y = int(x), int(y)

    def __repr__(self):
        return f"Point({self.x}, {self.y})"

    def __eq__(self, other):
        return isinstance(other, Point) and (self.x, self.y) == (other.x, other.y)


class Colour:
    def __init__(self, *args):
        if len(args) == 1 and isinstance(args[0], str):
            s = args[0].lstrip('#')
            self.r = int(s[0:2], 16)
            self.g = int(s[2:4], 16)
            self.b = int(s[4:6], 16)
        elif len(args) >= 3:
            self.r, self.g, self.b = int(args[0]), int(args[1]), int(args[2])
        else:
            self.r = self.g = self.b = 0

    def Red(self): return self.r
    def Green(self): return self.g
    def Blue(self): return self.b

    def GetAsString(self, flags=0):
        return f"#{self.r:02x}{self.g:02x}{self.b:02x}"

    def __eq__(self, other):
        return isinstance(other, Colour) and (self.r, self.g, self.b) == (other.r, other.g, other.b)

    def __repr__(self):
        return f"Colour({self.r}, {self.g}, {self.b})"


ColourData = None  # replaced below with dialog support


class Font:
    def __init__(self, size=9, family=FONTFAMILY_DEFAULT, style=FONTSTYLE_NORMAL,
                 weight=FONTWEIGHT_NORMAL, underline=False, face=''):
        self.point_size = int(size)
        self.family = family
        self.style = style
        self.weight = weight
        self.underline = bool(underline)
        self.face = face

    def GetFaceName(self): return self.face
    def GetPointSize(self): return self.point_size


class Pen:
    def __init__(self, colour=None, width=1):
        self.colour = colour
        self.width = width


class Brush:
    def __init__(self, colour=None):
        self.colour = colour


TRANSPARENT_BRUSH = Brush(None)
WHITE = Colour(255, 255, 255)
BLACK = Colour(0, 0, 0)
RED = Colour(255, 0, 0)


class Cursor:
    def __init__(self, cursor_id=0):
        self.cursor_id = cursor_id


class Bitmap:
    def __init__(self, image=None, *args):
        self.image = image


class Image:
    def __init__(self, w=0, h=0):
        self.w, self.h = int(w), int(h)
        self.data = b'\x00' * (max(0, self.w) * max(0, self.h) * 3)

    def SetData(self, data):
        self.data = data

    def GetWidth(self): return self.w
    def GetHeight(self): return self.h


# ── events ──────────────────────────────────────────────────────────────
class Event:
    def __init__(self, event_type=None, obj=None):
        self._type = event_type
        self._obj = obj
        self._skipped = False

    def GetEventType(self): return self._type
    def GetEventObject(self): return self._obj
    def Skip(self, skip=True): self._skipped = skip
    def GetSkipped(self): return self._skipped


class CommandEvent(Event):
    pass


class MouseEvent(Event):
    def __init__(self, event_type=None, obj=None, x=0, y=0, shift=False, ctrl=False):
        super().__init__(event_type, obj)
        self._pos = Point(x, y)
        self._shift = shift
        self._ctrl = ctrl

    def GetPosition(self): return self._pos
    def GetX(self): return self._pos.x
    def GetY(self): return self._pos.y
    def ShiftDown(self): return self._shift
    def ControlDown(self): return self._ctrl


class KeyEvent(Event):
    def __init__(self, event_type=None, obj=None, key_code=0, unicode_key=0,
                 shift=False, ctrl=False):
        super().__init__(event_type, obj)
        self._key = key_code
        self._uni = unicode_key
        self._shift = shift
        self._ctrl = ctrl

    def GetKeyCode(self): return self._key
    def GetUnicodeKey(self): return self._uni
    def ShiftDown(self): return self._shift
    def ControlDown(self): return self._ctrl


class SizeEvent(Event):
    def __init__(self, event_type=None, obj=None, size=None):
        super().__init__(event_type, obj)
        self._size = size or Size(0, 0)

    def GetSize(self): return self._size


class PaintEvent(Event):
    pass


class ActivateEvent(Event):
    def __init__(self, event_type=None, obj=None, active=True):
        super().__init__(event_type, obj)
        self._active = active

    def GetActive(self):
        return self._active


class ShowEvent(Event):
    def __init__(self, event_type=None, obj=None, shown=True):
        super().__init__(event_type, obj)
        self._shown = shown

    def IsShown(self):
        return self._shown


class TreeEvent(Event):
    def __init__(self, event_type=None, obj=None, item=None):
        super().__init__(event_type, obj)
        self._item = item

    def GetItem(self):
        return self._item


class ListEvent(Event):
    def __init__(self, event_type=None, obj=None, index=-1, column=-1):
        super().__init__(event_type, obj)
        self._index = index
        self._column = column

    def GetIndex(self):
        return self._index
    def GetColumn(self):
        return self._column


class Icon:
    def __init__(self, filename=''):
        self.filename = str(filename or '')
        self._ok = bool(self.filename)

    def IsOk(self):
        return self._ok


class ContextMenuEvent(Event):
    pass


class GridEvent(CommandEvent):
    def __init__(self, event_type=None, obj=None, row=0, col=0):
        super().__init__(event_type, obj)
        self._row, self._col = row, col

    def GetRow(self): return self._row
    def GetCol(self): return self._col


class TimerEvent(Event):
    pass


# ── event handling ──────────────────────────────────────────────────────
class EvtHandler:
    def __init__(self):
        self._bindings = {}

    def Bind(self, event_type, handler, source=None):
        self._bindings.setdefault(event_type, []).append((handler, source))

    def Unbind(self, event_type, handler=None, source=None):
        pass

    def _dispatch(self, event_type, event):
        event._obj = event._obj or self
        handled = False
        for handler, source in list(self._bindings.get(event_type, [])):
            if source is not None and getattr(event, '_obj', None) is not None \
                    and source is not event._obj and source is not self:
                continue
            handler(event)
            handled = True
        return handled

    def ProcessEvent(self, event):
        return self._dispatch(event.GetEventType(), event)


# ── windows ─────────────────────────────────────────────────────────────
class Window(EvtHandler):
    def __init__(self, parent=None, **kwargs):
        super().__init__()
        self._parent = parent
        self._pos = Point(0, 0)
        self._size = Size(0, 0)
        self._shown = True
        self._label = ''
        self._enabled = True
        self._bg = None
        self._fg = None
        self._font = None
        self._style = 0
        self._destroyed = False
        self._capture = False
        self._children = []

    def GetTopLevelParent(self):
        node = self
        while getattr(node, '_parent', None) is not None:
            node = node._parent
        return node
        if parent is not None:
            parent._children.append(self)

    def _assert_alive(self):
        if self._destroyed:
            raise RuntimeError("window destroyed")

    def SetPosition(self, pos):
        self._assert_alive()
        self._pos = Point(pos.x, pos.y)
    def GetPosition(self):
        return Point(self._pos.x, self._pos.y)

    def SetSize(self, size):
        self._assert_alive()
        self._size = Size(size.x, size.y)
    def GetSize(self):
        return Size(self._size.x, self._size.y)

    def GetClientSize(self):
        return Size(self._size.x, self._size.y)
    def SetClientSize(self, size):
        self.SetSize(size)

    def Show(self, show=True):
        self._assert_alive()
        self._shown = bool(show)
    def Hide(self):
        self.Show(False)
    def IsShown(self):
        return self._shown

    def Enable(self, enable=True):
        self._enabled = bool(enable)
    def Disable(self):
        self.Enable(False)
    def IsEnabled(self):
        return self._enabled

    def SetLabel(self, label):
        self._label = str(label)
    def GetLabel(self):
        return self._label

    def SetBackgroundColour(self, colour):
        self._bg = colour
    def GetBackgroundColour(self):
        return self._bg

    def SetBackgroundStyle(self, style):
        self._bg_style = style
    def GetBackgroundStyle(self):
        return getattr(self, '_bg_style', BG_STYLE_SYSTEM)

    def SetForegroundColour(self, colour):
        self._fg = colour
    def GetForegroundColour(self):
        return self._fg

    def SetFont(self, font):
        self._font = font
    def GetFont(self):
        return self._font

    def SetWindowStyleFlag(self, style):
        self._style = style
    def GetWindowStyleFlag(self):
        return self._style
    def GetWindowStyle(self):
        return self._style
    def ToggleWindowStyle(self, style):
        self._style ^= style

    def SetCursor(self, cursor):
        pass

    def SetToolTip(self, tip):
        self._tooltip = str(tip) if tip else ''
    def UnsetToolTip(self):
        self._tooltip = ''

    def GetBestSize(self):
        return Size(max(40, len(self._label) * 7 + 8), 20)

    def GetTextExtent(self, text):
        return (len(str(text)) * 7, 12)

    def Refresh(self, erase=True):
        pass
    def Update(self):
        pass
    def SetFocus(self):
        pass
    def Raise(self):
        pass
    def Lower(self):
        pass

    def GetChildren(self):
        return list(self._children)

    def Reparent(self, new_parent):
        if self._parent is not None and self in self._parent._children:
            self._parent._children.remove(self)
        self._parent = new_parent
        if new_parent is not None:
            new_parent._children.append(self)
    def GetParent(self):
        return self._parent

    def Destroy(self):
        self._destroyed = True
        if self._parent is not None and self in self._parent._children:
            self._parent._children.remove(self)

    def CaptureMouse(self):
        self._capture = True
    def ReleaseMouse(self):
        self._capture = False
    def HasCapture(self):
        return self._capture

    def ScreenToClient(self, pos):
        return Point(pos.x, pos.y)
    def ClientToScreen(self, pos):
        return Point(pos.x, pos.y)


class Control(Window):
    pass


# ── app / top-level ─────────────────────────────────────────────────────
class App:
    mainloop_running = False

    def __init__(self, redirect=False):
        App._current = self

    def OnInit(self):
        return True

    def MainLoop(self):
        self.mainloop_running = True
        try:
            pass  # headless: returns immediately
        finally:
            self.mainloop_running = False

    def ExitMainLoop(self):
        pass

    def Yield(self, onlyIfNeeded=False):
        pass

    def ProcessPendingEvents(self):
        pass

    _current = None


def GetApp():
    return App._current


_toplevel_windows = []


def GetTopLevelWindows():
    return [w for w in _toplevel_windows if not w._destroyed]


def GetMousePosition():
    return Point(0, 0)


def GetDisplaySize():
    return Size(1920, 1080)


def MilliSleep(ms):
    time.sleep(ms / 1000.0)


def SystemOptions():
    return None


class _SystemOptions:
    _options = {}

    @staticmethod
    def SetOption(name, value):
        _SystemOptions._options[str(name)] = value

    @staticmethod
    def GetOptionInt(name):
        return int(_SystemOptions._options.get(str(name), 0))

    @staticmethod
    def GetOption(name):
        return _SystemOptions._options.get(str(name))


SystemOptions = _SystemOptions


def MessageBox(message, caption='', style=0, parent=None):
    _messagebox_log.append((str(message), str(caption), style))
    if style & YES:
        return ID_YES
    return ID_OK


class Frame(Window):
    def __init__(self, parent=None, title='', size=None, pos=None, style=0, **kwargs):
        super().__init__(parent)
        self._title = title or ''
        if size is not None:
            self._size = Size(size.x, size.y)
        if pos is not None:
            self._pos = Point(pos.x, pos.y)
        self._modal = False
        self._statusbar = None
        self._iconized = False
        self._maximized = False
        self._icon = None
        _toplevel_windows.append(self)

    def SetTitle(self, title):
        self._title = str(title)
    def GetTitle(self):
        return self._title

    def Centre(self, direction=1):
        self._pos = Point(100, 100)

    def Iconize(self, iconize=True):
        self._iconized = bool(iconize)
    def IsIconized(self):
        return self._iconized
    def Maximize(self, maximize=True):
        self._maximized = bool(maximize)
    def IsMaximized(self):
        return self._maximized
    def SetTransparent(self, alpha):
        pass
    def SetIcon(self, icon):
        self._icon = icon
    def GetIcon(self):
        return self._icon

    def Show(self, show=True):
        self._shown = bool(show)
        self._dispatch(EVT_SHOW, ShowEvent(EVT_SHOW, self, self._shown))

    def Close(self, force=False):
        self._dispatch(EVT_CLOSE, Event(EVT_CLOSE, self))
        return True

    def SetStatusBar(self, bar):
        self._statusbar = bar

    def SetMenuBar(self, bar):
        self._menubar = bar
    def GetMenuBar(self):
        return getattr(self, '_menubar', None)


class Dialog(Frame):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._result = ID_CANCEL

    def ShowModal(self):
        return self._result


class Panel(Window):
    pass


class Button(Control):
    def __init__(self, parent=None, label='', **kwargs):
        super().__init__(parent)
        self._label = label or ''

    def click(self):
        self._dispatch(EVT_BUTTON, CommandEvent(EVT_BUTTON, self))


class StaticText(Control):
    def __init__(self, parent=None, label='', style=0, pos=None, **kwargs):
        super().__init__(parent)
        self._label = label or ''
        self._style = style
        if pos is not None:
            self._pos = Point(pos.x, pos.y)

    def Wrap(self, width):
        pass


class TextCtrl(Control):
    def __init__(self, parent=None, value='', style=0, **kwargs):
        super().__init__(parent)
        self._value = str(value)
        self._style = style
        self._editable = True
        self._maxlen = 0
        self._sel = (0, 0)
        self._lines = [self._value] if self._value else ['']

    def GetValue(self):
        return self._value
    def SetValue(self, value):
        self._value = str(value)
        self._dispatch(EVT_TEXT, CommandEvent(EVT_TEXT, self))
    def AppendText(self, text):
        self._value += str(text)
    def Clear(self):
        self.SetValue('')
    def SetEditable(self, editable):
        self._editable = bool(editable)
    def IsEditable(self):
        return self._editable
    def SetMaxLength(self, maxlen):
        self._maxlen = int(maxlen)
    def SetInsertionPoint(self, pos):
        self._sel = (int(pos), int(pos))
    def GetInsertionPoint(self):
        return self._sel[0]
    def SetSelection(self, a, b):
        self._sel = (int(a), int(b))
    def GetSelection(self):
        return self._sel
    def GetStringSelection(self):
        return self._value[self._sel[0]:self._sel[1]]
    def SelectAll(self):
        self._sel = (0, len(self._value))
    def Copy(self): pass
    def Cut(self): pass
    def Paste(self): pass
    def CanUndo(self): return False
    def CanRedo(self): return False
    def Undo(self): pass
    def Redo(self): pass
    def WriteText(self, text):
        self._value += str(text)
    def GetNumberOfLines(self):
        return self._value.count('\n') + 1
    def GetCurrentLine(self):
        return self._value.count('\n', 0, self._sel[0])
    def GetLineCount(self):
        return self._value.count('\n') + 1
    def GetLineText(self, line):
        lines = self._value.split('\n')
        return lines[line] if 0 <= line < len(lines) else ''
    def XYToPosition(self, x, y):
        y = max(0, int(y))
        lines = self._value.split('\n')
        pos = sum(len(l) + 1 for l in lines[:y])
        return pos + max(0, int(x))
    def SetModified(self, mod): pass


class CheckBox(Control):
    def __init__(self, parent=None, label='', **kwargs):
        super().__init__(parent)
        self._label = label or ''
        self._checked = False

    def GetValue(self):
        return self._checked
    def SetValue(self, value):
        self._checked = bool(value)

    def click(self):
        self._checked = not self._checked
        self._dispatch(EVT_CHECKBOX, CommandEvent(EVT_CHECKBOX, self))


class RadioButton(Control):
    def __init__(self, parent=None, label='', **kwargs):
        super().__init__(parent)
        self._label = label or ''
        self._checked = False

    def GetValue(self):
        return self._checked
    def SetValue(self, value):
        self._checked = bool(value)


class ComboBox(Control):
    def __init__(self, parent=None, value='', choices=None, **kwargs):
        super().__init__(parent)
        self._items = []
        self._value = str(value)
        self._selection = -1

    def Append(self, item):
        self._items.append(str(item))
    def Clear(self):
        self._items = []
        self._value = ''
        self._selection = -1
    def Delete(self, index):
        if 0 <= int(index) < len(self._items):
            self._items.pop(int(index))
    def GetCount(self):
        return len(self._items)
    def GetString(self, index):
        return self._items[int(index)] if 0 <= int(index) < len(self._items) else ''
    def GetSelection(self):
        return self._selection
    def SetSelection(self, index):
        self._selection = int(index)
        if 0 <= self._selection < len(self._items):
            self._value = self._items[self._selection]
    def GetValue(self):
        return self._value
    def SetValue(self, value):
        self._value = str(value)
    def popup(self):
        self._dispatch(EVT_COMBOBOX, CommandEvent(EVT_COMBOBOX, self))


class ListBox(Control):
    def __init__(self, parent=None, choices=None, **kwargs):
        super().__init__(parent)
        self._items = []
        self._selection = -1

    def Append(self, item):
        self._items.append(str(item))
    def Clear(self):
        self._items = []
        self._selection = -1
    def Delete(self, index):
        if 0 <= int(index) < len(self._items):
            self._items.pop(int(index))
    def GetCount(self):
        return len(self._items)
    def GetString(self, index):
        return self._items[int(index)] if 0 <= int(index) < len(self._items) else ''
    def GetSelection(self):
        return self._selection
    def SetSelection(self, index):
        self._selection = int(index)
    def InsertItems(self, items, pos):
        for i, item in enumerate(items):
            self._items.insert(int(pos) + i, str(item))


class Notebook(Control):
    def __init__(self, parent=None, **kwargs):
        super().__init__(parent)
        self._pages = []

    def AddPage(self, page, title, select=False):
        self._pages.append((page, str(title)))
        if select:
            self._selection = len(self._pages) - 1
    _selection = -1

    def RemovePage(self, index):
        if 0 <= int(index) < len(self._pages):
            self._pages.pop(int(index))
    def GetPageCount(self):
        return len(self._pages)
    def GetSelection(self):
        return self._selection
    def SetSelection(self, index):
        if 0 <= int(index) < len(self._pages):
            self._selection = int(index)
            self._dispatch(EVT_NOTEBOOK_PAGE_CHANGED, CommandEvent(EVT_NOTEBOOK_PAGE_CHANGED, self))


class StaticBox(Control):
    pass


class Gauge(Control):
    def __init__(self, parent=None, range=100, **kwargs):
        super().__init__(parent)
        self._range = int(range)
        self._value = 0

    def SetRange(self, r):
        self._range = int(r)
    def SetValue(self, v):
        self._value = int(v)
    def GetValue(self):
        return self._value


class Slider(Control):
    def __init__(self, parent=None, value=0, minValue=0, maxValue=100,
                 style=SL_HORIZONTAL, **kwargs):
        super().__init__(parent)
        self._min = int(minValue)
        self._max = int(maxValue)
        self._value = int(value)

    def GetValue(self):
        return self._value
    def SetValue(self, v):
        self._value = int(v)
        self._dispatch(EVT_SLIDER, CommandEvent(EVT_SLIDER, self))
    def SetMin(self, m):
        self._min = int(m)
    def SetMax(self, m):
        self._max = int(m)
    def SetTickFrequency(self, freq):
        self._tickfreq = int(freq)


class ScrollBar(Control):
    def __init__(self, parent=None, style=0, **kwargs):
        super().__init__(parent)
        self._thumbpos = 0
        self._scrollbar_args = None

    def SetScrollbar(self, position, thumbSize, range, pageSize):
        self._thumbpos = int(position)
        self._scrollbar_args = (int(position), int(thumbSize), int(range), int(pageSize))
    def GetThumbPosition(self):
        return self._thumbpos
    def SetThumbPosition(self, pos):
        self._thumbpos = int(pos)


class StatusBar(Control):
    def __init__(self, parent=None, **kwargs):
        super().__init__(parent)
        self._texts = ['']
        self._widths = []

    def SetStatusText(self, text, field=0):
        idx = int(field)
        while len(self._texts) <= idx:
            self._texts.append('')
        self._texts[idx] = str(text)
    def GetStatusText(self, field=0):
        idx = int(field)
        return self._texts[idx] if 0 <= idx < len(self._texts) else ''
    def SetFieldsCount(self, count=1):
        count = int(count)
        while len(self._texts) < count:
            self._texts.append('')
        del self._texts[count:]
        self._widths = (self._widths + [-1] * count)[:count]
    def GetFieldsCount(self):
        return len(self._texts)
    def SetStatusWidths(self, widths):
        self._widths = [int(w) for w in widths]
    def GetStatusWidths(self):
        return list(self._widths)


class StaticLine(Control):
    pass


class SplitterWindow(Window):
    def __init__(self, parent=None, style=0, **kwargs):
        super().__init__(parent)
        self._split = None

    def SplitVertically(self, w1, w2, sash=0):
        self._split = ('v', w1, w2)
    def SplitHorizontally(self, w1, w2, sash=0):
        self._split = ('h', w1, w2)
    def SetMinimumPaneSize(self, size):
        pass


class ScrolledWindow(Window):
    def __init__(self, parent=None, **kwargs):
        super().__init__(parent)
        self._rate = (0, 0)

    def SetScrollRate(self, x, y):
        self._rate = (int(x), int(y))


class _TreeItem:
    def __init__(self, text):
        self.text = str(text)
        self.children = []
        self.open = False


class TreeCtrl(Control):
    def __init__(self, parent=None, style=0, **kwargs):
        super().__init__(parent)
        self._root = _TreeItem('(root)')
        self._expanded_all = False

    def AddRoot(self, text):
        self._root.text = str(text)
        return self._root

    def AppendItem(self, parent, text):
        item = _TreeItem(text)
        (parent if isinstance(parent, _TreeItem) else self._root).children.append(item)
        return item

    def DeleteChildren(self, item):
        item.children = []

    def ExpandAllChildren(self, item):
        self._expanded_all = True
    def CollapseAllChildren(self, item):
        self._expanded_all = False


class ListCtrl(Control):
    def __init__(self, parent=None, style=0, **kwargs):
        super().__init__(parent)
        self._columns = []
        self._items = []
        self._selected = -1

    def InsertColumn(self, index, text, width=-1):
        self._columns.insert(int(index), (str(text), int(width)))
    def GetColumnCount(self):
        return len(self._columns)
    def InsertItem(self, index, text):
        self._items.insert(int(index), [str(text)])
        return int(index)
    def SetItem(self, index, col, text):
        while len(self._items[int(index)]) <= int(col):
            self._items[int(index)].append('')
        self._items[int(index)][int(col)] = str(text)
    def DeleteItem(self, index):
        if 0 <= int(index) < len(self._items):
            self._items.pop(int(index))
    def DeleteAllItems(self):
        self._items = []
    def GetItemCount(self):
        return len(self._items)
    def GetFirstSelected(self):
        return self._selected
    def Select(self, index, on=True):
        self._selected = int(index)


class MenuItem:
    def __init__(self, label='', item_id=-1):
        self.label = str(label)
        self.item_id = item_id

    def SetItemLabel(self, label):
        self.label = str(label)
    def GetItemLabelText(self):
        return self.label
    def Check(self, checked=True):
        self.checked = bool(checked)
    def IsChecked(self):
        return getattr(self, 'checked', False)


class Menu(EvtHandler):
    def __init__(self, title='', style=0):
        super().__init__()
        self._entries = []  # list of ('item', MenuItem) / ('submenu', Menu, label) / ('sep',)

    def Append(self, item_id, label='', help=''):
        if isinstance(item_id, MenuItem):
            item = item_id
        else:
            item = MenuItem(label, item_id)
        self._entries.append(('item', item))
        return item

    def AppendSubMenu(self, submenu, label, help=''):
        self._entries.append(('submenu', submenu, str(label)))

    def AppendSeparator(self):
        self._entries.append(('sep',))

    def Delete(self, item):
        self._entries = [e for e in self._entries
                         if not (e[0] == 'item' and e[1] is item)]
        return True

    def SetLabel(self, item_id, label):
        pass

    def Replace(self, index, menu, label):
        if 0 <= int(index) < len(self._menus):
            self._menus[int(index)] = (menu, str(label))
            return True
        return False

    def GetMenuCount(self):
        return len(self._menus)


class MenuBar(EvtHandler):
    def __init__(self):
        super().__init__()
        self._menus = []

    def Append(self, menu, label, help=''):
        self._menus.append((menu, str(label)))
    def GetMenuCount(self):
        return len(self._menus)
    def SetMenuLabel(self, index, label):
        if 0 <= int(index) < len(self._menus):
            menu, _ = self._menus[int(index)]
            self._menus[int(index)] = (menu, str(label))
    def FindMenu(self, label):
        for i, (menu, lbl) in enumerate(self._menus):
            if lbl == label:
                return i
        return -1


class Timer(EvtHandler):
    def __init__(self, owner=None, timer_id=-1):
        super().__init__()
        self._running = False
        self._interval = 0

    def Start(self, milliseconds=0, oneShot=False):
        self._running = True
        self._interval = int(milliseconds)
        if not oneShot:
            self._dispatch(EVT_TIMER, TimerEvent(EVT_TIMER, self))
    def Stop(self):
        self._running = False
    def IsRunning(self):
        return self._running


# ── DC stubs (no rendering) ─────────────────────────────────────────────
class DC:
    def __init__(self, window=None):
        self.window = window

    def SetBackground(self, brush): pass
    def SetBrush(self, brush): pass
    def SetPen(self, pen): pass
    def SetFont(self, font): pass
    def SetTextForeground(self, colour): pass
    def Clear(self): pass
    def DrawCircle(self, x, y, r): pass
    def DrawLine(self, x1, y1, x2, y2): pass
    def DrawRectangle(self, x, y, w, h): pass
    def DrawText(self, text, x, y): pass
    def DrawBitmap(self, bmp, x, y, transparent=False): pass
    def GetTextExtent(self, text):
        return (len(str(text)) * 7, 12)


class ClientDC(DC):
    pass


class AutoBufferedPaintDC(DC):
    pass


class PaintEvent(Event):
    pass


# ── dialogs ─────────────────────────────────────────────────────────────
class ColourData:
    def __init__(self):
        self._colour = BLACK

    def SetColour(self, colour):
        self._colour = colour
    def GetColour(self):
        return self._colour


class ColourDialog(Dialog):
    def __init__(self, parent=None, data=None):
        super().__init__(parent)
        self._data = data or ColourData()
        self.SetTitle('Choose Color')

    def GetColourData(self):
        return self._data


class FontData:
    def __init__(self):
        self._font = Font()

    def SetInitialFont(self, font):
        self._font = font
    def GetChosenFont(self):
        return self._font


class FontDialog(Dialog):
    def __init__(self, parent=None, data=None):
        super().__init__(parent)
        self._data = data or FontData()
        self.SetTitle('Choose Font')

    def GetFontData(self):
        return self._data


class FileDialog(Dialog):
    _next_result = []  # list of paths to return from successive ShowModal calls

    def __init__(self, parent=None, message='', defaultDir='', defaultFile='',
                 wildcard='', style=0):
        super().__init__(parent)
        self.message = message
        self.defaultDir = defaultDir
        self.defaultFile = defaultFile
        self.wildcard = wildcard
        self.style = style
        self._paths = []

    def ShowModal(self):
        if FileDialog._next_result:
            self._paths = [FileDialog._next_result.pop(0)]
            return ID_OK
        return ID_CANCEL

    def GetPath(self):
        return self._paths[0] if self._paths else ''
    def GetPaths(self):
        return list(self._paths)

    @classmethod
    def queue_result(cls, *paths):
        cls._next_result.extend(paths)


# ── DPI (identity in the stub) ──────────────────────────────────────────
def FromDIP(value, window=None):
    if isinstance(value, Size):
        return Size(value.x, value.y)
    if isinstance(value, Point):
        return Point(value.x, value.y)
    return int(value)


def ToDIP(value, window=None):
    return FromDIP(value, window)


# ── test helpers ────────────────────────────────────────────────────────
def click(widget, x=0, y=0, shift=False, ctrl=False):
    """Simulate a left click on a widget (dispatches BUTTON or LEFT_DOWN)."""
    if isinstance(widget, Button):
        widget.click()
        return
    widget._dispatch(EVT_LEFT_DOWN, MouseEvent(EVT_LEFT_DOWN, widget, x, y, shift, ctrl))


def double_click(widget, x=0, y=0):
    widget._dispatch(EVT_LEFT_DCLICK, MouseEvent(EVT_LEFT_DCLICK, widget, x, y))


def fire_event(event_type, widget, event=None):
    widget._dispatch(event_type, event or Event(event_type, widget))


def install():
    """Register this module as sys.modules['wx'] (and 'wx.grid')."""
    module = sys.modules[__name__]
    sys.modules['wx'] = module
    sys.modules.setdefault('wx.grid', _GridModule())
    return module


class _GridModule:
    """wx.grid emulation."""

    class Grid(Window):
        def __init__(self, parent=None, **kwargs):
            super().__init__(parent)
            self._rows = 0
            self._cols = 0
            self._cells = []
            self._col_sizes = []
            self._row_sizes = {}
            self._default_row = 0
            self._editing = True
            self._cursor = (0, 0)

        def CreateGrid(self, rows, cols):
            self._rows = max(0, int(rows))
            self._cols = max(0, int(cols))
            self._cells = [['' for _ in range(self._cols)] for _ in range(self._rows)]

        def GetNumberRows(self):
            return self._rows
        def GetNumberCols(self):
            return self._cols

        def AppendRows(self, n=1):
            for _ in range(int(n)):
                self._cells.append(['' for _ in range(self._cols)])
                self._rows += 1
        def AppendCols(self, n=1):
            for _ in range(int(n)):
                for row in self._cells:
                    row.append('')
                self._col_sizes.append(-1)
                self._cols += 1
        def DeleteRows(self, pos=0, n=1):
            pos, n = int(pos), int(n)
            del self._cells[pos:pos + n]
            self._rows = len(self._cells)
        def DeleteCols(self, pos=0, n=1):
            pos, n = int(pos), int(n)
            for row in self._cells:
                del row[pos:pos + n]
            del self._col_sizes[pos:pos + n]
            self._cols = len(self._cells[0]) if self._cells else 0

        def GetCellValue(self, row, col):
            return self._cells[int(row)][int(col)]
        def SetCellValue(self, row, col, value):
            self._cells[int(row)][int(col)] = str(value)

        def SetColSize(self, col, width):
            while len(self._col_sizes) <= int(col):
                self._col_sizes.append(-1)
            self._col_sizes[int(col)] = int(width)
        def GetColSize(self, col):
            if int(col) < len(self._col_sizes):
                return self._col_sizes[int(col)]
            return 80
        def SetRowSize(self, row, height):
            self._row_sizes[int(row)] = int(height)
        def SetDefaultRowSize(self, height):
            self._default_row = int(height)

        def EnableEditing(self, edit=True):
            self._editing = bool(edit)
        def SetGridCursor(self, row, col):
            self._cursor = (int(row), int(col))
        def GetGridCursorRow(self):
            return self._cursor[0]
        def GetGridCursorCol(self):
            return self._cursor[1]

        def click_cell(self, row, col):
            self._dispatch(EVT_GRID_SELECT_CELL, GridEvent(EVT_GRID_SELECT_CELL, self, row, col))
            self._dispatch(EVT_GRID_CELL_LEFT_CLICK, GridEvent(EVT_GRID_CELL_LEFT_CLICK, self, row, col))

        def change_cell(self, row, col):
            self._dispatch(EVT_GRID_CELL_CHANGED, GridEvent(EVT_GRID_CELL_CHANGED, self, row, col))

    EVT_GRID_CELL_LEFT_CLICK = EVT_GRID_CELL_LEFT_CLICK
    EVT_GRID_CELL_LEFT_DCLICK = EVT_GRID_CELL_LEFT_DCLICK
    EVT_GRID_CELL_CHANGED = EVT_GRID_CELL_CHANGED
    EVT_GRID_SELECT_CELL = EVT_GRID_SELECT_CELL
