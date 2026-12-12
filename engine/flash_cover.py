"""Screen-based bright-frame cover. Detection is heuristic and reactive."""
import ctypes as C
from ctypes import wintypes as W
import json
from pathlib import Path
import queue
import sys
import threading
import time
import tkinter as tk
from tkinter import colorchooser, filedialog

from alpha_speed import BitmapInfo, BitmapHeader, function


class ScreenSampler:
    """Downsample the game client into a reusable 32 by 18 GDI bitmap."""
    def __init__(self):
        self.user = C.WinDLL('user32', use_last_error=True)
        self.gdi = C.WinDLL('gdi32', use_last_error=True)
        self.kernel = C.WinDLL('kernel32', use_last_error=True)
        p = C.c_void_p
        function(self.user, 'GetForegroundWindow', p, [])
        function(self.user, 'GetWindowThreadProcessId', W.DWORD, [p, C.POINTER(W.DWORD)])
        function(self.user, 'GetClientRect', W.BOOL, [p, C.POINTER(W.RECT)])
        function(self.user, 'ClientToScreen', W.BOOL, [p, C.POINTER(W.POINT)])
        function(self.user, 'GetDC', p, [p])
        function(self.user, 'ReleaseDC', C.c_int, [p, p])
        function(self.kernel, 'OpenProcess', p, [W.DWORD, W.BOOL, W.DWORD])
        function(self.kernel, 'QueryFullProcessImageNameW', W.BOOL,
                 [p, W.DWORD, W.LPWSTR, C.POINTER(W.DWORD)])
        function(self.kernel, 'CloseHandle', W.BOOL, [p])
        function(self.gdi, 'CreateCompatibleDC', p, [p])
        function(self.gdi, 'CreateDIBSection', p,
                 [p, C.POINTER(BitmapInfo), W.UINT, C.POINTER(p), p, W.DWORD])
        function(self.gdi, 'SelectObject', p, [p, p])
        function(self.gdi, 'DeleteObject', W.BOOL, [p])
        function(self.gdi, 'DeleteDC', W.BOOL, [p])
        function(self.gdi, 'StretchBlt', W.BOOL,
                 [p, C.c_int, C.c_int, C.c_int, C.c_int, p,
                  C.c_int, C.c_int, C.c_int, C.c_int, W.DWORD])
        function(self.gdi, 'GdiFlush', W.BOOL, [])
        self.screen = self.user.GetDC(None)
        self.dc = self.gdi.CreateCompatibleDC(self.screen)
        self.bits = p()
        info = BitmapInfo()
        info.header = BitmapHeader(C.sizeof(BitmapHeader), 32, -18, 1, 32, 0,
                                   32 * 18 * 4, 0, 0, 0, 0)
        self.bitmap = self.gdi.CreateDIBSection(self.screen, C.byref(info), 0,
                                              C.byref(self.bits), None, 0)
        self.old = None
        if not self.screen or not self.dc or not self.bitmap:
            self.close()
            raise OSError('Screen capture initialization failed')
        self.old = self.gdi.SelectObject(self.dc, self.bitmap)

    def sample(self):
        window = self.user.GetForegroundWindow()
        pid = W.DWORD()
        self.user.GetWindowThreadProcessId(window, C.byref(pid))
        handle = self.kernel.OpenProcess(0x1000, False, pid.value)
        if not handle:
            return None
        try:
            name = C.create_unicode_buffer(32768)
            size = W.DWORD(len(name))
            if not self.kernel.QueryFullProcessImageNameW(handle, 0, name, C.byref(size)):
                return None
            if Path(name.value).name.lower() != 'cs2.exe':
                return None
        finally:
            self.kernel.CloseHandle(handle)
        rect, origin = W.RECT(), W.POINT(0, 0)
        if not self.user.GetClientRect(window, C.byref(rect)):
            return None
        if not self.user.ClientToScreen(window, C.byref(origin)):
            return None
        width, height = rect.right, rect.bottom
        if width < 100 or height < 100:
            return None
        if not self.gdi.StretchBlt(self.dc, 0, 0, 32, 18, self.screen,
                                   origin.x, origin.y, width, height, 0x00CC0020):
            raise OSError('Screen capture failed')
        self.gdi.GdiFlush()
        data = C.string_at(self.bits, 32 * 18 * 4)
        white = sum(min(data[i:i + 3]) >= 238 for i in range(0, len(data), 4)) / 576
        return (origin.x, origin.y, width, height), white

    def close(self):
        if self.old:
            self.gdi.SelectObject(self.dc, self.old)
            self.old = None
        if self.bitmap:
            self.gdi.DeleteObject(self.bitmap)
            self.bitmap = None
        if self.dc:
            self.gdi.DeleteDC(self.dc)
            self.dc = None
        if self.screen:
            self.user.ReleaseDC(None, self.screen)
            self.screen = None


