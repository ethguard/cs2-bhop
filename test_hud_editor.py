import sys,os,unittest,json,tempfile,ctypes
from pathlib import Path
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'engine'));os.chdir(p/'engine');os.environ.update(json.loads(Path('build-tk/environment.json').read_text()))
from hud_editor import DragModel,drag_percent,set_edit_style,u
from bhop_core import SettingsStore
class HudTests(unittest.TestCase):
 def test_preserves_grab_offset(self):
  model=DragModel();rects={'speed':(100,100,300,120)};bounds=(0,0,1920,1080)
  model.step((120,130),True,rects,bounds);update,commit=model.step((220,230),True,rects,bounds)
  self.assertEqual(update,('speed',drag_percent((200,200),bounds,(300,120))));self.assertFalse(commit)
  self.assertEqual(model.step((220,230),False,rects,bounds),(None,True))
 def test_press_outside_then_enter_does_not_grab(self):
  model=DragModel();rects={'speed':(100,100,300,120)};bounds=(0,0,1920,1080);model.step((0,0),True,rects,bounds);self.assertEqual(model.step((120,130),True,rects,bounds),(None,False))
 def test_clamps_and_supports_negative_monitor_origin(self):
  self.assertEqual(drag_percent((-1920,0),(-1920,0,1920,1080),(300,120)),(0,0));self.assertEqual(drag_percent((1000,2000),(-1920,0,1920,1080),(300,120)),(100,100))
 def test_fractional_positions_persist(self):
  with tempfile.TemporaryDirectory() as folder:
   path=Path(folder)/'settings.json';s=SettingsStore(path);s.update_live(velocity_x=33.1234,watermark_y=12.5678);s.save();loaded=SettingsStore(path).snapshot();self.assertEqual(loaded['velocity_x'],33.1234);self.assertEqual(loaded['watermark_y'],12.5678)
 def test_native_overlay_styles_and_transparent_background_restore(self):
  import tkinter as tk
  from botox_ui import MovementOverlays
  with tempfile.TemporaryDirectory() as folder:
   root=tk.Tk();root.withdraw();hud=MovementOverlays(root,SettingsStore(Path(folder)/'settings.json'))
   try:
    flags=0x20|0x08000000;hud.speed.render('100',28);self.assertEqual(hud.speed.pixels()[3],0)
    hud.speed.set_editing(True);hud.speed.render('100',28);self.assertGreater(hud.speed.pixels()[3],0);self.assertEqual(u.GetWindowLongW(hud.speed.hwnd,-20)&flags,0)
    u.SendMessageW.argtypes=[ctypes.c_void_p,ctypes.c_uint,ctypes.c_size_t,ctypes.c_ssize_t];u.SendMessageW.restype=ctypes.c_ssize_t
    self.assertEqual(u.SendMessageW(hud.speed.hwnd,0x84,0,50|(50<<16)),1)
    set_edit_style(hud.watermark.hwnd,True);self.assertEqual(u.GetWindowLongW(hud.watermark.hwnd,-20)&flags,0)
    hud.speed.set_editing(False);hud.speed.render('100',28);self.assertEqual(hud.speed.pixels()[3],0);set_edit_style(hud.watermark.hwnd,False)
    self.assertEqual(u.GetWindowLongW(hud.speed.hwnd,-20)&flags,flags);self.assertEqual(u.GetWindowLongW(hud.watermark.hwnd,-20)&flags,flags)
   finally:root.destroy()
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(HudTests));(p/'release/hud-editor-test.json').write_text(json.dumps({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'live_mouse_drag_tested':False}));raise SystemExit(not result.wasSuccessful())
