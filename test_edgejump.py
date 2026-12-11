import sys,unittest,json
from pathlib import Path
from types import SimpleNamespace
p=Path(__file__).resolve().parent;sys.path.insert(0,str(p/'engine'))
from edgejump import EdgeJump
from collision_fast import NativeCollisionWorld
from test_collision import floor
class Feed:
 note='Waiting for map'
 name='de_mirage'
 def snapshot(self):return self.name
class Terrain:
 def __init__(self,triangles):self.world=NativeCollisionWorld(triangles)
 def ensure(self,name):return self.world
class Memory:
 x=15.;y=0.;z=.03125;vx=250.;vy=0.;vz=0.;health=100;move=2
 def read_int(self,address):return self.health
 def read_bytes(self,address,count):return bytes([self.move])
 def read_longlong(self,address):return 0x20000 if address==0x10010 else 0x30000
 def read_float(self,address):return {0x20020:self.x,0x20024:self.y,0x20028:self.z,0x30010:-16,0x30014:-16,0x30018:0,0x30020:16,0x30024:16,0x30028:72,0x10040:self.vx,0x10044:self.vy,0x10048:self.vz}[address]
snapshot=SimpleNamespace(scene_pointer=0x10,scene_origin=0x20,collision=0x18,collision_is_pointer=True,collision_mins=0x10,collision_maxs=0x20,velocity=0x40,health=0x50,move_type=0x54)
class EdgeTests(unittest.TestCase):
 def setup_edge(self,extra=()):
  terrain=Terrain(floor(0,-100,-100,0,100)+list(extra));self.addCleanup(terrain.world.close);return EdgeJump(Feed(),terrain),Memory(),[]
 def test_predicts_edge_before_ground_flag_is_lost(self):
  edge,pm,writes=self.setup_edge();self.assertEqual(edge.step(pm,snapshot,0x10000,True,0,writes.append),'Edge jump attempt sent');self.assertEqual(writes,['jump_down']);self.assertTrue(edge.busy)
  edge.step(pm,snapshot,0x10000,False,.02,writes.append);self.assertEqual(writes,['jump_down','jump_up'])
 def test_no_repeated_press_before_takeoff(self):
  edge,pm,writes=self.setup_edge()
  for now in (0,.005,.02,.03,.1):edge.step(pm,snapshot,0x10000,True,now,writes.append)
  self.assertEqual(writes,['jump_down','jump_up'])
 def test_flat_ground_no_jump(self):
  edge,pm,writes=self.setup_edge();pm.x=-50;edge.step(pm,snapshot,0x10000,True,0,writes.append);self.assertEqual(writes,[])
 def test_small_step_does_not_jump(self):
  edge,pm,writes=self.setup_edge(floor(-8,0,-100,200,100));edge.step(pm,snapshot,0x10000,True,0,writes.append);self.assertEqual(writes,[])
 def test_wall_is_not_mistaken_for_edge(self):
  wall=[((33,-100,-100),(33,100,-100),(33,100,100)),((33,-100,-100),(33,100,100),(33,-100,100))]
  edge,pm,writes=self.setup_edge(wall);edge.step(pm,snapshot,0x10000,True,0,writes.append);self.assertEqual(writes,[])
 def test_airborne_stationary_ladder_and_dead_do_not_jump(self):
  edge,pm,writes=self.setup_edge();edge.step(pm,snapshot,0x10000,False,0,writes.append)
  pm.vx=0;edge.step(pm,snapshot,0x10000,True,0,writes.append);pm.vx=250;pm.move=9;edge.step(pm,snapshot,0x10000,True,0,writes.append);pm.move=2;pm.health=0;edge.step(pm,snapshot,0x10000,True,0,writes.append);self.assertEqual(writes,[])
 def test_cancel_releases_owned_jump(self):
  edge,pm,writes=self.setup_edge();edge.step(pm,snapshot,0x10000,True,0,writes.append);edge.cancel(writes.append);self.assertEqual(writes,['jump_down','jump_up']);self.assertFalse(edge.busy)
 def test_missing_map_does_not_issue_press(self):
  edge,pm,writes=self.setup_edge();edge.feed.name=None;edge.step(pm,snapshot,0x10000,True,0,writes.append);self.assertEqual(writes,[])
if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(EdgeTests));(p/'release/edgejump-test.json').write_text(json.dumps({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'live_gameplay_tested':False}));raise SystemExit(not result.wasSuccessful())
