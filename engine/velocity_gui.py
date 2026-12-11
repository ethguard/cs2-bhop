"""Compact native Velocity dashboard and read-only movement HUD."""
from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import math
import os
from pathlib import Path
import queue
import threading
import time
import tkinter as tk
from tkinter import messagebox
from collections import deque
from display_motion import SpeedMotion

from bhop_core import BhopWorker, SettingsStore, user32, foreground_process_id

BG = "#0d0e12"
PANEL = "#15161d"
EDGE = "#262731"
TEXT = "#eeedf3"
MUTED = "#858591"
ACCENT = "#8163fb"
GREEN = "#92d4b3"
user32.GetParent.argtypes = (ctypes.c_void_p,)
user32.GetParent.restype = ctypes.c_void_p


def rounded(c, x, y, w, h, r=12, **kw):
    return c.create_polygon(x+r,y,x+w-r,y,x+w,y,x+w,y+r,x+w,y+h-r,
                            x+w,y+h,x+w-r,y+h,x+r,y+h,x,y+h,x,y+h-r,
                            x,y+r,x,y, smooth=True, splinesteps=24, **kw)


class SpeedHUD:
    """Transparent, nonactivating HUD; visible only for fresh focused samples."""
    def __init__(self, root):
        self.window = tk.Toplevel(root)
        self.window.withdraw()
        self.window.overrideredirect(True)
        self.window.attributes("-topmost", True)
        self.window.attributes("-transparentcolor", "#010203")
        self.canvas = tk.Canvas(self.window, width=240, height=88, bg="#010203",
                                highlightthickness=0)
        self.canvas.pack()
        self.value = self.canvas.create_text(120, 31, text="", fill=TEXT,
                                            font=("Segoe UI", 33, "bold"))
        self.caption = self.canvas.create_text(120, 70, text="VELOCITY  /  U/S",
                                              fill=ACCENT, font=("Segoe UI", 9, "bold"))
        self.window.update_idletasks()
        hwnd = user32.GetParent(self.window.winfo_id())
        if not hwnd:
            hwnd = self.window.winfo_id()
        user32.GetWindowLongW.argtypes = (ctypes.c_void_p, ctypes.c_int)
        user32.SetWindowLongW.argtypes = (ctypes.c_void_p, ctypes.c_int, ctypes.c_long)
        style = user32.GetWindowLongW(hwnd, -20)
        user32.SetWindowLongW(hwnd, -20, style | 0x20 | 0x80 | 0x80000 | 0x08000000)

    def update(self, sample, enabled):
        fresh = sample and time.perf_counter() - sample.get("time", 0) < .6
        if not (enabled and fresh and sample.get("focused") and sample.get("speed") is not None
                and sample.get("process_id") == foreground_process_id()):
            self.window.withdraw()
            return
        rect = wintypes.RECT()
        hwnd = user32.GetForegroundWindow()
        user32.GetWindowRect.argtypes = (ctypes.c_void_p, ctypes.POINTER(wintypes.RECT))
        if not hwnd or not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
            self.window.withdraw()
            return
        x = rect.left + (rect.right - rect.left - 240) // 2
        y = max(rect.top, rect.bottom - 190)
        self.window.geometry(f"240x88{x:+d}{y:+d}")
        self.canvas.itemconfigure(self.value, text=f"{sample['speed']:.0f}",
                                  fill=ACCENT if not sample["grounded"] else TEXT)
        self.window.deiconify()


