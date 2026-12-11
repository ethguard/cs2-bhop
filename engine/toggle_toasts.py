"""Short, nonactivating notifications for actual feature toggle changes."""
import math
import os
import time

LABELS = {'enabled': 'Bhop', 'edgejump_enabled': 'Edge jump',
          'speed_overlay': 'Speed indicator', 'watermark_enabled': 'Watermark',
          'watermark_gif': 'Watermark GIF'}


class ToastState:
    DURATION = 2.2

    def __init__(self, values):
        self.previous = {key: bool(values[key]) for key in LABELS}
        self.message = None
        self.enabled = False
        self.started = -math.inf

    def observe(self, values, now):
        for key, label in LABELS.items():
            value = bool(values[key])
            if value != self.previous[key]:
                self.message = label + (' enabled' if value else ' disabled')
                self.enabled = value
                self.started = now
            self.previous[key] = value

    def opacity(self, now):
        age = now - self.started
        if not self.message or not 0 <= age < self.DURATION:
            return 0.
        ramp = min(1., age / .14, (self.DURATION - age) / .4)
        return ramp * ramp * (3 - 2 * ramp)


class ToggleToasts:
    def __init__(self, root, overlay, settings, foreground_pid, user32, bounds):
        self.root, self.overlay, self.settings = root, overlay, settings
        self.foreground_pid, self.user32, self.bounds = foreground_pid, user32, bounds
        self.state = ToastState(settings.snapshot())
        self.process_id = None
        self.suspended = False
        self.closed = False
        self.drawn = None
        self.job = root.after(16, self.tick)

    def tick(self):
        self.job = None
        if self.closed:
            return
        now = time.perf_counter()
        self.state.observe(self.settings.snapshot(), now)
        opacity = self.state.opacity(now)
        focused = self.foreground_pid()
        allowed = focused == os.getpid() or (self.process_id is not None and focused == self.process_id)
        if opacity <= 0 or not allowed or self.suspended:
            self.overlay.hide()
        else:
            if self.drawn != self.state.message:
                self.drawn = self.state.message
                c = self.overlay.canvas
                c.delete('all')
                c.create_rectangle(1, 1, 285, 47, fill='#111318', outline='#353942')
                color = '#92d4b3' if self.state.enabled else '#b6b9c3'
                c.create_rectangle(1, 1, 3, 47, fill=color, outline='')
                c.create_text(16, 24, anchor='w', text=self.drawn,
                              fill='#eeeeee', font=('Segoe UI', 10))
            self.overlay.window.attributes('-alpha', opacity)
            bounds = self.bounds() or (0, 0, self.user32.GetSystemMetrics(0), self.user32.GetSystemMetrics(1))
            self.overlay.show(bounds[0] + 14 - round((1 - opacity) * 8), bounds[1] + 14)
        self.job = self.root.after(16, self.tick)

    def close(self):
        self.closed = True
        if self.job is not None:
            self.root.after_cancel(self.job)
            self.job = None
        self.overlay.hide()
