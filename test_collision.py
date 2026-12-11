import unittest,sys,tempfile,json,struct,zlib,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parent/'engine'))
from collision import CollisionWorld
from map_collision_import import VPK,load_physics_glb

def floor(z=0,x0=-100,y0=-100,x1=100,y1=100):
 return [((x0,y0,z),(x1,y0,z),(x1,y1,z)),((x0,y0,z),(x1,y1,z),(x0,y1,z))]

def glb(path,translation=(0,0,0),bad=False):
 data=struct.pack('<9f3H',-100,-100,0,100,-100,0,0,100,0,0,1,7 if bad else 2);data+=b'\0'*((-len(data))%4)
 doc={'asset':{'version':'2.0'},'buffers':[{'byteLength':len(data)}],'bufferViews':[{'buffer':0,'byteOffset':0,'byteLength':36},{'buffer':0,'byteOffset':36,'byteLength':6}],'accessors':[{'bufferView':0,'count':3,'componentType':5126,'type':'VEC3'},{'bufferView':1,'count':3,'componentType':5123,'type':'SCALAR'}],'meshes':[{'primitives':[{'attributes':{'POSITION':0},'indices':1}]}],'nodes':[{'translation':list(translation),'mesh':0}],'scenes':[{'nodes':[0]}],'scene':0}
 j=json.dumps(doc).encode();j+=b' '*((-len(j))%4)
 raw=struct.pack('<III',0x46546c67,2,12+8+len(j)+8+len(data))+struct.pack('<II',len(j),0x4e4f534a)+j+struct.pack('<II',len(data),0x004e4942)+data;path.write_bytes(raw)

class CollisionTests(unittest.TestCase):
 def test_floor_hull_contact(self):
  hit=CollisionWorld(floor()).ground((0,0,32),(-16,-16,0),(16,16,54),64,budget_seconds=.1)
  self.assertTrue(hit.valid and hit.hit);self.assertAlmostEqual(hit.fraction,.5);self.assertAlmostEqual(hit.end[2],0);self.assertGreater(hit.normal[2],.99);self.assertFalse(hit.start_solid)
 def test_reversed_winding(self):
  hit=CollisionWorld([tuple(reversed(t)) for t in floor()]).ground((0,0,10),(-16,-16,0),(16,16,54),20,budget_seconds=.1);self.assertAlmostEqual(hit.end[2],0);self.assertGreater(hit.normal[2],.99)
 def test_stairs_choose_nearest_surface(self):
  hit=CollisionWorld(floor()+floor(16,-10,-10,10,10)).ground((0,0,40),(-2,-2,0),(2,2,54),64,budget_seconds=.1);self.assertAlmostEqual(hit.end[2],16)
 def test_hull_edge_is_not_center_ray(self):
  world=CollisionWorld(floor(0,10,-20,30,20));box=world.ground((0,0,32),(-16,-16,0),(16,16,54),64,budget_seconds=.1);ray=world.ground((0,0,32),(0,0,0),(0,0,0),64,budget_seconds=.1);self.assertTrue(box.hit);self.assertFalse(ray.hit)
 def test_ramp(self):
  world=CollisionWorld([((-100,-100,-100),(100,-100,100),(100,100,100)),((-100,-100,-100),(100,100,100),(-100,100,-100))]);hit=world.ground((0,0,40),(0,0,0),(0,0,0),64,budget_seconds=.1);self.assertTrue(hit.hit);self.assertAlmostEqual(hit.end[2],0,places=5);self.assertAlmostEqual(hit.normal[2],2**-.5,places=5)
 def test_vertical_wall(self):
  w=CollisionWorld([((0,-100,-100),(0,100,-100),(0,100,100)),((0,-100,-100),(0,100,100),(0,-100,100))]);hit=w.sweep((-50,0,0),(50,0,0),(-5,-5,-5),(5,5,5),budget_seconds=.1);self.assertAlmostEqual(hit.end[0],-5);self.assertLess(hit.normal[0],-.99)
 def test_moving_away_from_contact(self):
  hit=CollisionWorld(floor()).sweep((0,0,0),(0,0,10),(-16,-16,0),(16,16,54),budget_seconds=.1);self.assertFalse(hit.hit)
 def test_sliding_along_ground(self):
  hit=CollisionWorld(floor()).sweep((0,0,0),(10,0,0),(-16,-16,0),(16,16,54),budget_seconds=.1);self.assertFalse(hit.hit)
 def test_start_overlap(self):
  hit=CollisionWorld(floor()).ground((0,0,-1),(-16,-16,0),(16,16,54),10,budget_seconds=.1);self.assertTrue(hit.start_solid)
 def test_budget_is_invalid_not_clear_air(self):
  w=CollisionWorld(floor());hit=w.ground((0,0,32),(-16,-16,0),(16,16,54),64,max_tests=1,budget_seconds=.1);self.assertFalse(hit.valid);self.assertEqual(hit.reason,'query budget')
 def test_invalid_query_and_mesh(self):
  w=CollisionWorld(floor());self.assertFalse(w.ground((float('nan'),0,0),(0,0,0),(0,0,0)).valid)
  with self.assertRaises(ValueError):CollisionWorld([((0,0,0),)*3])
 def test_bvh_prunes_distant_geometry(self):
  triangles=[]
  for x in range(32):
   for y in range(32):triangles.extend(floor(0,x*128,y*128,x*128+100,y*128+100))
  hit=CollisionWorld(triangles).ground((40,40,32),(-16,-16,0),(16,16,54),64,budget_seconds=.1);self.assertTrue(hit.hit);self.assertLess(hit.triangles_tested,32)
 def test_glb_scene_transform(self):
  with tempfile.TemporaryDirectory() as folder:
   p=Path(folder)/'physics.glb';glb(p,(0,0,16));w=load_physics_glb(p);hit=w.ground((0,0,40),(-2,-2,0),(2,2,54),64,budget_seconds=.1);self.assertAlmostEqual(hit.end[2],16)
 def test_glb_bad_index_rejected(self):
  with tempfile.TemporaryDirectory() as folder:
   p=Path(folder)/'physics.glb';glb(p,bad=True)
   with self.assertRaises(ValueError):load_physics_glb(p)
 def test_vpk_preload_and_crc(self):
  with tempfile.TemporaryDirectory() as folder:
   p=Path(folder)/'map.vpk';payload=b'physics data';preload=payload[:3];body=payload[3:];entry=struct.pack('<IHHIIH',zlib.crc32(payload)&0xffffffff,len(preload),0x7fff,0,len(body),0xffff);tree=b'vphys_c\0maps/test\0world_physics\0'+entry+preload+b'\0\0\0';p.write_bytes(struct.pack('<III',0x55AA1234,1,len(tree))+tree+body)
   self.assertEqual(VPK(p).read('maps/test/world_physics.vphys_c'),payload);p.write_bytes(p.read_bytes()[:-1]+b'X')
   with self.assertRaises(ValueError):VPK(p).read('maps/test/world_physics.vphys_c')

if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(CollisionTests))
 (Path(__file__).resolve().parent/'release/collision-test.json').write_text(json.dumps({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'real_map_validated':False,'automatic_jumpbug_enabled':False}))
 raise SystemExit(not result.wasSuccessful())
