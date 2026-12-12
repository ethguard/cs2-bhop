"""Original Python dashboard connected to the current movement backend."""
import queue
import threading
import time
from pathlib import Path
import os

from botox_ui import BotoxVelocityApp, MovementOverlays, DIM, PURPLE, WHITE
from bhop_core import BhopWorker
from movement_process import MovementProcess
from hud_editor import HudEditor
from map_feed import MapFeed
from polished_controls import PolishedControls
import velocity_gui
velocity_gui.ACCENT=PURPLE


class OriginalVelocityApp(PolishedControls, BotoxVelocityApp):
    def __init__(self, root, data_dir=None, demo=False):
        self.editing_event = threading.Event()
        self.editor = None
        self.map_feed = None
        self.flash_cover = None
        self.assist_status = {'edgejump': 'Waiting for connection'}
        super().__init__(root, data_dir, demo)
        root.bind('<Escape>', self.escape)
        try:
            from flash_cover import FlashCover
            self.flash_cover = FlashCover(root, self.settings.path.parent / 'flash-cover.json', self.logs.append)
        except Exception as error:
            self.logs.append('Flash cover unavailable: ' + str(error))
        if not demo:
            data = data_dir or Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'Velocity'
            self.map_feed = MapFeed(data)
            self.map_feed.start()
            self.logs.append(self.map_feed.note)

    def make_hud(self, root):
        hud = MovementOverlays(root, self.settings)
        self.editor = HudEditor(root, hud, self.settings, self.editor_event, self.editing_event)
        return hud

    def editor_event(self, kind, value):
        if kind == 'hud_editing':
            if self.thread and hasattr(self.thread,'sync'):self.thread.sync()
            if value:
                self.status = 'Drag the speed number or watermark. Esc saves.'
                self.root.iconify()
            elif not self.closing:
                self.root.deiconify()
                self.root.lift()
                self.status = 'HUD layout saved'
                self.draw()
        elif kind == 'log':
            self.logs.append(str(value))

    def edit_hud(self):
        self.root.unbind('<KeyPress>')
        self.editor.sample = self.sample
        try:
            self.editor.start()
        except Exception as error:
            self.status = 'HUD editor unavailable: ' + str(error)
            self.draw()

    def escape(self, event=None):
        if self.editor.active:
            self.editor.stop()
        else:
            self.root.iconify()
        return 'break'

    def draw_movement(self):
        values = self.settings.snapshot()
        self.group(126,50,295,218,'Bunny hop')
        self.check(140,111,'Enabled','enabled')
        self.text(140,143,'Hold Space to hop',9,DIM)
        self.button(140,168,267,34,'Disconnect' if self.running else 'Connect to CS2',self.connect,primary=True)
        self.text(140,239,'Toggle  '+self.key_name(values['toggle_key']),8,DIM)
        self.group(433,50,303,218,'Velocity')
        self.text(451,106,'no signal',8,DIM,tags='ground')
        self.canvas.create_text(451,155,text='-',fill=WHITE,font=('Bahnschrift',40,'bold'),anchor='w',tags='speed')
        self.text(690,165,'u/s',9,DIM)
        self.text(451,225,'Peak',8,DIM);self.text(496,225,'-',10,WHITE,tags='peak')
        self.text(577,225,'Takeoff',8,DIM);self.text(643,225,'-',10,WHITE,tags='takeoff')
        self.group(126,282,295,268,'Edge jump')
        self.check(140,343,'Enabled','edgejump_enabled')
        self.text(140,380,'Walk off a ledge to jump.',9,DIM)
        self.text(140,404,'Release Space while using edge jump.',8,DIM)
        self.button(140,430,267,31,'Toggle key  '+self.key_name(values['edgejump_key']),lambda:self.bind_key('edgejump_key'))
        self.text(140,499,self.assist_status['edgejump'] if values['edgejump_enabled'] else 'Disabled',8,DIM,width=260,tags='edgejump_status')
        self.group(433,282,303,268,'Speed history')
        self.update_telemetry()

    def draw_display(self):
        self.group(126,50,295,265,'Speed indicator')
        self.check(140,110,'Enabled','speed_overlay')
        self.slider(140,151,267,'Number size','velocity_font_size',' pt')
        self.slider(140,211,267,'Horizontal','velocity_x')
        self.slider(140,271,267,'Vertical','velocity_y')
        self.group(433,50,303,500,'Watermark')
        self.check(447,110,'Enabled','watermark_enabled')
        self.check(447,143,'Animated GIF','watermark_gif')
        variant=self.settings.snapshot()['watermark_gif_type']
        self.button(447,165,275,30,'GIF: '+('Original' if variant==0 else 'Alternate'),self.cycle_gif)
        self.slider(447,222,275,'GIF size','watermark_gif_size',' px')
        self.slider(447,287,275,'Horizontal','watermark_x')
        self.slider(447,352,275,'Vertical','watermark_y')
        self.button(447,415,275,34,'Drag HUD elements',self.edit_hud,primary=True)
        self.button(447,463,275,30,'Reset positions and size',self.reset_overlay)
        self.group(126,330,295,220,'Flash cover')
        self.button(140,383,267,34,'Flash cover settings',self.open_flash_cover)
        self.text(140,440,'Color or picture over bright frames',8,DIM)
        self.text(140,465,'Screen detection; borderless mode',8,DIM)

    def open_flash_cover(self):
        if self.flash_cover:
            self.flash_cover.open_settings()
        else:
            self.status = 'Flash cover unavailable; see Activity'
            self.draw()

    def draw_keybinds(self):
        self.group(126, 50, 610, 500, 'keybinds')
        values = self.settings.snapshot()
        controls = [('toggle bunny hop', 'toggle_key'), ('exit application', 'exit_key'),
                    ('toggle edge jump', 'edgejump_key')]
        for i, (label, key) in enumerate(controls):
            y = 103 + i * 92
            self.text(145, y, label, 8, DIM)
            self.button(145, y + 20, 280, 29, self.key_name(values[key]).lower(),
                        lambda k=key: self.bind_key(k))
        self.text(145, 509, 'select a button, then press a key; Esc cancels', 8, DIM)

    def bind_key(self, key):
        self.status = 'Press a key in this window; Escape cancels.'
        self.draw()
        def capture(event):
            self.root.unbind('<KeyPress>')
            if event.keysym == 'Escape':
                self.status = 'Keybind unchanged'
            else:
                code = event.keycode
                values = self.settings.snapshot()
                conflicts = [values[k] for k in ('toggle_key', 'exit_key', 'edgejump_key') if k != key]
                if code == 32 or code in conflicts or not 1 <= code <= 255:
                    self.status = 'Choose a key other than Space or another control.'
                else:
                    self.settings.update(**{key: code})
                    self.status = 'Keybind saved'
            self.draw()
            return 'break'
        self.root.bind('<KeyPress>', capture)

    def connect(self):
        if self.demo:
            self.status = 'Demo preview - live connection disabled'
        elif self.running:
            self.stop.set()
            self.status = 'Disconnecting.'
        else:
            self.assist_status = {'edgejump': 'Waiting for player'}
            self.sample = None
            self.history.clear()
            self.peak = self.takeoff = 0
            self.previous_ground = None
            self.status = 'Connecting to CS2...'
            self.thread=MovementProcess(self.events,self.settings,self.map_feed,self.editing_event)
            self.stop=self.thread.stop
            self.thread.start()
        self.draw()

    def tick(self):
        if self.closing:
            return
        if self.thread and hasattr(self.thread,'sync'):self.thread.sync()
        # Let the original event loop keep handling telemetry and connection state.
        pending = []
        for _ in range(400):
            try:
                kind, value = self.events.get_nowait()
            except queue.Empty:
                break
            if kind in self.assist_status:
                self.assist_status[kind] = str(value)
                self.canvas.itemconfigure(kind + '_status', text=str(value))
            elif kind in ('edgejump_enabled','enabled'):
                self.sync_toggles()
            else:
                pending.append((kind, value))
        for event in pending:
            self.events.put(event)
        super().tick()

    def render_frame(self):
        if self.closing:
            return
        self.editor.sample = self.sample
        self.hud.feature_status = self.assist_status
        if self.editor.active:
            self.root.after(16, self.render_frame)
        else:
            super().render_frame()

    def close(self):
        if self.flash_cover:
            self.flash_cover.close()
        self.stop.set()
        self.closing = True
        self.hud.toasts.close()
        self.editor.stop()
        if self.map_feed:
            self.map_feed.close()
            self.map_feed = None
        super().close()

