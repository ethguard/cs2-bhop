"""Antialiased pill switch with reversible, critically damped thumb motion."""
import math
import time
import tkinter as tk

def rgb(value):return tuple(int(value[i:i+2],16) for i in (1,3,5))
def blend(a,b,t):return tuple(round(x+(y-x)*t) for x,y in zip(a,b))
def clamp(x):return max(0.,min(1.,x))

class AnimatedSwitch(tk.Canvas):
    WIDTH=44
    HEIGHT=24

    def __init__(self,parent,enabled,command,background='#0f0f0f',motion=None):
        super().__init__(parent,width=self.WIDTH,height=self.HEIGHT,bg=background,
                         highlightthickness=0,cursor='hand2',takefocus=True)
        self.command=command;self.background=rgb(background)
        self.position,self.velocity=motion if motion is not None else (float(enabled),0.)
        self.target=float(enabled);self.job=None;self.last_time=time.perf_counter()
        self.pressed=False;self.hovered=False;self.image=None
        self.item=self.create_image(0,0,anchor='nw')
        self.bind('<ButtonPress-1>',self.press)
        self.bind('<ButtonRelease-1>',self.release)
        self.bind('<Enter>',lambda event:self.hover(True))
        self.bind('<Leave>',lambda event:self.hover(False))
        self.bind('<space>',lambda event:self.keyboard())
        self.bind('<Return>',lambda event:self.keyboard())
        self.bind('<Destroy>',self.cleanup)
        self.bind('<Map>',lambda event:self.render())
        self.render()
        if abs(self.position-self.target)>.001:self.schedule()

    def keyboard(self):self.command();return 'break'
    def hover(self,value):self.hovered=value;self.render()
    def press(self,event):self.pressed=True;self.render()
    def release(self,event):
        activate=self.pressed and 0<=event.x<self.WIDTH and 0<=event.y<self.HEIGHT
        self.pressed=False
        if activate:self.command()
        self.render()

    def set(self,enabled):
        if float(enabled)==self.target and abs(self.position-self.target)<.001 and abs(self.velocity)<.01:return
        self.target=float(enabled)
        self.last_time=time.perf_counter()
        self.schedule()

    def schedule(self):
        if self.job is None:self.job=self.after(16,self.frame)

    def advance(self,dt):
        # Exact solution of a critically damped spring, preserving reversal velocity.
        omega=24.;dt=max(0.,min(.05,dt));offset=self.position-self.target
        temp=(self.velocity+omega*offset)*dt;decay=math.exp(-omega*dt)
        self.position=self.target+(offset+temp)*decay
        self.velocity=(self.velocity-omega*temp)*decay

    def frame(self):
        self.job=None
        if not self.winfo_exists():return
        now=time.perf_counter();self.advance(now-self.last_time);self.last_time=now
        if abs(self.position-self.target)<.001 and abs(self.velocity)<.01:
            self.position=self.target;self.velocity=0.
        else:self.schedule()
        if self.winfo_viewable():self.render()

    def render(self):
        p=clamp(self.position);pixels=bytearray()
        track=blend((34,34,41),(111,81,224),p)
        if self.hovered:track=blend(track,(165,150,230),.12)
        thumb=blend((157,157,169),(250,248,255),p)
        radius=6.4 if self.pressed else 7.
        cx=12.+20.*p
        for y in range(self.HEIGHT):
            for x in range(self.WIDTH):
                px,py=x+.5,y+.5
                dx=px-max(12.,min(32.,px));distance=math.hypot(dx,py-12.)
                color=blend(self.background,(64,60,75),clamp(10.5-distance))
                color=blend(color,track,clamp(9.5-distance))
                shadow=clamp(8.-math.hypot(px-cx,py-13.))*.3
                color=blend(color,(0,0,0),shadow)
                cover=clamp(radius+.5-math.hypot(px-cx,py-12.))
                pixels.extend(blend(color,thumb,cover))
        data=f'P6\n{self.WIDTH} {self.HEIGHT}\n255\n'.encode()+pixels
        image=tk.PhotoImage(master=self,data=data,format='PPM')
        self.itemconfigure(self.item,image=image);self.image=image

    def cleanup(self,event):
        if event.widget is self and self.job is not None:
            try:self.after_cancel(self.job)
            except tk.TclError:pass
            self.job=None
