"""Botox default menu and watermark styling adapted for Velocity's external UI.

Reference assets and palette: Botox (MIT). See assets/BOTOX-LICENSE.txt.
No game hooks or unrelated features from the donor project are imported.
"""
import ctypes
from ctypes import wintypes
import math
from pathlib import Path
import time
import tkinter as tk

from bhop_core import user32, foreground_process_id, OVERLAY_LIMITS, DEFAULT_SETTINGS
from display_motion import gif_delays, GifTimeline, overlay_position
from alpha_speed import AlphaSpeedWindow
from toggle_toasts import ToggleToasts
from speed_style import SpeedTint
from velocity_gui import VelocityApp, rounded

BLACK = '#0a0a0a'
CHILD = '#0f0f0f'
BAND = '#191919'
LINE = '#323232'
WHITE = '#eeeeee'
DIM = '#808080'
PURPLE = '#8163fb'
CLEAR = '#010203'
ASSETS = Path(__file__).resolve().parent / 'assets'


class AnimatedGif:
    _sources = {}

    def __init__(self, master, path, height=28):
        key = (master.tk, str(path))
        if key not in self._sources:
            timeline = GifTimeline(gif_delays(path))
            data = Path(path).read_bytes()
            originals = [tk.PhotoImage(master=master, data=data, format=f'gif -index {i}')
                         for i in range(len(timeline.delays))]
            self._sources[key] = (timeline, originals, time.perf_counter())
        self.timeline, originals, self.started = self._sources[key]
        # Reuse decoded frames and the animation clock when changing size.
        self.frames = [frame.subsample(max(1, math.ceil(frame.height()/height))) for frame in originals]

    def frame(self, now):
        return self.frames[self.timeline.frame_at(now - self.started)]


class OverlayWindow:
    def __init__(self, root, width, height):
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes('-topmost', True)
        self.window.attributes('-transparentcolor', CLEAR)
        self.canvas = tk.Canvas(self.window, width=width, height=height, bg=CLEAR, highlightthickness=0)
        self.canvas.pack()
        self.window.update_idletasks()
        self.hwnd = user32.GetParent(self.window.winfo_id()) or self.window.winfo_id()
        user32.GetWindowLongW.argtypes = (ctypes.c_void_p, ctypes.c_int)
        user32.SetWindowLongW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_long)
        style = user32.GetWindowLongW(self.hwnd, -20)
        user32.SetWindowLongW(self.hwnd, -20, style | 0x20 | 0x80 | 0x80000 | 0x08000000)
        self.width, self.height = width, height
        self.position = None
        self.visible = False

    def show(self, x, y):
        position = (x, y)
        reposition = position != self.position or not self.visible
        if not self.visible:
            self.window.deiconify()
            self.visible = True
        if reposition:
            # Native signed coordinates also support a monitor left of primary.
            self.window.geometry(f'{self.width}x{self.height}')
            self.window.update_idletasks()
            user32.SetWindowPos.argtypes = (ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                                           ctypes.c_int, ctypes.c_int, ctypes.c_uint)
            user32.SetWindowPos(self.hwnd, None, x, y, self.width, self.height, 0x0014)
            self.position = position

    def resize(self, width, height):
        if (width, height) != (self.width, self.height):
            self.width, self.height = width, height
            self.canvas.configure(width=width, height=height)
            self.position = None

    def hide(self):
        if self.visible:
            self.window.withdraw()
            self.visible = False


