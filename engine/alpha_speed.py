"""Outline-free speed digits on a premultiplied-alpha Windows overlay.

Uses Python/ctypes and Windows GDI+; no movement DLL or extra Python package.
"""
import ctypes as C
from ctypes import wintypes as W

u=C.WinDLL('user32',use_last_error=True)
g=C.WinDLL('gdi32',use_last_error=True)
gp=C.WinDLL('gdiplus',use_last_error=True)
P=C.c_void_p

class Startup(C.Structure):
    _fields_=[('version',W.UINT),('callback',P),('no_thread',W.BOOL),('no_codecs',W.BOOL)]
class BitmapHeader(C.Structure):
    _fields_=[('size',W.DWORD),('width',W.LONG),('height',W.LONG),('planes',W.WORD),('bits',W.WORD),('compression',W.DWORD),('image_size',W.DWORD),('xppm',W.LONG),('yppm',W.LONG),('used',W.DWORD),('important',W.DWORD)]
class BitmapInfo(C.Structure):
    _fields_=[('header',BitmapHeader),('colors',W.DWORD*3)]
class Size(C.Structure):_fields_=[('cx',W.LONG),('cy',W.LONG)]
class RectF(C.Structure):_fields_=[(n,C.c_float) for n in ('x','y','width','height')]
class Blend(C.Structure):_fields_=[(n,C.c_ubyte) for n in ('op','flags','alpha','format')]

def function(dll,name,result,args):
    f=getattr(dll,name);f.restype=result;f.argtypes=args;return f

function(u,'CreateWindowExW',P,[W.DWORD,W.LPCWSTR,W.LPCWSTR,W.DWORD,C.c_int,C.c_int,C.c_int,C.c_int,P,P,P,P])
function(u,'DestroyWindow',W.BOOL,[P]);function(u,'ShowWindow',W.BOOL,[P,C.c_int])
function(u,'GetDC',P,[P]);function(u,'ReleaseDC',C.c_int,[P,P])
function(u,'UpdateLayeredWindow',W.BOOL,[P,P,C.POINTER(W.POINT),C.POINTER(Size),P,C.POINTER(W.POINT),W.DWORD,C.POINTER(Blend),W.DWORD])
function(g,'CreateCompatibleDC',P,[P]);function(g,'DeleteDC',W.BOOL,[P])
function(g,'CreateDIBSection',P,[P,C.POINTER(BitmapInfo),W.UINT,C.POINTER(P),P,W.DWORD])
function(g,'SelectObject',P,[P,P]);function(g,'DeleteObject',W.BOOL,[P])
function(gp,'GdiplusStartup',C.c_int,[C.POINTER(C.c_size_t),C.POINTER(Startup),P])
function(gp,'GdipCreateBitmapFromScan0',C.c_int,[C.c_int,C.c_int,C.c_int,C.c_int,P,C.POINTER(P)])
function(gp,'GdipGetImageGraphicsContext',C.c_int,[P,C.POINTER(P)])
function(gp,'GdipCreateFontFamilyFromName',C.c_int,[W.LPCWSTR,P,C.POINTER(P)])
function(gp,'GdipCreateFont',C.c_int,[P,C.c_float,C.c_int,C.c_int,C.POINTER(P)])
function(gp,'GdipCreateSolidFill',C.c_int,[W.DWORD,C.POINTER(P)])
function(gp,'GdipCreateStringFormat',C.c_int,[C.c_int,W.WORD,C.POINTER(P)])
function(gp,'GdipSetStringFormatAlign',C.c_int,[P,C.c_int]);function(gp,'GdipSetStringFormatLineAlign',C.c_int,[P,C.c_int])
function(gp,'GdipSetTextRenderingHint',C.c_int,[P,C.c_int])
function(gp,'GdipGraphicsClear',C.c_int,[P,W.DWORD])
function(gp,'GdipDrawString',C.c_int,[P,W.LPCWSTR,C.c_int,P,C.POINTER(RectF),P,P])
function(gp,'GdipFlush',C.c_int,[P,C.c_int])
for name in ('GdipDeleteFont','GdipDeleteFontFamily','GdipDeleteBrush','GdipDeleteStringFormat','GdipDeleteGraphics','GdipDisposeImage'):
    function(gp,name,C.c_int,[P])

_token=C.c_size_t()
def check(status):
    if status:raise RuntimeError(f'Speed text rendering failed: GDI+ status {status}.')

def enable_dpi_awareness():
    try:
        function(u,'SetProcessDpiAwarenessContext',W.BOOL,[P])(P(-4))
    except (AttributeError,OSError):pass

