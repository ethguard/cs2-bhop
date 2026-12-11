"""Packaged entry point for the restored Python GUI."""
import os
import sys
from pathlib import Path

if __name__ == '__main__':
    import multiprocessing
    multiprocessing.freeze_support()

if getattr(sys, 'frozen', False):
    for key, name in [('TCL_LIBRARY', '_tcl_data'), ('TK_LIBRARY', '_tk_data')]:
        location = Path(sys._MEIPASS) / name
        try:
            value = os.path.relpath(location)
        except ValueError:
            value = str(location)
        os.environ[key] = value.replace('\\', '/')

from alpha_speed import enable_dpi_awareness
enable_dpi_awareness()


def main():
    import argparse
    import ctypes
    import tkinter as tk
    from original_gui import OriginalVelocityApp
    parser = argparse.ArgumentParser()
    parser.add_argument('--demo', action='store_true')
    parser.add_argument('--data-dir', type=Path)
    parser.add_argument('--self-test-output', type=Path)
    args = parser.parse_args()
    if args.self_test_output:
        from test_original_gui import run
        return run(args.self_test_output)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
    kernel.CreateMutexW.restype = ctypes.c_void_p
    kernel.CloseHandle.argtypes = [ctypes.c_void_p]
    handle = kernel.CreateMutexW(None, False, 'Local\\VelocityConsoleInstance')
    if not handle or ctypes.get_last_error() == 183:
        if handle:
            kernel.CloseHandle(handle)
        ctypes.windll.user32.MessageBoxW(None, 'Velocity is already running.', 'Velocity', 0x40)
        return 0
    app = None
    try:
        root = tk.Tk()
        app = OriginalVelocityApp(root, args.data_dir, args.demo)
        root.mainloop()
    finally:
        if app and not app.closing:
            app.close()
        kernel.CloseHandle(handle)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
