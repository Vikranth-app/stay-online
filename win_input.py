"""Windows input, cursor position, idle detection, and sleep prevention utilities (zero dependencies)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
from typing import Protocol


class MouseBackend(Protocol):
    """Protocol for mouse movement, cursor position, idle detection, and keep-awake control."""

    def move_relative(self, dx: int, dy: int) -> None:
        """Move the mouse cursor by (dx, dy) pixels without clicking."""
        ...

    def get_idle_seconds(self) -> float:
        """Return seconds elapsed since the user's last physical mouse/keyboard input."""
        ...

    def get_cursor_pos(self) -> tuple[int, int]:
        """Return the current (x, y) cursor position in screen coordinates."""
        ...

    def set_keep_awake(self, enabled: bool) -> None:
        """Prevent or allow Windows display/system sleep."""
        ...


# Win32 constants
_INPUT_MOUSE = 0
_MOUSEEVENTF_MOVE = 0x0001  # Movement only; no click flags are ever used.

_ES_CONTINUOUS = 0x80000000
_ES_SYSTEM_REQUIRED = 0x00000001
_ES_DISPLAY_REQUIRED = 0x00000002


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.POINTER(ctypes.c_ulong)),
    ]


class _HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", wintypes.DWORD),
        ("wParamL", wintypes.WORD),
        ("wParamH", wintypes.WORD),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", _MOUSEINPUT),
        ("ki", _KEYBDINPUT),
        ("hi", _HARDWAREINPUT),
    ]


class _INPUT(ctypes.Structure):
    _fields_ = [
        ("type", wintypes.DWORD),
        ("union", _INPUT_UNION),
    ]


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("dwTime", wintypes.DWORD),
    ]


class _POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class WindowsMouseBackend:
    """Win32 SendInput + GetCursorPos + GetLastInputInfo + SetThreadExecutionState backend."""

    def __init__(self) -> None:
        if sys.platform != "win32":
            raise RuntimeError("WindowsMouseBackend is only supported on Windows.")
        self._user32 = ctypes.WinDLL("user32", use_last_error=True)
        self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        self._user32.SendInput.argtypes = (
            wintypes.UINT,
            ctypes.POINTER(_INPUT),
            ctypes.c_int,
        )
        self._user32.SendInput.restype = wintypes.UINT

        self._user32.GetLastInputInfo.argtypes = (ctypes.POINTER(_LASTINPUTINFO),)
        self._user32.GetLastInputInfo.restype = wintypes.BOOL

        self._user32.GetCursorPos.argtypes = (ctypes.POINTER(_POINT),)
        self._user32.GetCursorPos.restype = wintypes.BOOL

        self._kernel32.GetTickCount.argtypes = ()
        self._kernel32.GetTickCount.restype = wintypes.DWORD

        self._kernel32.SetThreadExecutionState.argtypes = (wintypes.DWORD,)
        self._kernel32.SetThreadExecutionState.restype = wintypes.DWORD

    def move_relative(self, dx: int, dy: int) -> None:
        """Move the cursor relative to its current position using MOUSEEVENTF_MOVE."""
        if dx == 0 and dy == 0:
            return
        inp = _INPUT(
            type=_INPUT_MOUSE,
            union=_INPUT_UNION(
                mi=_MOUSEINPUT(
                    dx=int(dx),
                    dy=int(dy),
                    mouseData=0,
                    dwFlags=_MOUSEEVENTF_MOVE,
                    time=0,
                    dwExtraInfo=None,
                )
            ),
        )
        sent = self._user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(_INPUT))
        if sent != 1:
            err = ctypes.get_last_error()
            raise OSError(err, f"SendInput failed with Win32 error {err}")

    def get_idle_seconds(self) -> float:
        """Return seconds since last physical user input via GetLastInputInfo."""
        lii = _LASTINPUTINFO(cbSize=ctypes.sizeof(_LASTINPUTINFO), dwTime=0)
        if not self._user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0.0
        now_ms = self._kernel32.GetTickCount()
        elapsed_ms = (now_ms - lii.dwTime) & 0xFFFFFFFF
        return elapsed_ms / 1000.0

    def get_cursor_pos(self) -> tuple[int, int]:
        """Return current (x, y) cursor position via Win32 GetCursorPos."""
        pt = _POINT()
        if not self._user32.GetCursorPos(ctypes.byref(pt)):
            return (0, 0)
        return (int(pt.x), int(pt.y))

    def set_keep_awake(self, enabled: bool) -> None:
        """Prevent display & system sleep while enabled, or restore normal power policy."""
        flags = (
            _ES_CONTINUOUS | _ES_SYSTEM_REQUIRED | _ES_DISPLAY_REQUIRED
            if enabled
            else _ES_CONTINUOUS
        )
        self._kernel32.SetThreadExecutionState(flags)
