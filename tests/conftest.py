"""Test configuration.

When the real wxPython is available it is used. In headless environments
where wx cannot be imported (no GUI libraries, e.g. CI containers), an
in-memory wx emulation (tests/wx_stubs.py) is installed instead so the
runtime's component logic can still be exercised; those runs verify the
runtime's logic and API surface, not actual rendering.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

try:
    import wx  # noqa: F401
    USING_WX_STUBS = False
except Exception:
    import wx_stubs
    wx_stubs.install()
    USING_WX_STUBS = True
