"""Chavanni: local-first Indian stocks and mutual funds portfolio manager."""

__version__ = "0.6.0"

import sys as _sys

if _sys.platform == "win32":
    from chavanni import _windows

    _windows.install()
