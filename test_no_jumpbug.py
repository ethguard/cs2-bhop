import sys,json,tempfile,unittest,queue,threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
r=Path(__file__).resolve().parent;sys.path.insert(0,str(r/'engine'))
import bhop_core as core
from live_offsets import LiveOffsets

class WorkerTests(unittest.TestCase):
 def run_worker(self,frames,fail_once=False,automatic_mode=False,auto_factory=None,edge_mode=False,edge_factory=None,jumpbug_enabled=True):
   stop=threading.Event();events=queue.Queue();writes=[];state={'i':-1,'time':0.,'failed':False}
   frame=lambda:frames[max(0,state['i'])]
   class Memory:
    process_id=44;process_handle=1;closed=False
    def read_longlong(self,address):return 0x10000
    def read_uint(self,address):return int(frame().get('ground',False))
    def read_float(self,address):return frame().get('vz',-200)
    def read_int(self,address):return 10000
    def write_longlong(self,address,value):
     if fail_once and address==0x102108 and not state['failed']:state['failed']=True;raise OSError('write failed')
     writes.append((address,value))
    def close_process(self):self.closed=True
   memory=Memory();module=SimpleNamespace(lpBaseOfDll=0x100000,SizeOfImage=0x10000)
   fake=SimpleNamespace(Pymem=lambda _:memory,process=SimpleNamespace(module_from_name=lambda *a:module))
   edit=threading.Event()
   def focus():
    state['i']+=1
    if frame().get('edit',False):edit.set()
    else:edit.clear()
    return 44 if frame().get('focus',True) else 99
   def key(code):
    if code==0x23:return state['i']>=len(frames)-1
    if code==0x56:return frame().get('held',False)
    if code==0x58:return frame().get('edge_key',False)
    if code==32:return frame().get('space',False)
    return False
   def clock():state['time']+=.004;return state['time']
   with tempfile.TemporaryDirectory() as folder:
    settings=core.SettingsStore(Path(folder)/'settings.json');settings.update(jumpbug_enabled=jumpbug_enabled,jumpbug_auto=automatic_mode,edgejump_enabled=edge_mode)
    worker=core.BhopWorker(events,stop,settings);worker.offset_snapshot=LiveOffsets(0x1000,0x2000,0x100,'a'*40,10000,0x3000,0x200,0x2100)
    worker.hud_edit=edit;worker._ensure_pymem=lambda:fake;worker._fetch_offsets=lambda:True
    with patch.object(core,'EdgeJump',edge_factory or core.EdgeJump),patch.object(core,'OFFSET_LOCAL_PLAYER_PAWN',0x1000),patch.object(core,'OFFSET_JUMP_BUTTON',0x2000),patch.object(core,'OFFSET_FLAGS',0x100),patch.object(core,'foreground_process_id',focus),patch.object(core,'key_held',key),patch.object(core,'verify_runtime_build',lambda *a:10000),patch.object(core.time,'perf_counter',clock),patch.object(core.time,'sleep',lambda _:None):worker.run()
   self.assertTrue(memory.closed);self.last_events=list(events.queue);self.assertIn('stopped',[kind for kind,value in events.queue]);return writes
 def test_edit_hud_pauses_movement_input(self):
   writes=self.run_worker([{'space':True,'ground':True,'edit':True}],jumpbug_enabled=False,edge_mode=True);self.assertEqual(writes,[])
 def test_manual_space_still_works_with_edge_enabled(self):
   writes=self.run_worker([{'space':True,'ground':True}],jumpbug_enabled=False,edge_mode=True);self.assertIn((0x102000,65537),writes)
 def test_edge_hotkey_toggles_once_per_press(self):
   self.run_worker([{'edge_key':True},{'edge_key':True},{'edge_key':False},{'edge_key':True}],jumpbug_enabled=False)
   self.assertEqual([value for kind,value in self.last_events if kind=='edgejump_enabled'],[True,False])
 def test_old_jumpbug_key_does_nothing(self):
  writes=self.run_worker([{'held':True,'ground':False},{'held':False,'ground':False}],jumpbug_enabled=True,automatic_mode=True)
  self.assertEqual(writes,[])
  self.assertFalse(any('jumpbug' in kind for kind,value in self.last_events))
 def test_old_jumpbug_settings_do_not_block_bhop(self):
  writes=self.run_worker([{'held':True,'space':True,'ground':True}],jumpbug_enabled=True,automatic_mode=True)
  self.assertIn((0x102000,65537),writes)
  self.assertFalse(any(address in (0x102100,0x102108) for address,value in writes))

if __name__=='__main__':
 result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(WorkerTests))
 (r/'engine/no-jumpbug-worker-test.json').write_text(json.dumps({'tests':result.testsRun,'failures':len(result.failures),'errors':len(result.errors),'game_attached':False}))
 raise SystemExit(not result.wasSuccessful())
