"""Entry point for the Stay Online desktop application."""

from __future__ import annotations

import ctypes
import sys
import tkinter as tk

from stay_online.ui import StayOnlineApp


def _enable_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main() -> None:
    _enable_dpi_awareness()
    root = tk.Tk()
    StayOnlineApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