class MovementOverlays:
    def __init__(self, root, settings):
        self.last_bounds = None
        self.settings = settings
        self.speed = AlphaSpeedWindow(root, 300, 120)
        self.watermark = OverlayWindow(root, 362, 40)
        self.features = OverlayWindow(root, 286, 48)
        self.feature_status = {}
        self.window = self.speed.window
        self.font_size = 28
        self.speed_tint = SpeedTint()
        self.gif_cache = {}
        self.last_watermark_text = None
        self.watermark_image = None
        self.last_watermark_frame = None
        self.captured_takeoff = 0
        self.previous_ground = None
        self.last_sample_time = None
        self.watermark_layout = None
        self.make_watermark()
        self.toasts = ToggleToasts(root, self.features, settings, foreground_process_id, user32, lambda: self.last_bounds)

    def make_watermark(self):
        c = self.watermark.canvas
        values = self.settings.snapshot()
        size = values['watermark_gif_size'] if values['watermark_gif'] else 0
        height = max(29, size) + 10
        left = size + 8 if size else 3
        self.watermark.resize(left + 323, height)
        c.delete('all')
        top = (height-29)//2
        rounded(c, left, top, 320, 29, 5, fill=BAND, outline=LINE)
        self.gif_item = c.create_image(size//2+2, height//2)
        c.create_text(left+13, height//2, text='velocity', fill=WHITE, font=('Verdana', 8, 'bold'), anchor='w')
        self.wm_info = c.create_text(left+71, height//2, text='', fill=PURPLE, font=('Verdana', 8), anchor='w')
        self.last_watermark_text = self.last_watermark_frame = None
        self.watermark_layout = (values['watermark_gif'], values['watermark_gif_size'])

    def get_gif(self, index, size):
        key = (index, size)
        if key not in self.gif_cache:
            # Keep bounded memory while dragging the size control.
            if len(self.gif_cache) >= 3:
                del self.gif_cache[next(iter(self.gif_cache))]
            name = ('kamibebra_gif_original.gif', 'kamibebra_gif_shit.gif')[index]
            self.gif_cache[key] = AnimatedGif(self.watermark.window, ASSETS / name, height=size)
        return self.gif_cache[key]

    def hide(self):
        self.speed.hide()
        self.watermark.hide()
        self.previous_ground = None
        self.last_sample_time = None

    def update(self, sample, speed_enabled, edit_bounds=None):
        now = time.perf_counter()
        editing = edit_bounds is not None
        self.toasts.suspended = editing
        if sample and sample.get("process_id"):
            self.toasts.process_id = sample["process_id"]
        valid = editing or (sample is not None and sample.get('speed') is not None and sample.get('focused')
                 and 0 <= now - sample.get('time', 0) < .6
                 and sample.get('process_id') == foreground_process_id())
        if not valid:
            self.hide()
            return
        if editing:
            x,y,width,height=edit_bounds
            rect=wintypes.RECT(0,0,width,height);origin=wintypes.POINT(x,y)
        else:
            rect = wintypes.RECT()
            user32.GetClientRect.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.RECT))
            user32.ClientToScreen.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.POINT))
            hwnd = user32.GetForegroundWindow()
            origin = wintypes.POINT(0, 0)
            if not user32.GetClientRect(hwnd, ctypes.byref(rect)) or not user32.ClientToScreen(hwnd, ctypes.byref(origin)):
                self.hide();return
            if rect.right < 300 or rect.bottom < 220:
                self.hide();return
        self.last_bounds=(origin.x,origin.y,rect.right,rect.bottom)
        if sample['time'] != self.last_sample_time:
            if self.previous_ground is True and sample['grounded'] is False:
                self.captured_takeoff = sample.get('raw_speed', sample['speed'])
            self.previous_ground = sample['grounded']
            self.last_sample_time = sample['time']
        values = self.settings.snapshot()
        self.font_size = values['velocity_font_size']
        self.speed_tint.observe(sample.get('raw_speed',sample['speed']),sample['time'])
        if speed_enabled or editing:
            value = f"{sample['speed']:.0f}"
            self.speed.render(value, self.font_size, self.speed_tint.step(now))
            self.speed.show(*overlay_position((origin.x, origin.y), (rect.right, rect.bottom),
                                             (self.speed.width, self.speed.height),
                                             (values['velocity_x'], values['velocity_y'])))
        else:
            self.speed.hide()
        if values['watermark_enabled'] or editing:
            if self.watermark_layout != (values['watermark_gif'], values['watermark_gif_size']):
                self.make_watermark()
            info = f" | {'HUD edit' if editing else 'external'} | {sample['speed']:.0f} u/s | {time.strftime('%H:%M:%S')}"
            if info != self.last_watermark_text:
                self.watermark.canvas.itemconfigure(self.wm_info, text=info)
                self.last_watermark_text = info
            if values['watermark_gif']:
                animation = self.get_gif(values['watermark_gif_type'], values['watermark_gif_size'])
                frame = animation.frame(now)
                if frame is not self.last_watermark_frame:
                    self.watermark.canvas.itemconfigure(self.gif_item, image=frame)
                    self.last_watermark_frame = frame
            else:
                self.watermark.canvas.itemconfigure(self.gif_item, image='')
                self.last_watermark_frame = None
            self.watermark.show(*overlay_position((origin.x, origin.y), (rect.right, rect.bottom),
                                                 (self.watermark.width, self.watermark.height),
                                                 (values['watermark_x'], values['watermark_y'])))
        else:
            self.watermark.hide()



