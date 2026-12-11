"""Explicit desktop HUD edit mode; live overlays remain click-through in play."""
import ctypes as C,time,math
from ctypes import wintypes as W
u=C.WinDLL('user32',use_last_error=True)
u.GetWindowLongW.argtypes=[C.c_void_p,C.c_int];u.GetWindowLongW.restype=C.c_long
u.SetWindowLongW.argtypes=[C.c_void_p,C.c_int,C.c_long];u.SetWindowLongW.restype=C.c_long
u.GetCursorPos.argtypes=[C.POINTER(W.POINT)];u.GetCursorPos.restype=W.BOOL
u.GetAsyncKeyState.argtypes=[C.c_int];u.GetAsyncKeyState.restype=C.c_short

def set_edit_style(hwnd,active):
 style=u.GetWindowLongW(hwnd,-20)
 flags=0x20|0x08000000
 u.SetWindowLongW(hwnd,-20,(style&~flags) if active else (style|flags))

def drag_percent(position,bounds,size):
 x,y,width,height=bounds
 return tuple(round(max(0,min(100,(value-origin)*100/max(1,available-length))),4) for value,origin,available,length in zip(position,(x,y),(width,height),size))

class DragModel:
 def __init__(self):self.target=None;self.grab=(0,0);self.down=False
 def step(self,cursor,pressed,rectangles,bounds):
  fresh=pressed and not self.down;released=self.down and not pressed;self.down=pressed
  if released:self.target=None;return None,True
  if fresh and self.target is None:
   for name,(x,y,w,h) in reversed(list(rectangles.items())):
    if x<=cursor[0]<x+w and y<=cursor[1]<y+h:self.target=name;self.grab=(cursor[0]-x,cursor[1]-y);break
  if not pressed or self.target is None:return None,False
  rect=rectangles[self.target];position=(cursor[0]-self.grab[0],cursor[1]-self.grab[1])
  return (self.target,drag_percent(position,bounds,rect[2:])),False

class HudEditor:
 def __init__(self,root,hud,settings,emit,editing_event):
  self.root,self.hud,self.settings,self.emit,self.event=root,hud,settings,emit,editing_event
  self.active=False;self.timer=None;self.sample=None;self.bounds=None;self.model=DragModel();self.changed=False
  self.watermark_background=hud.watermark.canvas.cget('bg')
 def start(self):
  if self.active:return
  try:
   self.active=True;self.changed=False;self.event.set();self.model=DragModel();self.model.down=bool(u.GetAsyncKeyState(1)&0x8000)
   self.bounds=getattr(self.hud,'last_bounds',None) or self.game_bounds() or (0,0,u.GetSystemMetrics(0),u.GetSystemMetrics(1))
   self.watermark_background=self.hud.watermark.canvas.cget('bg')
   self.hud.speed.set_editing(True);set_edit_style(self.hud.watermark.hwnd,True);self.hud.watermark.canvas.configure(bg='#16263c')
   self.emit('hud_editing',True);self.tick()
  except Exception:
   self.stop();raise
 def game_bounds(self):
  sample=self.sample or {};pid=sample.get('process_id')
  if not pid:return None
  found=[];callback_type=C.WINFUNCTYPE(W.BOOL,C.c_void_p,C.c_void_p)
  u.EnumWindows.argtypes=[callback_type,C.c_void_p];u.IsWindowVisible.argtypes=[C.c_void_p];u.IsIconic.argtypes=[C.c_void_p];u.GetWindowThreadProcessId.argtypes=[C.c_void_p,C.POINTER(W.DWORD)];u.GetClientRect.argtypes=[C.c_void_p,C.POINTER(W.RECT)];u.ClientToScreen.argtypes=[C.c_void_p,C.POINTER(W.POINT)]
  def visit(hwnd,_):
   owner=W.DWORD();u.GetWindowThreadProcessId(hwnd,C.byref(owner))
   if owner.value==pid and u.IsWindowVisible(hwnd) and not u.IsIconic(hwnd):
    rect=W.RECT();origin=W.POINT()
    if u.GetClientRect(hwnd,C.byref(rect)) and u.ClientToScreen(hwnd,C.byref(origin)) and rect.right>=300 and rect.bottom>=220:found.append((origin.x,origin.y,rect.right,rect.bottom))
   return True
  u.EnumWindows(callback_type(visit),None)
  return max(found,key=lambda r:r[2]*r[3]) if found else None
 def tick(self):
  self.timer=None
  if not self.active:return
  try:
   if u.GetAsyncKeyState(0x1b)&0x8000:self.stop();return
   point=W.POINT()
   if not u.GetCursorPos(C.byref(point)):
    self.timer=self.root.after(16,self.tick);return
   rectangles={name:(*(overlay.position or self.bounds[:2]),overlay.width,overlay.height) for name,overlay in [('speed',self.hud.speed),('watermark',self.hud.watermark)]}
   update,released=self.model.step((point.x,point.y),bool(u.GetAsyncKeyState(1)&0x8000),rectangles,self.bounds)
   if update:
    name,percent=update;prefix='velocity' if name=='speed' else 'watermark';values={prefix+'_x':percent[0],prefix+'_y':percent[1]}
    current=self.settings.snapshot()
    if any(current[k]!=v for k,v in values.items()):self.settings.update_live(**values);self.changed=True
   if released and self.changed:self.settings.save();self.emit('hud_layout',self.settings.snapshot());self.changed=False
   sample=dict(self.sample or {});sample.update(time=time.perf_counter(),focused=True,grounded=sample.get('grounded'),speed=sample.get('speed') if sample.get('speed') is not None else 0)
   self.hud.update(sample,True,edit_bounds=self.bounds)
   self.timer=self.root.after(16,self.tick)
  except Exception as error:
   self.emit('log','HUD editor stopped: '+str(error));self.stop()
 def stop(self):
  if self.timer:
   try:self.root.after_cancel(self.timer)
   except Exception:pass
   self.timer=None
  if not self.active:return
  self.active=False
  try:
   self.hud.speed.set_editing(False);set_edit_style(self.hud.watermark.hwnd,False);self.hud.watermark.canvas.configure(bg=self.watermark_background);self.hud.hide()
   self.settings.save();self.emit('hud_layout',self.settings.snapshot())
  finally:self.event.clear();self.emit('hud_editing',False)
