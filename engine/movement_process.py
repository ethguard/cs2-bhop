"""Keep high-frequency movement polling independent of GUI rendering."""
import multiprocessing as mp
import os
import queue
import sys
import threading
import time
from pathlib import Path
from bhop_core import BhopWorker, runtime_home


class SettingsMirror:
    def __init__(self, values, path):
        self.values=dict(values);self.lock=threading.Lock();self.path=Path(path)
    def snapshot(self):
        with self.lock:return self.values.copy()
    def update(self, **values):
        with self.lock:self.values.update(values)
    def toggle_enabled(self):
        with self.lock:
            self.values['enabled']=not self.values['enabled']
            return self.values['enabled']


class MapMirror:
    def __init__(self):self.name=None;self.received=0.;self.note='Waiting for map reporting'
    def snapshot(self):return self.name if time.monotonic()-self.received<1.5 else None
    def update(self, value):self.name,self.note=value;self.received=time.monotonic()


def run_movement(values, settings_path, home, commands, events, stop, editing, probe):
    os.environ['VELOCITY_HOME']=home
    # Geometry preparation may use another Python thread. Keep its GIL slices
    # short without imposing extra context switches on the GUI interpreter.
    sys.setswitchinterval(.0005)
    settings=SettingsMirror(values,settings_path);feed=MapMirror()
    heartbeat=[time.monotonic()]
    def receive():
        while not stop.is_set():
            try:message=commands.get(timeout=.1)
            except queue.Empty:
                if time.monotonic()-heartbeat[0]>2.:
                    events.put(('log','Movement stopped: menu heartbeat expired'))
                    stop.set()
                continue
            heartbeat[0]=time.monotonic()
            if 'settings' in message:settings.update(**message['settings'])
            if 'map' in message:feed.update(message['map'])
    threading.Thread(target=receive,name='Movement state',daemon=True).start()
    events.put(('movement_process',{'pid':os.getpid()}))
    if probe:
        # Exercise the actual dependency/offset/attach-start path. Offset data
        # is injected and attachment is blocked, so no network/game I/O occurs.
        import bhop_core as core
        from live_offsets import LiveOffsets
        snapshot=LiveOffsets(0x1000,0x2000,0x100,'a'*40,10000,0x3000).validate()
        expected_cache=Path(settings_path).parent/'offsets_cache'
        seen={'cache':False,'attach':False}
        class ProbeFetcher:
            def __init__(self,path):
                assert Path(path)==expected_cache, 'Worker lost the parent settings/cache directory'
                seen['cache']=True
            def fetch(self):return snapshot,True
        startup_stop=threading.Event()
        startup=BhopWorker(events,startup_stop,settings)
        dependency=startup._ensure_pymem()
        assert dependency is not None, 'Packaged movement dependency is missing'
        class WaitingPymem:
            exception=dependency.exception
            @staticmethod
            def Pymem(name):
                seen['attach']=True;startup_stop.set()
                raise dependency.exception.ProcessNotFound(name)
        startup._ensure_pymem=lambda:WaitingPymem
        original_fetcher=core.OffsetFetcher
        try:
            core.OffsetFetcher=ProbeFetcher
            startup.run()
        finally:core.OffsetFetcher=original_fetcher
        assert seen['cache'] and seen['attach'], 'Actual worker startup did not reach the attach boundary'
        intervals=[];previous=time.perf_counter();deadline=previous+.65
        while not stop.is_set() and time.perf_counter()<deadline:
            time.sleep(.001);now=time.perf_counter();intervals.append((now-previous)*1000);previous=now
        ordered=sorted(intervals)
        events.put(('movement_probe',{'pid':os.getpid(),'samples':len(ordered),
                     'startup_offset_cache_contract':True,'dependency_check':True,
                     'p99_poll_ms':ordered[min(len(ordered)-1,int(len(ordered)*.99))] if ordered else None}))
        return
    movement=BhopWorker(events,stop,settings)
    movement.map_feed=feed;movement.hud_edit=editing
    movement.run()


class MovementProcess:
    def __init__(self, events, settings, feed, editing, *, probe=False):
        context=mp.get_context('spawn')
        self.events,self.settings,self.feed,self.hud_edit=events,settings,feed,editing
        self.stop=context.Event();self.edit=context.Event()
        self.commands=context.Queue();self.incoming=context.Queue()
        self.last_settings=None;self.last_map=None;self.sent_at=0.
        self.process=context.Process(target=run_movement,
            args=(settings.snapshot(),str(settings.path),str(runtime_home()),self.commands,self.incoming,self.stop,self.edit,probe),
            name='Velocity movement',daemon=True)

    def start(self):self.process.start();self.sync()
    def is_alive(self):return self.process.is_alive()
    def join(self,timeout=None):self.process.join(timeout)

    def sync(self):
        for _ in range(400):
            try:kind,value=self.incoming.get_nowait()
            except queue.Empty:break
            if kind=='enabled':self.settings.update(enabled=bool(value));self.last_settings=self.settings.snapshot()
            elif kind=='edgejump_enabled':self.settings.update(edgejump_enabled=bool(value));self.last_settings=self.settings.snapshot()
            self.events.put((kind,value))
        if self.hud_edit.is_set():self.edit.set()
        else:self.edit.clear()
        now=time.monotonic();values=self.settings.snapshot()
        map_value=(self.feed.snapshot(),self.feed.note) if self.feed else (None,'Map reporting unavailable')
        message={}
        if values!=self.last_settings:message['settings']=values;self.last_settings=values
        if map_value!=self.last_map or now-self.sent_at>=.35:message['map']=map_value;self.last_map=map_value
        if message and self.process.is_alive():self.commands.put(message);self.sent_at=now