class BotoxVelocityApp(VelocityApp):
    def __init__(self, root, data_dir=None, demo=False):
        self.preview_gifs = {}
        self.editor_widgets = []
        self.save_job = None
        self.preview_image = None
        self.search_widget = None
        self.search_text = tk.StringVar(master=root)
        self.search_text.trace_add('write', self.search_changed)
        super().__init__(root, data_dir, demo)
        root.geometry('750x590')
        self.canvas.configure(width=750, height=590, bg=BLACK)
        self.preview_animation()

    def make_hud(self, root):
        return MovementOverlays(root, self.settings)

    def text(self, x, y, text, size=9, color=WHITE, weight='normal', **kw):
        return self.canvas.create_text(x, y, text=text, fill=color, font=('Verdana', size, weight),
                                       anchor=kw.pop('anchor', 'w'), **kw)

    def button(self, x, y, w, h, label, command, primary=False, tag=None):
        tag = tag or f'button_{x}_{y}'
        rounded(self.canvas, x, y, w, h, 3, fill=BAND, outline=LINE, tags=tag)
        if primary:
            self.canvas.create_line(x+4, y+h-1, x+w-4, y+h-1, fill=PURPLE, tags=tag)
        self.text(x+w/2, y+h/2, label, 8, PURPLE if primary else WHITE, anchor='center', tags=tag)
        self.canvas.tag_bind(tag, '<Button-1>', lambda e: command())
        self.canvas.tag_bind(tag, '<Enter>', lambda e: self.canvas.configure(cursor='hand2'))
        self.canvas.tag_bind(tag, '<Leave>', lambda e: self.canvas.configure(cursor=''))

    def check(self, x, y, label, key):
        tag = 'check_' + key
        enabled = self.settings.snapshot()[key]
        rounded(self.canvas, x, y-6, 12, 12, 2, fill=PURPLE if enabled else BAND, outline=LINE, tags=tag)
        if enabled:
            self.canvas.create_line(x+3, y, x+5, y+2, x+9, y-3, fill=WHITE, width=1, tags=tag)
        self.text(x+21, y, label, 8, WHITE if enabled else DIM, tags=tag)
        self.canvas.tag_bind(tag, '<Button-1>', lambda e: self.change(key))

    def group(self, x, y, w, h, title):
        rounded(self.canvas, x, y, w, h, 3, fill=CHILD, outline=LINE)
        rounded(self.canvas, x+1, y+1, w-2, 25, 2, fill=BAND, outline='')
        self.text(x+12, y+13, title, 8, WHITE, 'bold')
        self.canvas.create_line(x+1, y+26, x+w-1, y+26, fill='#292929')

    def search_changed(self, *_):
        if not hasattr(self, 'canvas'):return
        query = self.search_text.get().strip().lower()
        if query=='search':query=''
        for key, labels in {'enabled':'bunny hop movement space', 'speed_overlay':'velocity speed indicator',
                            'edgejump_enabled':'edge jump ledge', 'watermark_enabled':'watermark', 'watermark_gif':'watermark gif animation'}.items():
            self.canvas.itemconfigure('check_'+key, state='normal' if not query or query in labels else 'hidden')

    def draw(self):
        c = self.canvas
        for widget in self.editor_widgets:widget.destroy()
        self.editor_widgets.clear()
        c.delete('all')
        for widget in (self.search_widget, getattr(self, 'log_box', None)):
            if widget is not None:widget.destroy()
        self.search_widget = None
        self.log_box = None
        rounded(c, 1, 1, 748, 588, 5, fill=BLACK, outline=LINE)
        rounded(c, 2, 2, 746, 34, 4, fill=BAND, outline='')
        self.text(375, 18, 'Velocity', 10, WHITE, 'bold', anchor='center')
        c.create_line(2, 36, 748, 36, fill=LINE)
        rounded(c,12,45,100,28,6,fill=CHILD,outline=LINE)
        if not self.search_text.get():self.search_text.set('Search')
        self.search_widget = tk.Entry(c, textvariable=self.search_text, bg=BAND, fg=DIM,
                                      insertbackground=PURPLE, relief='flat', font=('Segoe UI', 9))
        self.search_widget.configure(bg=CHILD)
        self.search_widget.bind('<FocusIn>',lambda e:self.search_text.set('') if self.search_text.get()=='Search' else None)
        self.search_widget.bind('<FocusOut>',lambda e:self.search_text.set('Search') if not self.search_text.get() else None)
        c.create_window(17, 58, window=self.search_widget, width=94, height=23)
        # Entry position uses its center so the search field stays inside the tab strip.
        c.coords(c.find_all()[-1], 62, 58)
        for i, (label, page) in enumerate((('Movement', 'Movement'), ('Indicators', 'Display'),
                                          ('Keybinds', 'Keybinds'), ('Activity', 'Activity'))):
            self.button(12, 84+i*35, 100, 28, label, lambda p=page:self.navigate(p), primary=self.page==page, tag='nav_'+page)
        before = set(c.find_all())
        if self.page == 'Activity':self.draw_activity()
        elif self.page == 'Display':self.draw_display()
        elif self.page == 'Keybinds':self.draw_keybinds()
        else:self.draw_movement()
        for item in set(c.find_all())-before:c.addtag_withtag('content', item)
        rounded(c, 2, 566, 746, 22, 3, fill=BAND, outline='')
        c.create_line(2, 566, 748, 566, fill=LINE)
        c.create_oval(12, 575, 17, 580, fill=self.status_color, outline='', tags='status_dot')
        self.text(24, 577, self.status, 7, DIM, tags='status_text', width=590)
        self.text(736, 577, 'demo' if self.demo else 'velocity', 7, PURPLE, anchor='e')
        self.search_changed()

    def draw_movement(self):
        self.group(126, 50, 295, 218, 'movement')
        self.check(140, 101, 'bunny hop', 'enabled')
        self.text(140, 130, 'hold Space while CS2 is focused', 8, DIM)
        self.button(140, 154, 267, 28, 'disconnect' if self.running else 'connect to CS2', self.connect, primary=True)
        values = self.settings.snapshot()
        self.text(140, 207, 'toggle', 8, DIM)
        self.text(404, 207, self.key_name(values['toggle_key']).lower(), 8, PURPLE, anchor='e')
        self.text(140, 238, 'exit', 8, DIM)
        self.text(404, 238, self.key_name(values['exit_key']).lower(), 8, DIM, anchor='e')
        self.group(433, 50, 303, 218, 'velocity')
        self.text(452, 95, 'no signal', 8, DIM, tags='ground')
        self.canvas.create_text(451, 149, text='—', fill=WHITE, font=('Bahnschrift', 42, 'bold'), anchor='w', tags='speed')
        self.text(684, 159, 'u/s', 10, DIM)
        self.text(451, 216, 'peak', 8, DIM)
        self.text(507, 216, '—', 11, WHITE, tags='peak')
        self.text(581, 216, 'takeoff', 8, DIM)
        self.text(652, 216, '—', 11, WHITE, tags='takeoff')
        self.group(126, 282, 295, 268, 'indicators')
        self.check(140, 331, 'velocity indicator', 'speed_overlay')
        self.check(140, 365, 'watermark', 'watermark_enabled')
        self.check(140, 399, 'watermark GIF', 'watermark_gif')
        variant = values['watermark_gif_type']
        self.button(140, 427, 267, 26, 'GIF: '+('original' if variant==0 else 'alternate'), self.cycle_gif)
        self.text(140, 481, 'windowed / borderless', 8, DIM)
        self.text(140, 508, 'click-through overlays', 8, DIM)
        self.group(433, 282, 303, 268, 'speed history')
        self.update_telemetry()

    def slider(self, x, y, width, label, key, unit='%'):
        value = self.settings.snapshot()[key]
        self.text(x, y, label, 8, DIM)
        self.text(x+width, y, f'{value}{unit}', 8, PURPLE, anchor='e', tags='setting_'+key)
        low, high = OVERLAY_LIMITS[key]
        control = tk.Scale(self.canvas, from_=low, to=high, orient='horizontal',
                           showvalue=False, resolution=1, width=7, sliderlength=12,
                           bd=0, highlightthickness=0, bg=CHILD, activebackground=PURPLE,
                           troughcolor=BAND, relief='flat', length=width)
        control.set(value)
        control.configure(command=lambda raw, k=key, u=unit:self.adjust_overlay(k, int(float(raw)), u))
        self.canvas.create_window(x, y+15, anchor='nw', window=control, width=width, height=22)
        self.editor_widgets.append(control)

    def adjust_overlay(self, key, value, unit):
        self.canvas.itemconfigure('setting_'+key, text=f'{value}{unit}')
        if self.settings.snapshot()[key] == value:return
        self.settings.update_live(**{key:value})
        if self.save_job is not None:self.root.after_cancel(self.save_job)
        self.save_job = self.root.after(250, self.save_overlay)
        self.draw_layout_preview()

    def save_overlay(self):
        self.save_job = None
        self.settings.save()

    def reset_overlay(self):
        self.settings.update(**{key:DEFAULT_SETTINGS[key] for key in OVERLAY_LIMITS})
        self.draw()

    def draw_display(self):
        self.group(126, 50, 295, 265, 'velocity indicator')
        self.check(140, 96, 'enabled', 'speed_overlay')
        self.slider(140, 131, 267, 'number size', 'velocity_font_size', ' pt')
        self.slider(140, 193, 267, 'horizontal position', 'velocity_x')
        self.slider(140, 255, 267, 'vertical position', 'velocity_y')
        self.group(433, 50, 303, 500, 'watermark')
        self.check(447, 96, 'enabled', 'watermark_enabled')
        self.check(447, 126, 'animated GIF', 'watermark_gif')
        variant = self.settings.snapshot()['watermark_gif_type']
        self.button(447, 148, 275, 27, 'GIF: '+('original' if variant==0 else 'alternate'), self.cycle_gif)
        self.slider(447, 199, 275, 'GIF size', 'watermark_gif_size', ' px')
        self.slider(447, 265, 275, 'horizontal position', 'watermark_x')
        self.slider(447, 331, 275, 'vertical position', 'watermark_y')
        self.button(447, 406, 275, 28, 'reset overlay layout', self.reset_overlay)
        self.text(447, 469, '0% = left / top', 8, DIM)
        self.text(447, 494, '100% = right / bottom', 8, DIM)
        self.text(447, 523, 'changes save automatically', 7, PURPLE)
        self.group(126, 330, 295, 220, 'layout preview')
        self.draw_layout_preview()

    def draw_layout_preview(self):
        if self.page != 'Display':return
        c = self.canvas
        c.delete('layout_preview')
        x, y, width, height = 140, 370, 267, 153
        c.create_rectangle(x, y, x+width, y+height, fill='#141820', outline=LINE, tags='layout_preview')
        values = self.settings.snapshot()
        if values['speed_overlay']:
            px, py = overlay_position((x, y), (width, height), (40, 34),
                                      (values['velocity_x'], values['velocity_y']))
            size = max(12, int(values['velocity_font_size']*.45))
            c.create_text(px+20, py+17, text='286', fill='white', font=('Arial', size, 'bold'), tags='layout_preview')
        if values['watermark_enabled']:
            icon = min(55, int(values['watermark_gif_size']*.45)) if values['watermark_gif'] else 0
            wm_width, wm_height = 115+icon, max(16, icon)
            px, py = overlay_position((x, y), (width, height), (wm_width, wm_height),
                                      (values['watermark_x'], values['watermark_y']))
            rounded(c, px+icon, py+(wm_height-16)/2, 115, 16, 2, fill=BAND, outline=LINE, tags='layout_preview')
            c.create_text(px+icon+7, py+wm_height/2, text='velocity | external', fill=PURPLE,
                          font=('Verdana', 6), anchor='w', tags='layout_preview')
            if icon:c.create_image(px+icon/2, py+wm_height/2, tags=('preview_gif','layout_preview'))

    def draw_keybinds(self):
        self.group(126, 50, 610, 500, 'keybinds')
        values = self.settings.snapshot()
        self.text(145, 111, 'toggle bunny hop', 8, DIM)
        self.button(145, 133, 280, 29, self.key_name(values['toggle_key']).lower(), lambda:self.bind_key('toggle_key'))
        self.text(145, 211, 'exit application', 8, DIM)
        self.button(145, 233, 280, 29, self.key_name(values['exit_key']).lower(), lambda:self.bind_key('exit_key'))
        self.text(145, 312, 'select a button, then press a key', 8, DIM)

    def cycle_gif(self):
        value = self.settings.snapshot()['watermark_gif_type']
        self.settings.update(watermark_gif_type=1-value)
        self.draw()

    def preview_animation(self):
        if self.closing:return
        values = self.settings.snapshot()
        if self.page=='Display' and values['watermark_enabled'] and values['watermark_gif']:
            index = values['watermark_gif_type']
            height = min(55, max(8, int(values['watermark_gif_size']*.45)))
            key = (index, height)
            if key not in self.preview_gifs:
                if len(self.preview_gifs) >= 3:
                    del self.preview_gifs[next(iter(self.preview_gifs))]
                name = ('kamibebra_gif_original.gif', 'kamibebra_gif_shit.gif')[index]
                self.preview_gifs[key] = AnimatedGif(self.root, ASSETS / name, height=height)
            frame = self.preview_gifs[key].frame(time.perf_counter())
            self.preview_image = frame
            self.canvas.itemconfigure('preview_gif', image=frame)
        else:
            self.canvas.itemconfigure('preview_gif', image='')
        self.root.after(16, self.preview_animation)

    def draw_activity(self):
        self.group(126, 50, 610, 500, 'activity')
        box = tk.Text(self.canvas, bg=CHILD, fg='#bdbdbd', font=('Consolas', 9),
                      bd=0, highlightthickness=0, wrap='word', padx=8, pady=8)
        box.insert('1.0', '\n\n'.join(self.logs))
        box.configure(state='disabled')
        box.see('end')
        self.canvas.create_window(136, 87, anchor='nw', window=box, width=590, height=451)
        self.log_box = box

    def update_telemetry(self):
        if self.page!='Movement':return
        c = self.canvas
        speed = self.sample.get('speed') if self.sample else None
        c.itemconfigure('speed', text='—' if self.display_speed is None else f'{self.display_speed:.0f}')
        c.itemconfigure('peak', text=f'{self.peak:.0f}' if self.peak else '—')
        c.itemconfigure('takeoff', text=f'{self.takeoff:.0f}' if self.takeoff else '—')
        state = 'no signal' if speed is None else 'grounded' if self.sample['grounded'] else 'airborne'
        c.itemconfigure('ground', text=state, fill=DIM if speed is None else PURPLE)
        c.delete('graph')
        for y in (344, 390, 436, 482):c.create_line(448, y, 721, y, fill='#202020', tags='graph')
        values = list(self.history)
        ceiling = max(350, max((v for v in values if v is not None), default=0)*1.15)
        segment = []
        def plot():
            if len(segment)>=4:c.create_line(*segment, fill=PURPLE, width=1.5, tags='graph')
        for i, value in enumerate(values):
            if value is None:plot();segment=[]
            else:segment.extend((721-(len(values)-1-i)*273/119, 482-value/ceiling*138))
        plot()
        self.text(448, 520, '6 seconds', 7, DIM, tags='graph')
        self.text(721, 520, '20 Hz', 7, DIM, anchor='e', tags='graph')
        if speed is None:self.text(584, 414, 'waiting for movement', 8, DIM, anchor='center', tags='graph')

    def close(self):
        if self.save_job is not None:
            self.root.after_cancel(self.save_job)
            self.save_overlay()
        self.hud.hide()
        super().close()