class AlphaSpeedWindow:
    def __init__(self,root,width=300,height=120):
        if not _token.value:check(gp.GdiplusStartup(C.byref(_token),C.byref(Startup(1,None,False,True)),None))
        self.width,self.height=width,height
        self.editing=False;self.window=self;self.visible=False;self.position=None;self.dirty=True;self.last=None
        self.font=P();self.family=P();self.bitmap=P();self.graphics=P();self.brush=P();self.shadow=P();self.format=P()
        self.hwnd=u.CreateWindowExW(0x80000|0x20|0x80|0x8|0x08000000,'STATIC','Velocity speed',0x80000100,0,0,width,height,None,None,None,None)
        if not self.hwnd:raise C.WinError(C.get_last_error())
        self.screen=u.GetDC(None);self.dc=g.CreateCompatibleDC(self.screen);self.bits=P()
        info=BitmapInfo();info.header=BitmapHeader(C.sizeof(BitmapHeader),width,-height,1,32,0,width*height*4,0,0,0,0)
        self.dib=g.CreateDIBSection(self.screen,C.byref(info),0,C.byref(self.bits),None,0)
        if not self.dib or not self.dc:raise C.WinError(C.get_last_error())
        self.old=g.SelectObject(self.dc,self.dib)
        check(gp.GdipCreateBitmapFromScan0(width,height,width*4,0xE200B,self.bits,C.byref(self.bitmap)))
        check(gp.GdipGetImageGraphicsContext(self.bitmap,C.byref(self.graphics)))
        check(gp.GdipCreateFontFamilyFromName('Bahnschrift',None,C.byref(self.family)))
        check(gp.GdipCreateSolidFill(0xFFFFFFFF,C.byref(self.brush)))
        check(gp.GdipCreateSolidFill(0x60000000,C.byref(self.shadow)))
        check(gp.GdipCreateStringFormat(0,0,C.byref(self.format)))
        check(gp.GdipSetStringFormatAlign(self.format,1));check(gp.GdipSetStringFormatLineAlign(self.format,1))
        check(gp.GdipSetTextRenderingHint(self.graphics,3))
        root.bind('<Destroy>',lambda event:self.destroy() if event.widget is root else None,add='+')

    def set_editing(self,active):
        from hud_editor import set_edit_style
        self.editing=bool(active);self.last=None;self.dirty=True
        if self.hwnd:set_edit_style(self.hwnd,self.editing)

    def render(self,value,size,color=0xFFFFFF):
        key=(str(value),int(size),int(color))
        if key==self.last:return
        if not self.last or key[1]!=self.last[1]:
            if self.font:gp.GdipDeleteFont(self.font)
            self.font=P();check(gp.GdipCreateFont(self.family,size*96/72,1,2,C.byref(self.font)))
        check(gp.GdipDeleteBrush(self.brush));self.brush=P()
        check(gp.GdipCreateSolidFill(0xFF000000|key[2],C.byref(self.brush)))
        check(gp.GdipGraphicsClear(self.graphics,0x6016263c if self.editing else 0))
        shadow=RectF(1,1.5,self.width,self.height)
        check(gp.GdipDrawString(self.graphics,key[0],len(key[0]),self.font,C.byref(shadow),self.format,self.shadow))
        rect=RectF(0,0,self.width,self.height)
        check(gp.GdipDrawString(self.graphics,key[0],len(key[0]),self.font,C.byref(rect),self.format,self.brush))
        check(gp.GdipFlush(self.graphics,1))
        self.last=key;self.dirty=True

    def show(self,x,y):
        position=(int(x),int(y))
        if self.dirty or self.position!=position or not self.visible:
            dest=W.POINT(*position);source=W.POINT(0,0);size=Size(self.width,self.height);blend=Blend(0,0,255,1)
            if not u.UpdateLayeredWindow(self.hwnd,self.screen,C.byref(dest),C.byref(size),self.dc,C.byref(source),0,C.byref(blend),2):
                raise C.WinError(C.get_last_error())
            self.position=position;self.dirty=False
        if not self.visible:u.ShowWindow(self.hwnd,4);self.visible=True

    def hide(self):
        if self.visible:u.ShowWindow(self.hwnd,0);self.visible=False
    withdraw=hide

    def pixels(self):return C.string_at(self.bits,self.width*self.height*4)

    def destroy(self):
        if not self.hwnd:return
        self.hide();u.DestroyWindow(self.hwnd);self.hwnd=None
        for resource,name in ((self.font,'GdipDeleteFont'),(self.family,'GdipDeleteFontFamily'),(self.brush,'GdipDeleteBrush'),(self.shadow,'GdipDeleteBrush'),(self.format,'GdipDeleteStringFormat'),(self.graphics,'GdipDeleteGraphics'),(self.bitmap,'GdipDisposeImage')):
            if resource:getattr(gp,name)(resource)
        g.SelectObject(self.dc,self.old);g.DeleteObject(self.dib);g.DeleteDC(self.dc);u.ReleaseDC(None,self.screen)
