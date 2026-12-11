"""Native collision library loaded only into this external process."""
import ctypes,array,sys,math
from pathlib import Path
from collision import Trace,add
class Result(ctypes.Structure):
 _fields_=[('valid',ctypes.c_int),('hit',ctypes.c_int),('solid',ctypes.c_int),('tests',ctypes.c_int),('fraction',ctypes.c_double),('end',ctypes.c_double*3),('normal',ctypes.c_double*3)]
class NativeCollisionWorld:
 def __init__(self,triangles):
  location=Path(getattr(sys,'_MEIPASS',Path(__file__).parent))/'Velocity.Collision.dll'
  self.dll=ctypes.CDLL(str(location));self.dll.vc_create.argtypes=[ctypes.POINTER(ctypes.c_float),ctypes.c_uint32];self.dll.vc_create.restype=ctypes.c_void_p;self.dll.vc_destroy.argtypes=[ctypes.c_void_p];self.dll.vc_trace.argtypes=[ctypes.c_void_p]+[ctypes.POINTER(ctypes.c_double)]*4+[ctypes.c_double,ctypes.c_uint32,ctypes.POINTER(Result)];self.dll.vc_trace.restype=ctypes.c_int
  data=array.array('f');self.triangle_count=0
  for triangle in triangles:
   if len(triangle)!=3 or any(len(point)!=3 for point in triangle):raise ValueError('Invalid triangle shape')
   self.triangle_count+=1
   if self.triangle_count>4_000_000:raise ValueError('Collision mesh exceeds limit (4 million triangles)')
   data.extend(v for point in triangle for v in point)
  buffer=(ctypes.c_float*len(data)).from_buffer(data);self.handle=self.dll.vc_create(buffer,self.triangle_count)
  if not self.handle:raise ValueError('Native collision build failed')
 def close(self):
  if getattr(self,'handle',None):self.dll.vc_destroy(self.handle);self.handle=None
 def __del__(self):self.close()
 def sweep(self,start,end,mins,maxs,*,budget_seconds=.003,max_tests=2048):
  if not self.handle:return Trace(False,reason='collision closed')
  if not all(len(v)==3 and all(math.isfinite(x) and abs(x)<1e8 for x in v) for v in (start,end,mins,maxs)):return Trace(False,reason='invalid query')
  result=Result();ok=self.dll.vc_trace(self.handle,*[(ctypes.c_double*3)(*v) for v in (start,end,mins,maxs)],budget_seconds*1000,max_tests,ctypes.byref(result))
  return Trace(bool(ok),bool(result.hit) if ok else False,result.fraction,tuple(result.end),tuple(result.normal),bool(result.solid),'query budget' if not ok else '',result.tests)
 def ground(self,origin,mins,maxs,distance=64.,**limits):
  if not math.isfinite(distance) or not 0<distance<=8192:return Trace(False,reason='invalid ground distance')
  return self.sweep(origin,add(origin,(0,0,-distance)),mins,maxs,**limits)
