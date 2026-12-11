"""Experimental predictive edge jump against the external static-map world."""
import math
class EdgeJump:
 HOLD=.016
 def __init__(self,feed,terrain):self.feed=feed;self.terrain=terrain;self.jump_owned=False;self.release_at=0.;self.retry_at=0.;self.map=None;self.pawn=None
 @property
 def busy(self):return self.jump_owned
 def cancel(self,write):
  if self.jump_owned:write('jump_up');self.jump_owned=False
  self.map=self.pawn=None
 def step(self,pm,snapshot,pawn,grounded,now,write):
  name=self.feed.snapshot() if self.feed else None
  if not name:self.cancel(write);return self.feed.note if self.feed else 'Map reporting unavailable'
  if name!=self.map or pawn!=self.pawn:self.cancel(write);self.map=name;self.pawn=pawn;self.retry_at=0.
  if self.jump_owned:
   if now>=self.release_at:write('jump_up');self.jump_owned=False
   return 'Edge jump attempt sent'
  if not grounded:return 'Waiting for ground'
  world=self.terrain.ensure(name)
  if world is None:return self.terrain.message
  required=('scene_pointer','scene_origin','collision','collision_mins','collision_maxs','health','move_type','velocity')
  if any(getattr(snapshot,k,None) is None for k in required):return 'Edge jump fields unavailable; reconnect'
  if pm.read_int(pawn+snapshot.health)<=0 or pm.read_bytes(pawn+snapshot.move_type,1)[0]!=2:return 'Paused: player not alive/walking'
  scene=pm.read_longlong(pawn+snapshot.scene_pointer);collision=pm.read_longlong(pawn+snapshot.collision) if snapshot.collision_is_pointer else pawn+snapshot.collision
  from bhop_core import valid_entity_pointer
  if not valid_entity_pointer(scene) or not valid_entity_pointer(collision):return 'Player hull unavailable'
  read=lambda address:tuple(pm.read_float(address+i*4) for i in range(3))
  origin,mins,maxs,velocity=read(scene+snapshot.scene_origin),read(collision+snapshot.collision_mins),read(collision+snapshot.collision_maxs),read(pawn+snapshot.velocity)
  if not all(math.isfinite(v) and abs(v)<100000 for vec in (origin,mins,maxs,velocity) for v in vec) or any(mins[i]>maxs[i] for i in range(3)) or not 20<maxs[2]-mins[2]<100 or any(maxs[i]-mins[i]>80 for i in range(2)):return 'Invalid movement data'
  if abs(velocity[2])>25 or math.hypot(*velocity[:2])<10:return 'Edge jump ready'
  if now<self.retry_at:return 'Waiting for takeoff'
  ground=world.ground(origin,mins,maxs,4,budget_seconds=.001)
  if not ground.valid:return 'Collision query budget exceeded'
  if not ground.hit or ground.start_solid or ground.normal[2]<.7 or ground.fraction*4>1.25:return 'Ground alignment unavailable'
  future=(origin[0]+velocity[0]/64,origin[1]+velocity[1]/64,origin[2])
  path=world.sweep(origin,future,mins,maxs,budget_seconds=.001)
  if not path.valid:return 'Collision query budget exceeded'
  if path.hit:return 'Edge jump ready'
  ahead=world.ground(future,mins,maxs,32,budget_seconds=.001)
  if not ahead.valid:return 'Collision query budget exceeded'
  # Ordinary steps and stairs should not manufacture a jump.
  if ahead.start_solid or (ahead.hit and ahead.normal[2]>=.7 and ahead.fraction*32<=18.1):return 'Edge jump ready'
  self.jump_owned=True;self.release_at=now+self.HOLD;self.retry_at=now+.2
  write('jump_down');return 'Edge jump attempt sent'
