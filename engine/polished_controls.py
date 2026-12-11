"""Canvas controls with bounded animation jobs and release-to-activate feedback."""
import time
import tkinter as tk
from botox_ui import rounded,WHITE,DIM,PURPLE,BAND,LINE,CHILD
from bhop_core import OVERLAY_LIMITS
from animated_switch import AnimatedSwitch

def mix(a,b,t):
    values=[]
    for i in (1,3,5):values.append(round(int(a[i:i+2],16)+(int(b[i:i+2],16)-int(a[i:i+2],16))*t))
    return '#'+''.join(f'{v:02x}' for v in values)

class PolishedControls:
    def draw(self):
        self.toggle_motion={key:(control.position,control.velocity)
                            for key,control in getattr(self,'toggles',{}).items()}
        self.toggles={}
        for job in getattr(self,'control_jobs',{}).values():
            try:self.root.after_cancel(job)
            except Exception:pass
        self.control_jobs={}
        super().draw()

    def text(self,x,y,text,size=9,color=WHITE,weight='normal',**kw):
        return self.canvas.create_text(x,y,text=text,fill=color,font=('Segoe UI',size,weight),
                                       anchor=kw.pop('anchor','w'),**kw)

    def paint(self,tag,item,target):
        old=self.control_jobs.pop(tag,None)
        if old is not None:self.root.after_cancel(old)
        start=self.canvas.itemcget(item,'fill');started=time.perf_counter()
        def frame():
            if self.closing or not self.canvas.type(item):return
            t=min(1.,(time.perf_counter()-started)/.13);e=1-(1-t)**3
            self.canvas.itemconfigure(item,fill=mix(start,target,e))
            if t<1:self.control_jobs[tag]=self.root.after(16,frame)
            else:self.control_jobs.pop(tag,None)
        frame()

    def button(self,x,y,w,h,label,command,primary=False,tag=None):
        tag=tag or f'button_{x}_{y}'
        base='#282035' if primary else '#191919'
        hover='#382d4c' if primary else '#28252d'
        shape=rounded(self.canvas,x,y,w,h,7,fill=base,outline='#584477' if primary else LINE,tags=tag)
        self.text(x+w/2,y+h/2,label,9,WHITE,'bold' if primary else 'normal',anchor='center',tags=tag)
        pressed=[False]
        def enter(event):
            self.canvas.configure(cursor='hand2');self.paint(tag,shape,hover)
        def leave(event):
            self.canvas.configure(cursor='');self.paint(tag,shape,base)
        def press(event):
            pressed[0]=True;self.paint(tag,shape,'#4e3b6a')
        def release(event):
            was_pressed=pressed[0];pressed[0]=False
            if was_pressed and x<=event.x<=x+w and y<=event.y<=y+h:
                self.paint(tag,shape,hover);command()
            else:self.paint(tag,shape,base)
        for event,handler in [('<Enter>',enter),('<Leave>',leave),('<ButtonPress-1>',press),('<ButtonRelease-1>',release)]:
            self.canvas.tag_bind(tag,event,handler)

    def check(self,x,y,label,key):
        tag='check_'+key;enabled=self.settings.snapshot()[key]
        self.text(x,y,label,9,WHITE,tags=tag)
        control=AnimatedSwitch(self.canvas,enabled,lambda:self.change(key),CHILD,
                               getattr(self,'toggle_motion',{}).get(key))
        self.canvas.create_window(x+222,y,anchor='w',window=control,width=44,height=24,tags=tag)
        self.editor_widgets.append(control);self.toggles[key]=control
        self.canvas.tag_bind(tag,'<ButtonRelease-1>',lambda event:self.change(key))
        self.canvas.tag_bind(tag,'<Enter>',lambda event:self.canvas.configure(cursor='hand2'))
        self.canvas.tag_bind(tag,'<Leave>',lambda event:self.canvas.configure(cursor=''))

    def change(self,key):
        self.settings.update(**{key:not self.settings.snapshot()[key]})
        self.sync_toggles()
        if hasattr(self,'draw_layout_preview'):self.draw_layout_preview()

    def sync_toggles(self):
        values=self.settings.snapshot()
        for key,control in getattr(self,'toggles',{}).items():control.set(values[key])
        if 'edgejump_enabled' in values:
            status=getattr(self,'assist_status',{}).get('edgejump','Waiting for connection')
            self.canvas.itemconfigure('edgejump_status',text=status if values['edgejump_enabled'] else 'Disabled')

    def group(self,x,y,w,h,title):
        rounded(self.canvas,x,y,w,h,9,fill=CHILD,outline=LINE)
        self.text(x+15,y+18,title.upper(),8,DIM,'bold')
        self.canvas.create_line(x+14,y+35,x+w-14,y+35,fill=LINE)

    def slider(self,x,y,width,label,key,unit='%'):
        value=self.settings.snapshot()[key];low,high=OVERLAY_LIMITS[key]
        self.text(x,y,label,9,DIM)
        self.text(x+width,y,f'{value:g}{unit}',9,PURPLE,anchor='e',tags='setting_'+key)
        c=tk.Canvas(self.canvas,width=width,height=25,bg=CHILD,highlightthickness=0,cursor='hand2')
        c.setting_key=key
        self.canvas.create_window(x,y+13,anchor='nw',window=c,width=width,height=25)
        self.editor_widgets.append(c)
        start,end=9,width-9
        initial=start+(value-low)/(high-low)*(end-start)
        state={'shown':initial,'target':initial,'job':None,'pressed':False}
        c.create_line(start,12,end,12,fill='#302b39',width=4,capstyle='round')
        fill=c.create_line(start,12,max(start+.01,initial),12,fill=PURPLE,width=4,capstyle='round')
        thumb=c.create_oval(initial-5,7,initial+5,17,fill=WHITE,outline='')
        def animate():
            state['job']=None
            if not c.winfo_exists():return
            state['shown']+=(state['target']-state['shown'])*.45
            px=state['shown'];c.coords(fill,start,12,max(start+.01,px),12)
            radius=6 if state['pressed'] else 5
            c.coords(thumb,px-radius,12-radius,px+radius,12+radius)
            if abs(px-state['target'])>.05:state['job']=c.after(16,animate)
        def adjust(event):
            fraction=max(0,min(1,(event.x-start)/(end-start)))
            raw=low+fraction*(high-low)
            value=round(raw,1) if key in ('velocity_x','velocity_y','watermark_x','watermark_y') else round(raw)
            state['target']=start+(value-low)/(high-low)*(end-start)
            self.adjust_overlay(key,value,unit)
            if state['job'] is None:animate()
        def press(event):state['pressed']=True;adjust(event)
        def release(event):state['pressed']=False;adjust(event)
        def cleanup(event):
            if state['job'] is not None:
                try:c.after_cancel(state['job'])
                except Exception:pass
        c.bind('<ButtonPress-1>',press);c.bind('<B1-Motion>',adjust);c.bind('<ButtonRelease-1>',release)
        c.bind('<Destroy>',cleanup)

    def navigate(self,page):
        if page==self.page:return
        super().navigate(page)

    def close(self):
        for job in getattr(self,'control_jobs',{}).values():
            try:self.root.after_cancel(job)
            except Exception:pass
        self.control_jobs={}
        super().close()
