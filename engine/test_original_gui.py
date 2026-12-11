"""GUI, HUD and worker lifecycle smoke test without game attachment."""
import json
import tempfile
import threading
import time
from pathlib import Path
import tkinter as tk
import original_gui
import os
import sys
from bhop_core import runtime_home


def run(output):
    app = None
    errors = []
    real_worker = original_gui.MovementProcess
    try:
        with tempfile.TemporaryDirectory() as folder:
            root = tk.Tk()
            root.withdraw()
            root.report_callback_exception = lambda kind, error, tb: errors.append(str(error))
            (Path(folder) / 'settings.json').write_text(json.dumps({'jumpbug_enabled': True, 'jumpbug_key': 86, 'jumpbug_auto': True}))
            app = original_gui.OriginalVelocityApp(root, Path(folder), demo=True)
            for page in ('Movement', 'Display', 'Keybinds', 'Activity'):
                app.navigate(page)
                root.update()
            app.navigate('Movement')
            control=app.toggles['edgejump_enabled']
            before=control.position
            app.change('edgejump_enabled')
            assert app.toggles['edgejump_enabled'] is control, 'Toggle rebuilt the menu instead of animating'
            assert control.position==before and control.target==1., 'Toggle snapped to its destination'
            assert app.settings.snapshot()['edgejump_enabled']
            assert not any('jumpbug' in key for key in app.settings.snapshot())
            toast = app.hud.toasts
            toast.foreground_pid = os.getpid
            toast.state.observe(app.settings.snapshot(), time.perf_counter() - .2)
            toast.root.after_cancel(toast.job)
            toast.tick()
            assert app.hud.features.visible
            assert toast.drawn == 'Edge jump enabled'
            from botox_ui import user32
            assert user32.GetWindowLongW(app.hud.features.hwnd, -20) & 0x20
            toast.state.started = time.perf_counter() - 3
            toast.root.after_cancel(toast.job)
            toast.tick()
            assert not app.hud.features.visible
            for tint in (0xFFFFFF,0x7FE99C,0xF2767B):
                app.hud.speed.render('0',28,tint)
                pixels=app.hud.speed.pixels()
                opaque=[pixels[i:i+4] for i in range(0,len(pixels),4) if pixels[i+3]==255]
                expected=bytes((tint&255,(tint>>8)&255,(tint>>16)&255,255))
                assert expected in opaque, 'Speed digit tint did not render'
            expected_home = Path(sys.executable).resolve().parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parent.parent
            if not os.environ.get('VELOCITY_HOME'):
                assert runtime_home() == expected_home, (runtime_home(), expected_home)
            app.events.put(('edgejump', 'Edge jump ready'))
            root.update()
            app.navigate('Display')
            app.edit_hud()
            root.update()
            assert app.editor.active and app.editing_event.is_set()
            app.settings.update_live(velocity_x=34.5678, watermark_y=12.3456)
            app.editor.stop()
            root.update()
            assert not app.editor.active and not app.editing_event.is_set()
            persisted = json.loads((Path(folder) / 'settings.json').read_text())
            assert persisted['velocity_x'] == 34.5678
            captured = []
            class FakeWorker:
                def __init__(self, events, settings, feed, editing):
                    self.stop = threading.Event()
                    self.map_feed=feed;self.hud_edit=editing
                    self.thread=threading.Thread(target=self.run,daemon=True)
                    captured.append(self)
                def run(self):
                    self.stop.wait(2)
                def start(self):self.thread.start()
                def is_alive(self):return self.thread.is_alive()
                def join(self,timeout):self.thread.join(timeout)
            original_gui.MovementProcess = FakeWorker
            app.demo = False
            app.connect()
            assert app.running
            assert captured[0].hud_edit is app.editing_event
            assert captured[0].map_feed is app.map_feed
            app.connect()
            app.thread.join(1)
            assert not app.running
            app.close()
            assert not errors, errors
            from test_movement_process import run_probe
            isolation=run_probe()
            assert isolation['pid']!=os.getpid()
        result = {'status': 'passed', 'gui': 'original-python', 'pages': 4,
                  'hud_edit_start_stop': True, 'fractional_layout_saved': True,
                  'worker_lifecycle': True, 'game_attached': False}
        result.update(jumpbug_removed=True, toggle_popups=True, popup_expiry=True, speed_tints=True, smooth_switches=True, movement_isolation=isolation, frozen_collision_home=str(runtime_home()))
    except Exception as error:
        result = {'status': 'failed', 'error': str(error), 'callback_errors': errors}
        if app and not app.closing:
            app.close()
    finally:
        original_gui.MovementProcess = real_worker
    Path(output).write_text(json.dumps(result, indent=2))
    print(json.dumps(result))
    return 0 if result['status'] == 'passed' else 1