class VelocityApp:
    def __init__(self, root, data_dir=None, demo=False):
        self.root = root
        self.demo = demo
        data_dir = data_dir or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "Velocity"
        data_dir.mkdir(parents=True, exist_ok=True)
        self.settings = SettingsStore(data_dir / "settings.json")
        self.events = queue.Queue()
        self.stop = threading.Event()
        self.thread = None
        self.sample = None
        self.speed_motion = SpeedMotion()
        self.display_speed = None
        self.history = deque(maxlen=120)
        self.peak = self.takeoff = 0
        self.previous_ground = None
        self.status = "Not connected"
        self.status_color = MUTED
        self.page = "Movement"
        self.logs = deque(["Ready. Launch CS2, then select Connect."], maxlen=200)
        self.started = time.perf_counter()
        self.closing = False
        root.title("Velocity")
        root.geometry("860x620")
        root.resizable(False, False)
        root.configure(bg=BG)
        root.protocol("WM_DELETE_WINDOW", self.close)
        root.bind("<Escape>", lambda e: root.iconify())
        self.canvas = tk.Canvas(root, width=860, height=620, bg=BG, highlightthickness=0)
        self.canvas.pack()
        self.hud = self.make_hud(root)
        root.update_idletasks()
        try:
            hwnd = user32.GetParent(root.winfo_id())
            dark = ctypes.c_int(1)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(ctypes.c_void_p(hwnd), 20, ctypes.byref(dark), 4)
        except (OSError, AttributeError):
            pass
        self.draw()
        self.tick()
        self.render_frame()

    def make_hud(self, root):
        return SpeedHUD(root)

    def text(self, x, y, text, size=10, color=TEXT, weight="normal", **kw):
        return self.canvas.create_text(x, y, text=text, fill=color,
                                      font=("Segoe UI", size, weight), anchor=kw.pop("anchor", "w"), **kw)

    def button(self, x, y, w, h, label, command, primary=False, tag=None):
        tag = tag or f"button_{x}_{y}"
        rounded(self.canvas, x,y,w,h,9,fill=ACCENT if primary else "#20212b",tags=tag)
        self.text(x+w/2,y+h/2,label,10,BG if primary else TEXT,"bold",anchor="center",tags=tag)
        self.canvas.tag_bind(tag,"<Button-1>",lambda e: command())
        self.canvas.tag_bind(tag,"<Enter>",lambda e: self.canvas.configure(cursor="hand2"))
        self.canvas.tag_bind(tag,"<Leave>",lambda e: self.canvas.configure(cursor=""))

    def toggle(self, x, y, enabled, command, tag):
        rounded(self.canvas,x,y,38,22,11,fill=ACCENT if enabled else "#343540",tags=tag)
        knob=x+27 if enabled else x+11
        self.canvas.create_oval(knob-7,y+4,knob+7,y+18,fill=BG if enabled else "#aaaab5",outline="",tags=tag)
        self.canvas.tag_bind(tag,"<Button-1>",lambda e: command())

    def change(self, key):
        values=self.settings.snapshot()
        self.settings.update(**{key:not values[key]})
        self.draw()

    def navigate(self, page):
        job=getattr(self,"animation_job",None)
        if job is not None:self.root.after_cancel(job)
        self.page = page
        self.draw()
        # Short entrance motion, with no glow or flashing controls.
        self.canvas.move("content",0,7)
        self.animate(7)

    def animate(self, remaining):
        if self.closing or not remaining:
            return
        self.canvas.move("content",0,-1)
        self.animation_job=self.root.after(16,lambda:self.animate(remaining-1))

    def draw(self):
        c=self.canvas
        c.delete("all")
        c.create_rectangle(0,0,165,620,fill="#111218",outline="")
        c.create_line(165,0,165,620,fill=EDGE)
        c.create_line(25,33,34,53,45,29,fill=ACCENT,width=3)
        self.text(54,41,"velocity",17,weight="bold")
        self.text(25,86,"WORKSPACE",8,MUTED,"bold")
        for i,(name,glyph) in enumerate((("Movement","↗"),("Display","◈"),("Activity","≡"))):
            y=118+i*47
            tag="nav_"+name
            if self.page==name:
                rounded(c,14,y-17,137,36,8,fill="#29212c",tags=tag)
                c.create_rectangle(14,y-7,17,y+7,fill=ACCENT,outline="",tags=tag)
            self.text(29,y,glyph,15,ACCENT if self.page==name else MUTED,tags=tag)
            self.text(55,y,name,10,TEXT if self.page==name else MUTED,tags=tag)
            c.tag_bind(tag,"<Button-1>",lambda e,p=name:self.navigate(p))
        self.text(25,548,"EXTERNAL",8,MUTED,"bold")
        self.text(25,570,"Movement, refined.",9,MUTED)
        self.text(25,593,"GUI EDITION  /  01",8,"#555560")
        self.text(195,29,"VELOCITY  /  "+self.page.upper(),8,MUTED,"bold")
        self.text(195,67,self.page,24,weight="bold")
        self.text(195,100,{"Movement":"Find your rhythm. Keep your momentum.","Display":"Your speed, right where you need it.","Activity":"Connection status and session details."}[self.page],10,MUTED)
        self.button(704,43,126,36,"Disconnect" if self.running else "Connect",self.connect,primary=not self.running)
        before=set(c.find_all())
        if self.page=="Movement": self.draw_movement()
        elif self.page=="Display": self.draw_display()
        else: self.draw_activity()
        for item in set(c.find_all())-before:
            c.addtag_withtag("content",item)
        c.create_line(195,574,830,574,fill=EDGE)
        c.create_oval(197,591,203,597,fill=self.status_color,outline="",tags="status_dot")
        self.text(214,594,self.status,9,MUTED,tags="status_text",width=455)
        self.text(830,594,"DEMO PREVIEW" if self.demo else "SPACE  /  HOLD TO HOP",8,ACCENT if self.demo else MUTED,anchor="e")

    @property
    def running(self):
        return self.thread is not None and self.thread.is_alive()

    def draw_movement(self):
        c=self.canvas
        rounded(c,195,130,635,274,14,fill=PANEL,outline=EDGE)
        self.text(216,154,"HORIZONTAL VELOCITY",8,MUTED,"bold")
        rounded(c,721,143,88,24,6,fill="#22232c")
        self.text(765,155,"NO SIGNAL",8,MUTED,"bold",anchor="center",tags="ground")
        self.text(215,207,"—",44,weight="bold",tags="speed")
        self.text(352,220,"u/s",11,MUTED)
        self.text(519,194,"SESSION PEAK",8,MUTED,"bold")
        self.text(519,222,"—",19,weight="bold",tags="peak")
        self.text(681,194,"LAST TAKEOFF",8,MUTED,"bold")
        self.text(681,222,"—",19,weight="bold",tags="takeoff")
        self.text(216,380,"6 SECOND HISTORY",8,MUTED)
        self.text(809,380,"20 HZ",8,MUTED,anchor="e")
        settings=self.settings.snapshot()
        rounded(c,195,419,635,66,11,fill=PANEL,outline=EDGE)
        self.text(215,441,"Bunny hop",11,weight="bold")
        self.text(215,465,"Hold Space while CS2 is focused",9,MUTED)
        self.text(719,452,self.key_name(settings["toggle_key"]),9,MUTED,anchor="e")
        self.toggle(770,441,settings["enabled"],lambda:self.change("enabled"),"bhop_toggle")
        rounded(c,195,496,635,61,11,fill=PANEL,outline=EDGE)
        self.text(215,519,"Velocity indicator",11,weight="bold")
        self.text(215,541,"Click-through speed display inside your game window",9,MUTED)
        self.toggle(770,516,settings["speed_overlay"],lambda:self.change("speed_overlay"),"overlay_toggle")
        self.update_telemetry()

    def draw_display(self):
        c=self.canvas
        rounded(c,195,130,635,207,14,fill=PANEL,outline=EDGE)
        self.text(216,155,"INDICATOR PREVIEW",8,MUTED,"bold")
        self.text(512,219,"286",44,ACCENT,"bold",anchor="center")
        self.text(512,264,"VELOCITY  /  U/S",9,ACCENT,"bold",anchor="center")
        self.text(512,308,"Positioned at the lower center of the game window",9,MUTED,anchor="center")
        self.text(214,365,"In-game indicator",12,weight="bold")
        self.text(214,393,"Visible while CS2 is focused and movement data is available.",10,MUTED)
        self.text(214,418,"Use windowed or borderless mode for the overlay.",10,MUTED)
        self.toggle(770,360,self.settings.snapshot()["speed_overlay"],lambda:self.change("speed_overlay"),"display_toggle")
        self.text(214,470,"TOGGLE BHOP",8,MUTED,"bold")
        self.text(448,470,"EXIT APP",8,MUTED,"bold")
        values=self.settings.snapshot()
        self.button(214,489,160,35,self.key_name(values["toggle_key"]),lambda:self.bind_key("toggle_key"))
        self.button(448,489,160,35,self.key_name(values["exit_key"]),lambda:self.bind_key("exit_key"))

    def bind_key(self,key):
        self.status="Press a new key in this window; Escape cancels."
        self.draw()
        def capture(event):
            self.root.unbind("<KeyPress>")
            if event.keysym!="Escape":
                code=event.keycode
                other="exit_key" if key=="toggle_key" else "toggle_key"
                if code==32 or code==self.settings.snapshot()[other] or not 1<=code<=255:
                    self.status="Choose a key other than Space or the other control."
                else:
                    self.settings.update(**{key:code})
                    self.status="Keybind saved"
            else: self.status="Keybind unchanged"
            self.draw()
            return "break"
        self.root.bind("<KeyPress>",capture)

    @staticmethod
    def key_name(code):
        names={45:"INSERT",35:"END",36:"HOME",46:"DELETE",33:"PAGE UP",34:"PAGE DOWN"}
        if code in names:return names[code]
        if 112<=code<=135:return f"F{code-111}"
        if 48<=code<=90:return chr(code)
        return f"KEY {code}"

    def draw_activity(self):
        rounded(self.canvas,195,130,635,425,14,fill=PANEL,outline=EDGE)
        self.text(215,154,"SESSION ACTIVITY",8,MUTED,"bold")
        box=tk.Text(self.canvas,bg=PANEL,fg="#b7b6c2",font=("Consolas",9),bd=0,
                    highlightthickness=0,wrap="word",padx=8,pady=8)
        box.insert("1.0","\n\n".join(self.logs))
        box.configure(state="disabled")
        box.see("end")
        self.canvas.create_window(209,177,anchor="nw",window=box,width=606,height=362,tags="activity_box")
        old=getattr(self,"log_box",None)
        if old is not None:old.destroy()
        self.log_box=box

    def connect(self):
        if self.demo:
            self.status="Demo preview — live connection disabled"
        elif self.running:
            self.stop.set()
            self.status="Disconnecting…"
        else:
            self.stop=threading.Event()
            self.sample=None
            self.history.clear()
            self.peak=self.takeoff=0
            self.previous_ground=None
            self.status="Connecting / checking current offsets…"
            self.status_color=ACCENT
            worker=BhopWorker(self.events,self.stop,self.settings)
            self.thread=threading.Thread(target=worker.run,daemon=True)
            self.thread.start()
        self.draw()

    def consume_sample(self, sample):
        self.sample=sample
        speed=sample.get("speed")
        if speed is None:
            self.history.append(None)
            self.previous_ground=None
            return
        self.history.append(speed)
        self.peak=max(self.peak,speed)
        if self.previous_ground is True and sample["grounded"] is False:
            self.takeoff=speed
        self.previous_ground=sample["grounded"]

    def update_telemetry(self):
        if self.page!="Movement":return
        c=self.canvas
        speed=self.sample.get("speed") if self.sample else None
        c.itemconfigure("speed",text="—" if self.display_speed is None else f"{self.display_speed:.0f}")
        c.itemconfigure("peak",text=f"{self.peak:.0f}" if self.peak else "—")
        c.itemconfigure("takeoff",text=f"{self.takeoff:.0f}" if self.takeoff else "—")
        ground="NO SIGNAL" if speed is None else "GROUNDED" if self.sample["grounded"] else "AIRBORNE"
        c.itemconfigure("ground",text=ground,fill=MUTED if speed is None else GREEN if self.sample["grounded"] else ACCENT)
        c.delete("graph")
        for y in (275,312,349):c.create_line(216,y,809,y,fill=EDGE,tags="graph")
        values=list(self.history)
        ceiling=max(350,max((v for v in values if v is not None),default=0)*1.15)
        segment=[]
        def plot():
            if len(segment)>=4:c.create_line(*segment,fill=ACCENT,width=2,tags="graph")
        for i,value in enumerate(values):
            if value is None:
                plot();segment=[]
            else:
                x=809-(len(values)-1-i)*593/119
                segment.extend((x,350-value/ceiling*81))
        plot()
        if speed is None:
            self.text(512,313,(self.sample or {}).get("reason") or "Connect to CS2 to see your movement",10,MUTED,anchor="center",tags="graph")

    def tick(self):
        if self.closing:return
        redraw=False
        for _ in range(400):
            try:kind,value=self.events.get_nowait()
            except queue.Empty:break
            if kind=="telemetry":self.consume_sample(value)
            elif kind=="log":
                self.logs.append(time.strftime("%H:%M:%S")+"  "+str(value))
                if self.page=="Activity":redraw=True
            elif kind=="status":
                self.status=value[0]
                self.status_color=GREEN if value[1]=="success" else ACCENT
            elif kind=="enabled":redraw=True
            elif kind=="close":
                self.close();return
            elif kind=="stopped":
                self.sample=None
                self.previous_ground=None
                if self.status.startswith(("Disconnecting","Attached")):
                    self.status="Disconnected"
                    self.status_color=MUTED
                # Thread may still be returning; redraw again after it exits.
                self.root.after(60,self.draw)
                redraw=True
        if self.demo:
            t=time.perf_counter()-self.started
            speed=260+85*math.sin(t*1.7)+20*math.sin(t*4)
            self.consume_sample({"speed":speed,"grounded":int(t*1.5)%3==0,"focused":False,"time":time.perf_counter()})
            self.status="Demo preview / simulated movement"
            self.status_color=ACCENT
        if self.sample and time.perf_counter()-self.sample["time"]>.6:
            self.sample=None
            self.history.append(None)
            self.previous_ground=None
        if redraw:self.draw()
        else:self.update_telemetry()
        self.canvas.itemconfigure("status_text",text=self.status)
        self.canvas.itemconfigure("status_dot",fill=self.status_color)
        self.root.after(50,self.tick)

    def render_frame(self):
        if self.closing:return
        now=time.perf_counter()
        sample=self.sample
        fresh=sample is not None and 0 <= now-sample.get("time",0) < .6
        self.display_speed=self.speed_motion.step(sample.get("speed") if fresh else None, now)
        if self.page=="Movement":
            self.canvas.itemconfigure("speed",text="—" if self.display_speed is None else f"{self.display_speed:.0f}")
        shown=dict(sample) if sample and fresh else None
        if shown is not None:
            shown["raw_speed"]=sample["speed"]
            shown["speed"]=self.display_speed
        self.hud.update(shown,self.settings.snapshot()["speed_overlay"] and not self.demo)
        self.root.after(16,self.render_frame)

    def close(self):
        self.closing=True
        self.stop.set()
        self.hud.window.withdraw()
        self.root.withdraw()
        self.finish_close(time.perf_counter())

    def finish_close(self,started):
        # Give the worker time to release its owned jump state and process handle.
        if self.running and time.perf_counter()-started<12:
            self.root.after(50,lambda:self.finish_close(started))
        else:self.root.destroy()


def main():
    parser=argparse.ArgumentParser(description="Velocity desktop GUI")
    parser.add_argument("--demo",action="store_true",help="Clearly labelled simulated visual preview; never attaches to CS2")
    parser.add_argument("--data-dir",type=Path)
    args=parser.parse_args()
    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    kernel.CreateMutexW.argtypes=(ctypes.c_void_p,ctypes.c_bool,ctypes.c_wchar_p)
    kernel.CreateMutexW.restype=ctypes.c_void_p
    kernel.CloseHandle.argtypes=(ctypes.c_void_p,)
    handle=kernel.CreateMutexW(None,False,"Local\\VelocityConsoleInstance")
    if not handle or ctypes.get_last_error()==183:
        if handle:kernel.CloseHandle(handle)
        ctypes.windll.user32.MessageBoxW(None,"Velocity is already running, or its instance lock is unavailable.","Velocity",0x40)
        return
    try:
        from botox_ui import BotoxVelocityApp
        root=tk.Tk()
        BotoxVelocityApp(root,args.data_dir,args.demo)
        root.mainloop()
    finally:
        kernel.CloseHandle(handle)


if __name__=="__main__":main()
