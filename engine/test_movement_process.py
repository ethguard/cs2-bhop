"""Exercise the actual spawned executable while the parent is busy; no game I/O."""
import json,os,queue,tempfile,threading,time
from pathlib import Path
from bhop_core import SettingsStore
from movement_process import MovementProcess

def run_probe():
    with tempfile.TemporaryDirectory() as folder:
        events=queue.Queue();settings=SettingsStore(Path(folder)/'settings.json')
        process=MovementProcess(events,settings,None,threading.Event(),probe=True)
        process.start();result=None;ready=False;deadline=time.perf_counter()+15
        try:
            while time.perf_counter()<deadline:
                process.sync()
                while not events.empty():
                    kind,value=events.get_nowait()
                    if kind=='movement_process':ready=True
                    if kind=='movement_probe':result=value
                if result:break
                if ready:
                    # Busy parent Python, representing graph/control animation work.
                    end=time.perf_counter()+.025
                    while time.perf_counter()<end:sum(i*i for i in range(500))
                else:time.sleep(.01)
            assert result is not None, 'Movement child failed to start/answer'
            assert result['pid']!=os.getpid(), 'Movement still runs in the GUI process'
            assert result['samples']>50, result
            assert result['startup_offset_cache_contract'] and result['dependency_check'], result
            return result
        finally:
            process.stop.set();process.join(5)
            assert not process.is_alive(), 'Movement child failed to stop'

if __name__=='__main__':
    import multiprocessing
    multiprocessing.freeze_support()
    print(json.dumps(run_probe()))
