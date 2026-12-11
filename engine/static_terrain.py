"""Asynchronous static-map collision loading for external movement."""
import os,json,queue,threading,subprocess,hashlib,math
from pathlib import Path
from map_feed import game_directory,normalize_map_name
from map_locator import locate_map,physics_resource
from map_collision_import import VPK,load_physics_glb
from collision_fast import NativeCollisionWorld

class Terrain:
 def __init__(self,home):self.home=Path(home);self.name=None;self.world=None;self.pending=None;self.failed=None;self.results=queue.Queue();self.message='Collision not loaded';self.closed=False
 def ensure(self,name):
  if name!=self.name:
   if self.world:self.world.close()
   self.world=None;self.name=name;self.failed=None
  while not self.results.empty():
   mapname,world,message=self.results.get_nowait()
   if mapname==name and not self.closed:
    self.world=world;self.message=message
    if world is None:self.failed=mapname
   elif world:world.close()
   if self.pending==mapname:self.pending=None
  if not self.world and self.pending is None and self.failed!=name:
   self.pending=name;self.message='Loading '+name+' collision';threading.Thread(target=self._load,args=(name,),daemon=True).start()
  return self.world
 def _load(self,name):
  world=None
  try:
   normalized=normalize_map_name(name)
   if normalized is None:raise ValueError('Invalid map identifier')
   name=normalized
   vpk=locate_map(game_directory(),name);archive=VPK(vpk);resource=physics_resource(archive,name);fingerprint=hashlib.sha256(archive.read(resource)).hexdigest()
   folder=self.home/'collision-work'/name;folder.mkdir(parents=True,exist_ok=True);manifest=folder/'runtime-source.json';physics=folder/'world_physics_physics.glb'
   try:cached=json.loads(manifest.read_text())['sha256']==fingerprint
   except (OSError,ValueError,KeyError):cached=False
   if not cached or not physics.is_file():
    tool=Path(json.loads((self.home/'collision-tool.json').read_text())['path'])
    command=[str(tool),'--input',str(vpk),'--vpk_filepath',resource,'--output',str(folder/'world_physics.glb'),'--gltf_export_format','glb']
    with (folder/'runtime-export.log').open('w',encoding='utf-8') as log:subprocess.run(command,stdout=log,stderr=subprocess.STDOUT,timeout=300,check=True,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
    if not physics.is_file():raise ValueError('Physics GLB missing')
    manifest.write_text(json.dumps({'sha256':fingerprint}))
   world=load_physics_glb(physics,profile='source2viewer_21',world_factory=NativeCollisionWorld)
   message='Static collision ready'
  except Exception as error:message='Collision load failed for '+name;self.results.put((name,None,message+': '+str(error)));return
  if self.closed:world.close()
  else:self.results.put((name,world,message))
 def close(self):
  self.closed=True
  if self.world:self.world.close();self.world=None
  while not self.results.empty():
   name,world,message=self.results.get_nowait()
   if world:world.close()
