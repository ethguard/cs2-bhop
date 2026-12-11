"""Static triangle collision queries outside the game process.

Sweeps use continuous separating-axis tests against a BVH. Results explicitly
fail on a query budget overrun; a timeout must never be treated as clear air.
This module supplies geometry queries, not a verified CS2 movement simulator.
"""
from __future__ import annotations
from dataclasses import dataclass
import math
import time

Vec = tuple[float, float, float]
EPS = 1e-8

def add(a,b): return tuple(a[i]+b[i] for i in range(3))
def sub(a,b): return tuple(a[i]-b[i] for i in range(3))
def mul(a,s): return tuple(v*s for v in a)
def dot(a,b): return sum(a[i]*b[i] for i in range(3))
def cross(a,b): return (a[1]*b[2]-a[2]*b[1],a[2]*b[0]-a[0]*b[2],a[0]*b[1]-a[1]*b[0])
def finite(v): return len(v)==3 and all(math.isfinite(x) and abs(x)<1e8 for x in v)

@dataclass(frozen=True)
class Trace:
    valid: bool
    hit: bool = False
    fraction: float = 1.0
    end: Vec = (0.,0.,0.)
    normal: Vec = (0.,0.,0.)
    start_solid: bool = False
    reason: str = ''
    triangles_tested: int = 0

@dataclass
class Node:
    low: Vec
    high: Vec
    left: Node | None = None
    right: Node | None = None
    ids: tuple[int,...] = ()

def segment_box(start,delta,low,high,extents,limit=1.):
    lo,hi=0.,limit
    for i in range(3):
        a,b=low[i]-extents[i],high[i]+extents[i]
        if abs(delta[i])<EPS:
            if start[i]<a-EPS or start[i]>b+EPS:return None
        else:
            t0,t1=(a-start[i])/delta[i],(b-start[i])/delta[i]
            if t0>t1:t0,t1=t1,t0
            lo,hi=max(lo,t0),min(hi,t1)
            if lo>hi+EPS:return None
    return lo

def sweep_triangle(center,delta,extents,triangle):
    a,b,c=triangle;edges=(sub(b,a),sub(c,b),sub(a,c))
    normal=cross(edges[0],sub(c,a))
    if dot(normal,normal)<EPS*EPS:return None
    basis=((1.,0.,0.),(0.,1.,0.),(0.,0.,1.))
    # Triangle normal first makes equivalent face/box axes return its normal.
    axes=[normal,*basis]+[cross(edge,axis) for edge in edges for axis in basis]
    enter,leave=-math.inf,math.inf;contact=(0.,0.,0.);inside=True
    for axis in axes:
        length=math.sqrt(dot(axis,axis))
        if length<EPS:continue
        axis=mul(axis,1/length)
        values=(dot(a,axis),dot(b,axis),dot(c,axis))
        minimum,maximum=min(values),max(values)
        radius=sum(extents[i]*abs(axis[i]) for i in range(3))
        position,speed=dot(center,axis),dot(delta,axis)
        low,high=minimum-radius,maximum+radius
        inside=inside and low+EPS<position<high-EPS
        if abs(speed)<EPS:
            if position<low-EPS or position>high+EPS:return None
            if radius>EPS and (position<=low+EPS or position>=high-EPS):return None
            continue
        t0,t1=(low-position)/speed,(high-position)/speed
        axis_normal=mul(axis,-1 if speed>0 else 1)
        if t0>t1:t0,t1=t1,t0
        if t0>enter+EPS:enter,contact=t0,axis_normal
        leave=min(leave,t1)
        if enter>leave+EPS:return None
    if leave<-EPS or enter>1+EPS:return None
    # A touching surface behind a box moving away is not a new collision.
    if enter<-EPS and leave<=EPS and not inside:return None
    return max(0.,min(1.,enter)),contact,inside

class CollisionWorld:
    def __init__(self,triangles,*,max_triangles=2_000_000):
        self.triangles=[];self.bounds=[]
        for triangle in triangles:
            if len(triangle)!=3 or not all(finite(v) for v in triangle):raise ValueError('Invalid collision triangle')
            triangle=tuple(tuple(map(float,v)) for v in triangle)
            if dot(cross(sub(triangle[1],triangle[0]),sub(triangle[2],triangle[0])),cross(sub(triangle[1],triangle[0]),sub(triangle[2],triangle[0])))<EPS*EPS:continue
            if len(self.triangles)>=max_triangles:raise ValueError('Collision mesh exceeds triangle limit')
            self.triangles.append(triangle)
            self.bounds.append((tuple(min(v[i] for v in triangle) for i in range(3)),tuple(max(v[i] for v in triangle) for i in range(3))))
        if not self.triangles:raise ValueError('Collision mesh is empty')
        self.root=self._build(list(range(len(self.triangles))))

    def _build(self,ids):
        low=tuple(min(self.bounds[n][0][i] for n in ids) for i in range(3))
        high=tuple(max(self.bounds[n][1][i] for n in ids) for i in range(3))
        if len(ids)<=8:return Node(low,high,ids=tuple(ids))
        axis=max(range(3),key=lambda i:high[i]-low[i]);ids.sort(key=lambda n:self.bounds[n][0][axis]+self.bounds[n][1][axis]);mid=len(ids)//2
        return Node(low,high,self._build(ids[:mid]),self._build(ids[mid:]))

    def sweep(self,start,end,mins,maxs,*,budget_seconds=.003,max_tests=2048):
        if not all(finite(v) for v in (start,end,mins,maxs)) or any(mins[i]>maxs[i] for i in range(3)):
            return Trace(False,reason='invalid query')
        if budget_seconds<=0 or max_tests<=0:return Trace(False,reason='query budget')
        deadline=time.perf_counter()+budget_seconds
        offset=mul(add(mins,maxs),.5);extents=mul(sub(maxs,mins),.5)
        center=add(start,offset);delta=sub(end,start);best=1.;hit=False;contact=(0.,0.,0.);solid=False;tests=0
        stack=[self.root];visited=0
        while stack:
            node=stack.pop();visited+=1
            if visited%16==0 and time.perf_counter()>deadline:return Trace(False,reason='query budget',triangles_tested=tests)
            if segment_box(center,delta,node.low,node.high,extents,best) is None:continue
            if node.ids:
                for n in node.ids:
                    tests+=1
                    if tests>max_tests or time.perf_counter()>deadline:return Trace(False,reason='query budget',triangles_tested=tests-1)
                    result=sweep_triangle(center,delta,extents,self.triangles[n])
                    if result is not None:
                        fraction,normal,start_solid=result
                        if fraction<=best+EPS:
                            if not hit or fraction<best-EPS or start_solid or normal[2]>contact[2]:
                                best,contact=fraction,normal
                            hit=True;solid=solid or start_solid
            else:
                for child in (node.left,node.right):
                    if child is not None:stack.append(child)
        return Trace(True,hit,best,add(start,mul(delta,best)),contact,solid,triangles_tested=tests)

    def ground(self,origin,mins,maxs,distance=64.,**limits):
        if not math.isfinite(distance) or not 0<distance<=8192:return Trace(False,reason='invalid ground distance')
        return self.sweep(origin,add(origin,(0.,0.,-distance)),mins,maxs,**limits)
