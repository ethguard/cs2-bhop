"""Smooth speed-change tint, independent of digit interpolation."""
import math

WHITE=(255,255,255)
GREEN=(127,233,156)
RED=(242,118,123)

class SpeedTint:
    def __init__(self):
        self.previous=None;self.sample_time=None;self.changed=-math.inf
        self.target=WHITE;self.color=list(WHITE);self.frame_time=None

    def observe(self,value,stamp):
        if stamp==self.sample_time:return
        if value is None or not math.isfinite(value):
            self.previous=None;self.sample_time=stamp;self.target=WHITE;return
        if self.previous is not None:
            delta=value-self.previous
            if abs(delta)>=1.0:
                self.target=GREEN if delta>0 else RED
                self.changed=stamp
        self.previous=value;self.sample_time=stamp

    def step(self,now):
        if now-self.changed>.22:self.target=WHITE
        dt=1/60 if self.frame_time is None else max(0,min(.1,now-self.frame_time))
        self.frame_time=now
        blend=1-math.exp(-dt/.055)
        self.color=[old+(new-old)*blend for old,new in zip(self.color,self.target)]
        r,g,b=(round(v) for v in self.color)
        return (r<<16)|(g<<8)|b
