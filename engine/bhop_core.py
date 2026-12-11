"""Runtime, settings, and process-attachment code for Velocity.
The UI lives in ``cs2_bhop.py``. Keeping non-visual behavior here makes the
application easier to maintain and test without opening a Tk window.
"""
from __future__ import annotations
import ctypes
import json
import math
import queue
import threading
import time
import traceback
from live_offsets import OffsetFetcher
from jump_timing import JumpTiming
from static_terrain import Terrain
from edgejump import EdgeJump
import os
import sys
from pathlib import Path

def runtime_home():
    """Keep collision tools/cache beside the executable, outside frozen extraction."""
    override = os.environ.get('VELOCITY_HOME')
    if override:
        return Path(override)
    if getattr(sys, 'frozen', False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent
CHANGELOG = (
    ("2.4.4", "High-resolution jump polling and immediate focus detection."),
    ("2.4.0", "Velocity console interface with pink ASCII branding and verified updates."),
    ("2.3.0", "Current CS2 offsets, real ground flags, cached offset refresh, and the corrected update channel."),
    ("2.2.0", "A dedicated updates workspace, live themes, and safer stable update delivery."),
    ("2.0.0", "Dashboard refresh, saved settings, presets, debug logging, and keybind controls."),
    ("1.3.0", "Added single-instance protection and per-session logs."),
    ("1.0.0", "Initial desktop release."),
)
# Built-in values are diagnostic defaults only. Attachment requires a verified snapshot.
OFFSET_LOCAL_PLAYER_PAWN = 0x2569948
OFFSET_JUMP_BUTTON = 0x2238460
OFFSET_JUMP_HANDLED = OFFSET_JUMP_BUTTON + 8
OFFSET_FLAGS = 0x3F4
FL_ONGROUND = 1
BHOP_KEY = 0x20
DEFAULT_SETTINGS = {
    "toggle_key": 0x2D,  # Insert
    "exit_key": 0x23,  # End
    "menu_toggle_key": 0x74,  # F5
    "menu_toggle_modifiers": 0,
    "enabled": True,
    "edgejump_enabled": False,
    "edgejump_key": 0x58,  # X: optional on/off toggle
    "debug_mode": False,
    "preset": "Default",
    "theme": "Dark",
    "auto_check_updates": True,
    "speed_overlay": True,
    "watermark_enabled": True,
    "watermark_gif": True,
    "watermark_gif_type": 0,
    "watermark_gif_size": 28,
    "watermark_x": 100,
    "watermark_y": 0,
    "velocity_x": 50,
    "velocity_y": 85,
    "velocity_font_size": 28,
}
OVERLAY_LIMITS = {
    "watermark_gif_size": (16, 128),
    "watermark_x": (0, 100), "watermark_y": (0, 100),
    "velocity_x": (0, 100), "velocity_y": (0, 100),
    "velocity_font_size": (18, 64),
}
PRESETS = {
    "Default": {"toggle_key": 0x2D, "exit_key": 0x23, "menu_toggle_key": 0x74, "menu_toggle_modifiers": 0},
    "Function Keys": {"toggle_key": 0x75, "exit_key": 0x76, "menu_toggle_key": 0x74, "menu_toggle_modifiers": 0},  # F6 / F7 / F5
    "Home + End": {"toggle_key": 0x24, "exit_key": 0x23, "menu_toggle_key": 0x74, "menu_toggle_modifiers": 0},
}
user32 = ctypes.WinDLL("user32", use_last_error=True)
# Declare return types explicitly so ctypes does not truncate 64-bit handles
# to 32 bits on x86-64 Windows — an unprototyped call returns c_int (32-bit)
# which will be 0 when the real HWND value doesn't fit, making every focus
# check fail silently.
user32.GetForegroundWindow.restype = ctypes.c_void_p
user32.GetWindowThreadProcessId.argtypes = (ctypes.c_void_p, ctypes.POINTER(ctypes.c_ulong))
user32.GetWindowThreadProcessId.restype = ctypes.c_ulong
def key_held(key: int) -> bool:
    return (user32.GetAsyncKeyState(key) & 0x8000) != 0
def valid_entity_pointer(value: int) -> bool:
    return type(value) is int and 0x10000 <= value < 0x0000800000000000 and value % 8 == 0
def verify_runtime_build(pm, engine_module, snapshot):
    if engine_module is None or snapshot is None:
        raise ValueError("The game build could not be verified.")
    rva = snapshot.engine_build
    size = engine_module.SizeOfImage
    base = engine_module.lpBaseOfDll
    if not 0 <= rva <= size - 4:
        raise ValueError("The build offset is outside engine2.dll.")
    actual = pm.read_int(base + rva)
    if (actual == 0 and rva == 0x6B2D1C and snapshot.build_number == 14201
            and snapshot.revision == "615c774b2b4edeac8851b40c5d141555582c8754"
            and size == 0xA0A000):
        signature = bytes.fromhex("89053ecb4a00488d0d67c27a00ff15c9993000488b0d2a4e")
        if pm.read_bytes(base + 0x2061D4, len(signature)) == signature:
            actual = pm.read_int(base + 0x6B2D18)
    if actual != snapshot.build_number:
        raise ValueError(f"Offset build {snapshot.build_number} does not match CS2 build {actual}. Restart after the offset source updates.")
    return actual
def foreground_process_id() -> int | None:
    """Return the process ID that owns the foreground window, if any."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    process_id = ctypes.c_ulong()
    thread_id = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
    return process_id.value if thread_id and process_id.value else None
def movement_sample(pm, client_base, snapshot, focused, now):
    """Read finite horizontal velocity without writing or guessing an offset."""
    sample = {"speed": None, "grounded": None, "focused": focused,
              "time": now, "reason": "Waiting for a player"}
    try:
        if snapshot.velocity is None:
            sample["reason"] = "Velocity field unavailable in offset snapshot"
            return sample
        player = pm.read_longlong(client_base + snapshot.pawn)
        if valid_entity_pointer(player):
            vx = pm.read_float(player + snapshot.velocity)
            vy = pm.read_float(player + snapshot.velocity + 4)
            speed = math.hypot(vx, vy)
            if math.isfinite(speed) and speed <= 100000:
                sample.update(speed=speed, grounded=bool(pm.read_uint(player + snapshot.flags) & FL_ONGROUND), reason="")
            else:
                sample["reason"] = "Movement data unavailable"
    except Exception:
        sample["reason"] = "Movement data unavailable"
    return sample
class SettingsStore:
    """Thread-safe JSON-backed user preferences."""
    def __init__(self, path: Path):
        self.path = path
        self._lock = threading.Lock()
        self._values = DEFAULT_SETTINGS.copy()
        self._load()
    def _load(self):
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(loaded, dict):
                raise ValueError("Settings root must be an object")
            for key, default in DEFAULT_SETTINGS.items():
                value = loaded.get(key, default)
                if key in ("toggle_key", "exit_key", "menu_toggle_key", "edgejump_key"):
                    if not isinstance(value, int) or not 1 <= value <= 255:
                        value = default
                elif key == "menu_toggle_modifiers":
                    if not isinstance(value, int) or value < 0 or value > 15:
                        value = default
                elif key in ("enabled", "edgejump_enabled", "debug_mode", "speed_overlay", "watermark_enabled", "watermark_gif"):
                    value = bool(value)
                elif key == "watermark_gif_type":
                    if type(value) is not int or value not in (0, 1):
                        value = default
                elif key in ('velocity_x','velocity_y','watermark_x','watermark_y'):
                    if type(value) not in (int,float) or not math.isfinite(value) or not 0<=value<=100:value=default
                elif key in OVERLAY_LIMITS:
                    low, high = OVERLAY_LIMITS[key]
                    if type(value) is not int or not low <= value <= high:
                        value = default
                elif key == "preset" and not isinstance(value, str):
                    value = default
                elif key == "theme" and not isinstance(value, str):
                    value = default
                elif key == "auto_check_updates":
                    value = bool(value)
                self._values[key] = value
        except FileNotFoundError:
            self.save()
        except (OSError, ValueError, json.JSONDecodeError):
            # Keep safe defaults if a damaged settings file cannot be read.
            self.save()
    def save(self):
        """Write settings atomically so an interruption cannot corrupt them."""
        with self._lock:
            payload = json.dumps(self._values, indent=2, sort_keys=True)
            temporary = self.path.with_suffix(".tmp")
            try:
                temporary.write_text(payload + "\n", encoding="utf-8")
                temporary.replace(self.path)
            except OSError:
                try:
                    temporary.unlink(missing_ok=True)
                except OSError:
                    pass
    def snapshot(self) -> dict:
        with self._lock:
            return self._values.copy()
    def update(self, **changes):
        with self._lock:
            self._values.update(changes)
        self.save()
    def update_live(self, **changes):
        """Apply display controls immediately; the UI debounces disk saves."""
        with self._lock:
            self._values.update(changes)
    def toggle_enabled(self) -> bool:
        with self._lock:
            self._values["enabled"] = not self._values["enabled"]
            enabled = self._values["enabled"]
        self.save()
        return enabled
    def reset(self):
        with self._lock:
            self._values = DEFAULT_SETTINGS.copy()
        self.save()
        return self.snapshot()
    def apply_preset(self, name: str):
        if name not in PRESETS:
            raise ValueError(f"Unknown preset: {name}")
        with self._lock:
            self._values.update(PRESETS[name])
            self._values["preset"] = name
        self.save()
        return self.snapshot()
class BhopWorker:
    """Attaches to CS2 and runs the low-CPU bunny-hop loop in a worker thread."""
    def __init__(self, events: queue.Queue, stop_event: threading.Event, settings: SettingsStore):
        self.events = events
        self.stop_event = stop_event
        self.settings = settings
        self.offset_snapshot = None
    def _event(self, kind: str, value=None):
        self.events.put((kind, value))
    def _ensure_pymem(self):
        try:
            import pymem
            import pymem.process
            return pymem
        except ImportError:
            self._event("log", "Required component pymem is missing. Complete the in-app setup before attaching.")
            self._event("status", ("Dependency missing — open setup", "error"))
            return None
    def _fetch_offsets(self) -> bool:
        global OFFSET_LOCAL_PLAYER_PAWN, OFFSET_JUMP_BUTTON, OFFSET_JUMP_HANDLED, OFFSET_FLAGS
        try:
            snapshot, cached = OffsetFetcher(self.settings.path.parent / "offsets_cache").fetch()
            self.offset_snapshot = snapshot
            OFFSET_LOCAL_PLAYER_PAWN = snapshot.pawn
            OFFSET_JUMP_BUTTON = snapshot.jump
            OFFSET_JUMP_HANDLED = snapshot.jump + 8
            OFFSET_FLAGS = snapshot.flags
            self._event("log", f"[OFFSETS] {'Cached' if cached else 'Live'} revision {snapshot.revision[:12]}: "
                        f"pawn={hex(snapshot.pawn)} jump={hex(snapshot.jump)} flags={hex(snapshot.flags)}")
            return True
        except RuntimeError as error:
            self._event("log", f"[OFFSETS] {error}")
            self._event("status", ("Offset refresh failed — restart to retry", "error"))
            return False
    def run(self):
        pm = None
        jump_owned = False
        jump_timing = JumpTiming()
        terrain = None
        edgejump = None
        edge_toggle_down = False
        last_edge_status = None
        client_base = None
        stage = "initializing"
        try:
            stage = "checking dependencies"
            pymem = self._ensure_pymem()
            if pymem is None:
                return
            # Refuse attachment when neither live nor recent cached offsets validate.
            stage = "refreshing offsets"
            if not self._fetch_offsets():
                return
            stage = "waiting for cs2.exe"
            self._event("status", ("Waiting for CS2 — launch the game", "waiting"))
            while not self.stop_event.is_set() and pm is None:
                try:
                    pm = pymem.Pymem("cs2.exe")
                except pymem.exception.ProcessNotFound:
                    self.stop_event.wait(1)
                except pymem.exception.CouldNotOpenProcess:
                    self._event("log", "Cannot open CS2. Run the launcher as Administrator.")
                    self._event("status", ("Administrator access required", "error"))
                    self.stop_event.wait(2)
            if pm is None:
                return
            cs2_pid = int(pm.process_id)
            self._event("log", f"[ATTACH] Connected to cs2.exe | pid={cs2_pid}.")
            self._event("status", ("Waiting for client.dll", "waiting"))
            stage = "waiting for client.dll"
            module_wait_started = time.monotonic()
            last_module_notice = 0.0
            while not self.stop_event.is_set() and client_base is None:
                try:
                    module = pymem.process.module_from_name(pm.process_handle, "client.dll")
                    if module:
                        client_base = module.lpBaseOfDll
                except Exception:
                    self._event("log", "CS2 closed before client.dll was ready. Shutting down Velocity.")
                    self._event("close")
                    self.stop_event.set()
                    break
                if client_base is None:
                    elapsed = time.monotonic() - module_wait_started
                    if elapsed - last_module_notice >= 5.0:
                        self._event("log", f"[MODULE] Still waiting for client.dll ({elapsed:.0f}s after attach).")
                        last_module_notice = elapsed
                    self.stop_event.wait(0.5)
            if client_base is None:
                return
            try:
                snapshot = self.offset_snapshot
                if snapshot is None or max(snapshot.pawn + 8, snapshot.jump + 16) > module.SizeOfImage:
                    raise ValueError("The player/button offsets are outside client.dll.")
                engine_module = pymem.process.module_from_name(pm.process_handle, "engine2.dll")
                if snapshot.duck is not None and snapshot.duck+16 > module.SizeOfImage:
                    raise ValueError("The duck button offset is outside client.dll.")
                actual_build = verify_runtime_build(pm, engine_module, snapshot)
                self._event("log", f"[BUILD] CS2 {actual_build} matches the offset snapshot.")
            except Exception as error:
                self._event("log", f"[BUILD] {error}")
                self._event("status", ("Game/offset build mismatch — attachment stopped", "error"))
                return
            self._event("log", f"[MODULE] client.dll ready | base={hex(client_base)} | wait={time.monotonic() - module_wait_started:.1f}s.")
            self._event("status", ("Attached — ready in game", "success"))
            self._event("attached")
            self._event("log",
                f"[OFFSETS] pawn={hex(OFFSET_LOCAL_PLAYER_PAWN)} "
                f"jump={hex(OFFSET_JUMP_BUTTON)} handled={hex(OFFSET_JUMP_HANDLED)}")
            def write_edgejump(action):
                nonlocal jump_owned
                if action == 'jump_down' and jump_owned:
                    pm.write_longlong(client_base+OFFSET_JUMP_BUTTON,256)
                    pm.write_longlong(client_base+OFFSET_JUMP_BUTTON+8,65537)
                    jump_owned=False
                    jump_timing.reset()
                if action not in ('jump_down', 'jump_up'):
                    raise ValueError('Unsupported edge jump action')
                offset = self.offset_snapshot.jump
                if offset is None:
                    raise ValueError('Verified jump offset unavailable')
                down = action.endswith('down')
                pm.write_longlong(client_base+offset, 65537 if down else 256)
                pm.write_longlong(client_base+offset+8, 0 if down else 65537)
            home=runtime_home()
            terrain=Terrain(home)
            edgejump=EdgeJump(getattr(self,'map_feed',None),terrain)
            stage = "active loop"
            toggle_pressed  = False
            last_check      = 0.0
            focused         = False
            previous_focus  = None
            _last_action_error = 0.0
            action_failures = 0
            _prev_space     = False   # previous Space state
            _prev_pawn      = 0       # previous pawn address
            _prev_ground    = None    # previous on-ground state
            _liveness_fails = 0       # consecutive liveness-check failures
            last_idle_reason = None
            last_idle_notice = 0.0
            current = self.settings.snapshot()
            last_telemetry = 0.0
            self._event("log", f"[CONTROL] Space={hex(BHOP_KEY)} | toggle={hex(current['toggle_key'])} | exit={hex(current['exit_key'])} | enabled={current['enabled']}.")
            while not self.stop_event.is_set():
                now = time.perf_counter()
                if key_held(current["exit_key"]):
                    self._event("log", "Exit key pressed — closing cleanly.")
                    self._event("close")
                    self.stop_event.set()
                    break
                if key_held(current["toggle_key"]):
                    if not toggle_pressed:
                        enabled = self.settings.toggle_enabled()
                        self._event("enabled", enabled)
                        self._event("log", f"Bhop turned {'on' if enabled else 'off'} by keybind.")
                        toggle_pressed = True
                        current = self.settings.snapshot()
                else:
                    toggle_pressed = False
                # Keep expensive liveness checks off the input polling path.
                if now - last_check > 0.20:
                    try:
                        pm.read_int(client_base)
                        _liveness_fails = 0
                    except Exception as error:
                        _liveness_fails += 1
                        self._event("log", f"[LIVENESS] failed {_liveness_fails}/10 | {type(error).__name__}: {error}")
                        if _liveness_fails >= 10:
                            self._event("log", "CS2 was closed or connection was lost.")
                            self._event("status", ("Connection lost", "error"))
                            self._event("close")
                            self.stop_event.set()
                            break
                    last_check = now
                    current = self.settings.snapshot()
                # Refresh on every poll: the first Space press after returning to
                # CS2 must not wait for the 200 ms liveness interval.
                foreground_pid = foreground_process_id()
                focused = (foreground_pid == cs2_pid) and not (getattr(self,'hud_edit',None) and self.hud_edit.is_set())
                if focused != previous_focus:
                    self._event("log", f"[FOCUS] CS2 is now {'FOCUSED' if focused else 'UNFOCUSED'} | foreground_pid={foreground_pid or 'none'} | cs2_pid={cs2_pid}.")
                previous_focus = focused
                # Read-only movement telemetry, independent of Space and bhop.
                # Use the same commit-pinned schema and verified game build.
                if now - last_telemetry >= 0.05:
                    last_telemetry = now
                    telemetry = movement_sample(pm, client_base, self.offset_snapshot, focused, now)
                    telemetry["process_id"] = cs2_pid
                    self._event("telemetry", telemetry)
                # ── log Space key transitions ─────────────────────────────────────
                raw_edge_key=key_held(current.get('edgejump_key',0x58))
                if focused and raw_edge_key and not edge_toggle_down:
                    current['edgejump_enabled']=not current.get('edgejump_enabled',False)
                    self.settings.update(edgejump_enabled=current['edgejump_enabled'])
                    self._event('edgejump_enabled',current['edgejump_enabled'])
                edge_toggle_down=raw_edge_key
                edge_was_busy=edgejump.busy
                try:
                    if not focused or not current.get('edgejump_enabled',False) or key_held(BHOP_KEY):
                        edgejump.cancel(write_edgejump)
                        edge_status=('Paused: CS2 not focused' if not focused else 'Paused: release Space') if current.get('edgejump_enabled',False) else 'Disabled'
                    else:
                        edge_pawn=pm.read_longlong(client_base+self.offset_snapshot.pawn)
                        if not valid_entity_pointer(edge_pawn):edgejump.cancel(write_edgejump);edge_status='Waiting for player'
                        else:edge_status=edgejump.step(pm,self.offset_snapshot,edge_pawn,bool(pm.read_uint(edge_pawn+self.offset_snapshot.flags)&FL_ONGROUND),now,write_edgejump)
                    if edge_status!=last_edge_status:self._event('edgejump',edge_status);last_edge_status=edge_status
                    if edge_was_busy or edgejump.busy:
                        jump_timing.reset();time.sleep(.001);continue
                except Exception as error:
                    self._event('log','[EDGEJUMP] Input stopped: '+str(error));self._event('edgejump','Input fault - reconnect');self.stop_event.set();break
                space_held = key_held(BHOP_KEY)
                if space_held != _prev_space:
                    self._event("log",
                        f"[KEY] Space {'PRESSED' if space_held else 'RELEASED'}. "
                        f"enabled={current['enabled']} focused={focused}")
                    _prev_space = space_held
                # ── main bhop path — direct port of bhop_simple.py ───────────────
                if current["enabled"] and focused and space_held:
                    try:
                        pawn = pm.read_longlong(client_base + OFFSET_LOCAL_PLAYER_PAWN)
                        if pawn and not valid_entity_pointer(pawn):
                            self._event("log", "[OFFSETS] Invalid player pointer; stopped without reading entity memory.")
                            self._event("status", ("Invalid player offset — restart to refresh", "error"))
                            self.stop_event.set()
                            break
                        if pawn != _prev_pawn:
                            jump_timing.reset()
                            self._event("log",
                                f"[PAWN] Address changed: {hex(_prev_pawn)} -> "
                                f"{'NULL' if not pawn else hex(pawn)}")
                            _prev_pawn = pawn
                        if pawn:
                            flags = pm.read_uint(pawn + OFFSET_FLAGS)
                            on_ground = bool(flags & FL_ONGROUND)
                            if on_ground != _prev_ground:
                                self._event("log",
                                    f"[GROUND] {'ON GROUND' if on_ground else 'AIRBORNE'} "
                                    f"flags={hex(flags)} pawn={hex(pawn)}")
                                _prev_ground = on_ground
                            command = jump_timing.step(on_ground, now)
                            if command is not None:
                                jump_owned = True
                                pm.write_longlong(client_base + OFFSET_JUMP_BUTTON, command[0])
                                pm.write_longlong(client_base + OFFSET_JUMP_BUTTON + 8, command[1])
                        else:
                            if jump_owned:
                                pm.write_longlong(client_base + OFFSET_JUMP_BUTTON, 256)
                                pm.write_longlong(client_base + OFFSET_JUMP_BUTTON + 8, 0)
                                jump_owned = False
                            if _prev_pawn:
                                self._event("log", "[PAWN] NULL — not spawned or not in a match.")
                            _prev_pawn = 0
                            _prev_ground = None
                            jump_timing.reset()
                        action_failures = 0
                    except Exception as error:
                        action_failures += 1
                        if now - _last_action_error >= 1.0:
                            self._event("log", f"[ACTION] {type(error).__name__}: {error}")
                            _last_action_error = now
                        if action_failures >= 5:
                            self._event("status", ("Entity memory unavailable — stopped; restart to refresh offsets", "error"))
                            self.stop_event.set()
                            break
                    # CPython's Windows sleep uses a high-resolution timer.
                    # Event.wait(.001) measured ~16 ms here, missing landings.
                    # Stop is checked again after this short sleep.
                    if not self.stop_event.is_set():
                        time.sleep(0.001)
                else:
                    jump_timing.reset()
                    if jump_owned:
                        try:
                            pm.write_longlong(client_base + OFFSET_JUMP_BUTTON, 256)
                            pm.write_longlong(client_base + OFFSET_JUMP_BUTTON + 8, 0)
                        except Exception:
                            pass
                        jump_owned = False
                    if space_held:
                        reasons = []
                        if not current["enabled"]: reasons.append("bhop OFF")
                        if not focused:            reasons.append("CS2 not focused")
                        reason = ", ".join(reasons) or "unknown"
                        if reason != last_idle_reason or now - last_idle_notice >= 2.0:
                            self._event("log", f"[IDLE] Space held but blocked: {reason}.")
                            last_idle_reason, last_idle_notice = reason, now
                    else:
                        last_idle_reason = None
                    if not self.stop_event.is_set():
                        time.sleep(0.002)
        except Exception as error:
            self._event("log", f"[FATAL] stage={stage} | {type(error).__name__}: {error}")
            for detail in traceback.format_exc().strip().splitlines():
                self._event("log", f"[TRACE] {detail}")
            self._event("status", ("Error — see Activity", "error"))
        finally:
            if edgejump and edgejump.busy:
                try:edgejump.cancel(write_edgejump)
                except Exception:pass
            if terrain:terrain.close()
            if pm:
                try:
                    if client_base and jump_owned:
                        pm.write_longlong(client_base + OFFSET_JUMP_BUTTON, 256)
                        pm.write_longlong(client_base + OFFSET_JUMP_BUTTON + 8, 0)
                except Exception:
                    pass
                try:
                    pm.close_process()
                except Exception:
                    pass
            self._event("stopped")