class FlashCover:
    def __init__(self, root, settings_path, log):
        self.root, self.path, self.log = root, Path(settings_path), log
        self.closed = False
        self.stop = threading.Event()
        self.enabled = threading.Event()
        self.results = queue.Queue(maxsize=1)
        self.color, self.image_path = '#151515', ''
        self.panel = None
        self.photo = None
        self.visible = False
        self.last_rect = None
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes('-topmost', True)
        self.window.configure(bg=self.color)
        self.label = tk.Label(self.window, bg=self.color, borderwidth=0)
        self.label.pack(fill='both', expand=True)
        self.window.update_idletasks()
        user = C.WinDLL('user32', use_last_error=True)
        function(user, 'GetParent', C.c_void_p, [C.c_void_p])
        function(user, 'GetWindowLongPtrW', C.c_ssize_t, [C.c_void_p, C.c_int])
        function(user, 'SetWindowLongPtrW', C.c_ssize_t,
                 [C.c_void_p, C.c_int, C.c_ssize_t])
        function(user, 'SetWindowDisplayAffinity', W.BOOL, [C.c_void_p, W.DWORD])
        function(user, 'SetWindowPos', W.BOOL,
                 [C.c_void_p, C.c_void_p, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT])
        self.user = user
        self.hwnd = user.GetParent(self.window.winfo_id()) or self.window.winfo_id()
        style = user.GetWindowLongPtrW(self.hwnd, -20)
        user.SetWindowLongPtrW(self.hwnd, -20, style | 0x80000 | 0x20 | 0x08000000 | 0x80)
        self.supported = (sys.getwindowsversion().build >= 19041
                          and bool(user.SetWindowDisplayAffinity(self.hwnd, 0x11)))
        try:
            values = json.loads(self.path.read_text(encoding='utf-8'))
            color = values.get('color', self.color)
            self.window.winfo_rgb(color)
            self.color = color
            self.image_path = str(values.get('image', ''))
            if values.get('enabled') is True and self.supported:
                self.enabled.set()
        except (OSError, ValueError, TypeError, AttributeError, tk.TclError):
            pass
        self.apply_appearance()
        self.worker = threading.Thread(target=self.monitor, name='Flash brightness', daemon=True)
        self.worker.start()
        self.timer = root.after(16, self.tick)
        root.bind('<Destroy>', self.on_destroy, add='+')

    def on_destroy(self, event):
        if event.widget is self.root:
            self.close()

    def save(self):
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix('.tmp')
            temporary.write_text(json.dumps({'enabled': self.enabled.is_set(),
                                            'color': self.color, 'image': self.image_path}),
                                 encoding='utf-8')
            temporary.replace(self.path)
        except OSError as error:
            self.log('Flash cover settings could not be saved: ' + str(error))

    def publish(self, value):
        try:
            self.results.get_nowait()
        except queue.Empty:
            pass
        self.results.put_nowait((time.monotonic(), value))

    def monitor(self):
        sampler = None
        try:
            while not self.stop.wait(.033):
                if not self.enabled.is_set():
                    self.publish(None)
                    if sampler:
                        sampler.close()
                        sampler = None
                    continue
                if sampler is None:
                    sampler = ScreenSampler()
                self.publish(sampler.sample())
        except Exception as error:
            self.enabled.clear()
            self.publish(('error', str(error)))
        finally:
            if sampler:
                sampler.close()

    def tick(self):
        if self.closed:
            return
        now = time.monotonic()
        try:
            stamp, result = self.results.get_nowait()
            self.latest = stamp, result
        except queue.Empty:
            stamp, result = getattr(self, 'latest', (0, None))
        if result and result[0] == 'error':
            self.log('Flash cover stopped: ' + result[1])
            self.latest = (0, None)
            result = None
        show = False
        if self.enabled.is_set() and result and now - stamp < .2:
            rect, white = result
            if white >= .90 or (self.visible and white >= .65):
                show = True
                if rect != self.last_rect:
                    self.last_rect = rect
                    self.window.geometry(f'{rect[2]}x{rect[3]}{rect[0]:+d}{rect[1]:+d}')
        if show:
            # SWP_NOACTIVATE preserves the game's foreground window and inputs.
            self.user.SetWindowPos(self.hwnd, C.c_void_p(-1), 0, 0, 0, 0, 0x53)
        else:
            self.window.withdraw()
        self.visible = show
        self.timer = self.root.after(16, self.tick)

    def apply_appearance(self):
        self.photo = None
        if self.image_path:
            try:
                if Path(self.image_path).stat().st_size > 16 * 1024 * 1024:
                    raise ValueError('Choose an image smaller than 16 MB')
                photo = tk.PhotoImage(master=self.root, file=self.image_path)
                factor = max(1, (max(photo.width(), photo.height()) + 1023) // 1024)
                self.photo = photo.subsample(factor)
            except (OSError, ValueError, tk.TclError) as error:
                self.log('Flash cover image unavailable: ' + str(error))
                self.image_path = ''
        self.window.configure(bg=self.color)
        self.label.configure(bg=self.color, image=self.photo or '')

    def open_settings(self):
        if self.panel and self.panel.winfo_exists():
            self.panel.lift()
            return
        panel = self.panel = tk.Toplevel(self.root)
        panel.title('Flash cover')
        panel.configure(bg='#111111')
        panel.resizable(False, False)
        enabled = tk.BooleanVar(value=self.enabled.is_set())
        def toggle():
            if enabled.get() and self.supported:
                self.enabled.set()
            else:
                self.enabled.clear()
                enabled.set(False)
            self.save()
        options = dict(bg='#111111', fg='#eeeeee')
        tk.Checkbutton(panel, text='Cover bright white frames', variable=enabled,
                       command=toggle, selectcolor='#333333', activebackground='#222222',
                       activeforeground='white', **options).pack(anchor='w', padx=18, pady=14)
        def color():
            chosen = colorchooser.askcolor(self.color, parent=panel)[1]
            if chosen:
                self.color = chosen
                self.apply_appearance()
                self.save()
        def image():
            chosen = filedialog.askopenfilename(parent=panel, filetypes=[('Images', '*.png *.gif')])
            if chosen:
                self.image_path = chosen
                self.apply_appearance()
                self.save()
        def clear():
            self.image_path = ''
            self.apply_appearance()
            self.save()
        for label, callback in [('Choose color', color), ('Choose picture', image), ('Clear picture', clear)]:
            tk.Button(panel, text=label, command=callback, bg='#222222', fg='white',
                      relief='flat', padx=10, pady=7).pack(fill='x', padx=18, pady=4)
        text = ('Screen detection can also trigger on bright scenes.\n'
                'The first bright frame may still be visible.\n'
                'Use borderless or windowed mode.\nPictures are centered on the selected background.')
        if not self.supported:
            text = 'Screen capture exclusion is unavailable. Flash cover is disabled.'
        tk.Label(panel, text=text, justify='left', wraplength=320, **options).pack(padx=18, pady=16)

    def close(self):
        if self.closed:
            return
        self.closed = True
        self.stop.set()
        self.enabled.clear()
        self.root.after_cancel(self.timer)
        self.window.destroy()
        if self.panel and self.panel.winfo_exists():
            self.panel.destroy()

