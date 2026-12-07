"""Runtime, settings, process-attachment, and handle-duplication code for DragiWare.

The UI lives in ``cs2_bhop.py``. Keeping non-visual behavior here makes the
application easier to maintain and test without opening a Tk window.

Attachment strategy (2.3.0): instead of opening ``cs2.exe`` ourselves, we look
for a process-object handle that another process already holds on the game
(Steam, Steam's helper, the loader that launched it) and duplicate it into
DragiWare with ``DuplicateHandle``.  If no usable handle exists, we fall back to
a plain ``OpenProcess`` so the tool still works.

Everything is 64-bit aware: ``HANDLE`` is declared as ``ctypes.c_void_p`` and
``DWORD`` as ``ctypes.c_ulong`` on every prototype, so handles above
``0x7FFFFFFF`` are not truncated to a 32-bit ``c_int``.
"""

from __future__ import annotations

import ctypes
import json
import os
import queue
import struct
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

CHANGELOG = (
    ("2.3.0", "Attach through a duplicated CS2 handle; no new process handle is opened."),
    ("2.2.0", "A dedicated updates workspace, live themes, and safer stable update delivery."),
    ("2.0.0", "Dashboard refresh, saved settings, presets, debug logging, and keybind controls."),
    ("1.3.0", "Added single-instance protection and per-session logs."),
    ("1.0.0", "Initial desktop release."),
)

# Current client.dll offsets — sourced from a2x/cs2-dumper, Oct 5 2026.
# dwLocalPlayerPawn: direct pointer to the local player's C_CSPlayerPawn.
OFFSET_LOCAL_PLAYER_PAWN = 0x2560698
# CInButtonState for the jump action (from buttons.json "jump", Oct 5 2026).
# Each button is a CInButtonState struct with three uint64 fields:
#   +0x00  nCurrentState  — write here to press / release the button
#   +0x08  nPreviousState — clear this to force CS2 edge-detection to fire
#   +0x10  nHandledState  — engine marks bits here when it processes a press
# Writing 65537 / 0 to +0 / +8 is the confirmed-working bhop pattern.
OFFSET_JUMP_BUTTON  = 0x22304E0   # nCurrentState (uint64)
OFFSET_JUMP_HANDLED = 0x22304E8   # nPreviousState = OFFSET_JUMP_BUTTON + 0x08
# m_fFlags lives at +0x3F4 inside C_BaseEntity — unchanged.
OFFSET_FLAGS = 0x3F4
FL_ONGROUND = 1
BHOP_KEY = 0x20  # Space
OFFSET_SOURCE_BASE = "https://raw.githubusercontent.com/a2x/cs2-dumper/main/output/"
OFFSET_REQUEST_TIMEOUT_SECONDS = 4
MAX_OFFSET_DOCUMENT_BYTES = 1024 * 1024
MIN_REASONABLE_OFFSET = 0x1000
MAX_REASONABLE_OFFSET = 0x7FFF_FFFF

DEFAULT_SETTINGS = {
    "toggle_key": 0x2D,  # Insert
    "exit_key": 0x23,  # End
    "menu_toggle_key": 0x74,  # F5
    "menu_toggle_modifiers": 0,
    "enabled": True,
    "debug_mode": False,
    "preset": "Default",
    "theme": "Dark",
    "auto_check_updates": True,
}

PRESETS = {
    "Default": {"toggle_key": 0x2D, "exit_key": 0x23, "menu_toggle_key": 0x74, "menu_toggle_modifiers": 0},
    "Function Keys": {"toggle_key": 0x75, "exit_key": 0x76, "menu_toggle_key": 0x74, "menu_toggle_modifiers": 0},  # F6 / F7 / F5
    "Home + End": {"toggle_key": 0x24, "exit_key": 0x23, "menu_toggle_key": 0x74, "menu_toggle_modifiers": 0},
}

# ── process-handle layer ─────────────────────────────────────────────────────
# Finds a process-object handle that another process already holds on cs2.exe
# and duplicates it into this one.  The bhop loop writes nCurrentState /
# nPreviousState, so a read-only duplicate is never enough.

PROCESS_VM_OPERATION = 0x0008
PROCESS_VM_READ = 0x0010
PROCESS_VM_WRITE = 0x0020
PROCESS_DUP_HANDLE = 0x0040
PROCESS_QUERY_INFORMATION = 0x0400
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000

DUPLICATE_SAME_ACCESS = 0x0002
_DESIRED_ACCESS = (
    PROCESS_VM_READ | PROCESS_VM_WRITE | PROCESS_VM_OPERATION | PROCESS_QUERY_INFORMATION
)

SYSTEM_EXTENDED_HANDLE_INFORMATION = 64
STATUS_INFO_LENGTH_MISMATCH = 0xC0000004

_HANDLE_ENTRY_SIZE = 40
_HANDLE_ENTRY_FORMAT = "<QQQIHHII"  # Object, UniqueProcessId, HandleValue, GrantedAccess,
#                                      CreatorBackTraceIndex, ObjectTypeIndex,
#                                      HandleAttributes, Reserved
_SNAPSHOT_HEADER = 16  # NumberOfHandles, Reserved (both ULONG_PTR)

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
ntdll = ctypes.WinDLL("ntdll")

kernel32.OpenProcess.argtypes = (ctypes.c_ulong, ctypes.c_int, ctypes.c_ulong)
kernel32.OpenProcess.restype = ctypes.c_void_p

kernel32.DuplicateHandle.argtypes = (
    ctypes.c_void_p,  # hSourceProcessHandle
    ctypes.c_void_p,  # hSourceHandle
    ctypes.c_void_p,  # hTargetProcessHandle
    ctypes.POINTER(ctypes.c_void_p),  # lpTargetHandle
    ctypes.c_ulong,  # dwDesiredAccess
    ctypes.c_int,  # bInheritHandle
    ctypes.c_ulong,  # dwOptions
)
kernel32.DuplicateHandle.restype = ctypes.c_int

kernel32.CloseHandle.argtypes = (ctypes.c_void_p,)
kernel32.CloseHandle.restype = ctypes.c_int

kernel32.GetProcessId.argtypes = (ctypes.c_void_p,)
kernel32.GetProcessId.restype = ctypes.c_ulong

kernel32.GetCurrentProcess.argtypes = ()
kernel32.GetCurrentProcess.restype = ctypes.c_void_p

kernel32.QueryFullProcessImageNameW.argtypes = (
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.c_wchar_p,
    ctypes.POINTER(ctypes.c_ulong),
)
kernel32.QueryFullProcessImageNameW.restype = ctypes.c_int

ntdll.NtQuerySystemInformation.argtypes = (
    ctypes.c_ulong,
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.POINTER(ctypes.c_ulong),
)
ntdll.NtQuerySystemInformation.restype = ctypes.c_long

ntdll.NtQueryObject.argtypes = (
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.c_void_p,
    ctypes.c_ulong,
    ctypes.POINTER(ctypes.c_ulong),
)
ntdll.NtQueryObject.restype = ctypes.c_long

log_t = Callable[[str], None]


def _log(sink: log_t | None, message: str) -> None:
    if sink is not None:
        sink(message)


@dataclass(frozen=True)
class DuplicatedHandle:
    """A live handle, valid in *this* process, that refers to ``cs2.exe``."""

    handle: int
    source_pid: int
    source_name: str
    granted_access: int


def _snapshot() -> tuple[bytes, int]:
    """Return ``(raw, count)`` for the extended handle table.

    The buffer is grown until ``NtQuerySystemInformation`` stops returning
    ``STATUS_INFO_LENGTH_MISMATCH``.  The first ``ULONG_PTR`` of the buffer is
    ``NumberOfHandles``; entries start at offset 16 and are 40 bytes each.
    """
    size = 1 << 20
    while True:
        buffer = ctypes.create_string_buffer(size)
        needed = ctypes.c_ulong(0)
        status = ntdll.NtQuerySystemInformation(
            SYSTEM_EXTENDED_HANDLE_INFORMATION,
            buffer,
            size,
            ctypes.byref(needed),
        ) & 0xFFFFFFFF

        if status == STATUS_INFO_LENGTH_MISMATCH:
            size = max(needed.value + (1 << 16), size * 2)
            if size > (1 << 30):
                raise OSError("The system handle table is unreasonably large.")
            continue
        if status != 0:
            raise OSError(f"NtQuerySystemInformation failed: NTSTATUS 0x{status:08X}")

        length = needed.value if needed.value > _SNAPSHOT_HEADER else size
        raw = ctypes.string_at(buffer, min(length, size))
        break

    if len(raw) < _SNAPSHOT_HEADER:
        raise OSError("The handle table snapshot was truncated.")
    count = struct.unpack_from("<Q", raw, 0)[0]
    return raw, int(count)


def _entries(
    raw: bytes, count: int, type_index: int | None
) -> Iterator[tuple[int, int, int, int]]:
    """Yield ``(owner_pid, handle_value, granted_access, object_type_index)``."""
    limit = min(count, (len(raw) - _SNAPSHOT_HEADER) // _HANDLE_ENTRY_SIZE)
    for index in range(limit):
        offset = _SNAPSHOT_HEADER + index * _HANDLE_ENTRY_SIZE
        _object, owner_pid, handle, granted, _cbt, entry_type, _attrs, _reserved = (
            struct.unpack_from(_HANDLE_ENTRY_FORMAT, raw, offset)
        )
        if not handle:
            continue
        if type_index is not None and entry_type != type_index:
            continue
        yield int(owner_pid), int(handle), int(granted), int(entry_type)


def _snapshot_with_type() -> tuple[bytes, int, int | None]:
    """Snapshot the handle table and resolve the Process object type index.

    The probe handle must be open *before* the snapshot is taken, otherwise its
    table entry does not exist yet and the type index cannot be recovered.
    """
    probe = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, os.getpid())
    if not probe:
        raw, count = _snapshot()
        return raw, count, None
    try:
        raw, count = _snapshot()
        probe_value = int(probe)
        for owner_pid, handle, _granted, entry_type in _entries(raw, count, None):
            if owner_pid == os.getpid() and handle == probe_value:
                if _object_type_name(probe_value) == "Process":
                    return raw, count, entry_type
                return raw, count, None
        return raw, count, None
    finally:
        kernel32.CloseHandle(probe)


def _object_type_name(handle: int) -> str | None:
    """Return the kernel object type name (``"Process"``, ``"File"``, …)."""
    size = 0x400
    while size <= 0x10000:
        buffer = ctypes.create_string_buffer(size)
        returned = ctypes.c_ulong(0)
        status = ntdll.NtQueryObject(
            ctypes.c_void_p(handle), 2, buffer, size, ctypes.byref(returned)
        ) & 0xFFFFFFFF
        if status == STATUS_INFO_LENGTH_MISMATCH:
            size *= 2
            continue
        if status != 0:
            return None
        length = struct.unpack_from("<H", buffer, 0)[0]
        text_ptr = struct.unpack_from("<Q", buffer, 8)[0]
        if not length or not text_ptr:
            return None
        return ctypes.wstring_at(text_ptr, length // 2)
    return None


def _owner_name(pid: int) -> str:
    """Image name of a handle-table owner.

    Needs its own ``PROCESS_QUERY_LIMITED_INFORMATION`` handle: the handle we
    open for duplication only carries ``PROCESS_DUP_HANDLE`` and is not allowed
    to answer image queries.
    """
    owner = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not owner:
        return "?"
    try:
        buffer = ctypes.create_unicode_buffer(1024)
        size = ctypes.c_ulong(len(buffer))
        if kernel32.QueryFullProcessImageNameW(owner, 0, buffer, ctypes.byref(size)):
            return os.path.basename(buffer.value) or "?"
        return "?"
    finally:
        kernel32.CloseHandle(owner)


def _duplicate(owner_handle: int, source_handle: int) -> int:
    """Duplicate ``source_handle`` from ``owner_handle`` into this process.

    First asks for exactly the access the bhop loop needs; if the source handle
    is narrower than that, falls back to ``DUPLICATE_SAME_ACCESS`` and lets the
    caller decide from the granted-access bits whether it is usable.
    """
    target = ctypes.c_void_p()
    if kernel32.DuplicateHandle(
        ctypes.c_void_p(owner_handle),
        ctypes.c_void_p(source_handle),
        kernel32.GetCurrentProcess(),
        ctypes.byref(target),
        _DESIRED_ACCESS,
        False,
        0,
    ):
        return int(target.value or 0)

    target = ctypes.c_void_p()
    if kernel32.DuplicateHandle(
        ctypes.c_void_p(owner_handle),
        ctypes.c_void_p(source_handle),
        kernel32.GetCurrentProcess(),
        ctypes.byref(target),
        0,
        False,
        DUPLICATE_SAME_ACCESS,
    ):
        return int(target.value or 0)
    return 0


def _read_probe(handle: int) -> bool:
    """Prove that the duplicated handle can actually read remote memory."""
    try:
        import pymem.memory
        import pymem.process

        modules = list(pymem.process.enum_process_module(handle))
        if not modules:
            return False
        pymem.memory.read_bytes(handle, modules[0].lpBaseOfDll, 4)
        return True
    except Exception:
        return False


def find_cs2_pid(process_name: str = "cs2.exe") -> int | None:
    """Return the PID of ``cs2.exe`` using pymem's Toolhelp snapshot."""
    try:
        import pymem.process
    except ImportError:
        return None
    entry = pymem.process.process_from_name(process_name, exact_match=True)
    return int(entry.th32ProcessID) if entry else None


def acquire_cs2_handle(cs2_pid: int, log: log_t | None = None) -> DuplicatedHandle | None:
    """Find a process handle to ``cs2_pid`` in another process and duplicate it.

    Only handles that already grant ``PROCESS_VM_READ`` *and* ``PROCESS_VM_WRITE``
    are considered — the bhop loop writes ``nCurrentState``/``nPreviousState``,
    so a read-only duplicate would fail on the first ``write_longlong``.  Every
    candidate is verified twice: ``GetProcessId`` must equal ``cs2_pid`` and a
    test read of the remote module list must succeed.
    """
    try:
        raw, count, type_index = _snapshot_with_type()
    except OSError as error:
        _log(log, f"[HANDLE] Handle-table snapshot failed: {error}")
        return None

    if type_index is None:
        _log(log, "[HANDLE] Could not identify the Process object type index.")
        return None

    required = PROCESS_VM_READ | PROCESS_VM_WRITE
    groups: dict[int, list[tuple[int, int]]] = {}
    for owner_pid, handle, granted, _entry_type in _entries(raw, count, type_index):
        if owner_pid in (0, 4, os.getpid()):
            continue
        if (granted & required) != required:
            continue
        groups.setdefault(owner_pid, []).append((granted, handle))

    if not groups:
        _log(log, "[HANDLE] No readable+writable process handle to duplicate was found.")
        return None

    _log(
        log,
        f"[HANDLE] Scanned {count} handles; {sum(len(v) for v in groups.values())} "
        f"read/write process handles across {len(groups)} owners.",
    )

    owner_handles: dict[int, int] = {}
    try:
        candidates: list[tuple[int, int, int, str]] = []
        for owner_pid, entries in groups.items():
            owner = kernel32.OpenProcess(PROCESS_DUP_HANDLE, False, owner_pid)
            if not owner:
                continue
            owner_handles[owner_pid] = int(owner)
            name = _owner_name(owner_pid)
            best_granted = max(granted for granted, _ in entries)
            candidates.append((_owner_priority(name), -best_granted, owner_pid, name))

        # Steam first, then anything else; within an owner, the widest handle first.
        candidates.sort()

        for _priority, _neg_granted, owner_pid, name in candidates:
            owner = owner_handles[owner_pid]
            for granted, source in sorted(groups[owner_pid], reverse=True):
                duplicate = _duplicate(owner, source)
                if not duplicate:
                    continue
                if kernel32.GetProcessId(ctypes.c_void_p(duplicate)) != cs2_pid:
                    kernel32.CloseHandle(ctypes.c_void_p(duplicate))
                    continue
                if not _read_probe(duplicate):
                    kernel32.CloseHandle(ctypes.c_void_p(duplicate))
                    continue
                _log(
                    log,
                    f"[HANDLE] Duplicated 0x{source:X} from {name} (pid {owner_pid}) "
                    f"-> 0x{duplicate:X} | granted=0x{granted:X}.",
                )
                return DuplicatedHandle(duplicate, owner_pid, name, granted)
        _log(log, "[HANDLE] Every candidate failed duplication or verification.")
        return None
    finally:
        for owner in owner_handles.values():
            kernel32.CloseHandle(ctypes.c_void_p(owner))


def _owner_priority(name: str) -> int:
    lowered = name.lower()
    if lowered in ("steam.exe", "steamwebhelper.exe", "steamservice.exe"):
        return 0
    if lowered == "cs2.exe":
        return 1
    if lowered in (
        "conhost.exe",
        "csrss.exe",
        "wininit.exe",
        "winlogon.exe",
        "services.exe",
        "lsass.exe",
        "smss.exe",
    ):
        # System/console processes hold full-access handles to anything with a
        # console; valid, but a poor first choice and noisy to touch.
        return 9
    return 3


def pymem_from_handle(pymem_module, handle: int, process_id: int):
    """Wrap ``handle`` in a ``pymem.Pymem`` without opening the process again.

    ``Pymem()`` with no argument initialises every attribute the read/write
    helpers need and never calls ``OpenProcess``; we then install the duplicated
    handle and the known PID directly.
    """
    process = pymem_module.Pymem()
    process.process_id = process_id
    process.process_handle = handle
    process.is_WoW64 = False
    return process


def close_handle(handle: int) -> None:
    if handle:
        kernel32.CloseHandle(ctypes.c_void_p(handle))


def verify_write_access(process, address: int) -> bool:
    """Read-modify-write the same bytes to prove write access works.

    ``WriteProcessMemory`` fails with ``ERROR_NOACCESS`` on a read-only
    duplicate, and this is the only reliable test short of performing a real
    write.  Restoring the original value keeps it a no-op for the game.
    """
    original = process.read_bytes(address, 8)
    process.write_bytes(address, original, 8)
    return True


# ── window / process helpers ─────────────────────────────────────────────────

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


def foreground_process_id() -> int | None:
    """Return the process ID that owns the foreground window, if any."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    process_id = ctypes.c_ulong()
    thread_id = user32.GetWindowThreadProcessId(hwnd, ctypes.byref(process_id))
    return process_id.value if thread_id and process_id.value else None


def _read_offset_json(url: str) -> dict:
    """Read one small HTTPS JSON document without persisting or executing it."""
    import urllib.request

    if not url.lower().startswith("https://"):
        raise ValueError("The offset source must use HTTPS.")
    request = urllib.request.Request(url, headers={"User-Agent": "DragiWare-offsets/1.0"})
    with urllib.request.urlopen(request, timeout=OFFSET_REQUEST_TIMEOUT_SECONDS) as response:
        final_url = response.geturl()
        if not isinstance(final_url, str) or not final_url.lower().startswith("https://"):
            raise ValueError("The offset source did not use HTTPS.")
        content_length = response.headers.get("Content-Length")
        if content_length:
            try:
                declared_size = int(content_length)
            except ValueError as error:
                raise ValueError("The offset source returned an invalid response size.") from error
            if not 0 <= declared_size <= MAX_OFFSET_DOCUMENT_BYTES:
                raise ValueError("The offset response exceeded the allowed size.")
        payload = response.read(MAX_OFFSET_DOCUMENT_BYTES + 1)
    if len(payload) > MAX_OFFSET_DOCUMENT_BYTES:
        raise ValueError("The offset response exceeded the allowed size.")
    decoded = json.loads(payload.decode("utf-8"))
    if not isinstance(decoded, dict):
        raise ValueError("The offset response root must be a JSON object.")
    return decoded


def _validated_live_offsets(offset_document: object, button_document: object) -> tuple[int, int]:
    """Return the expected numeric offsets or reject the remote data entirely."""
    def value_from(document: object, field: str) -> int:
        if not isinstance(document, dict):
            raise ValueError("The offset response root must be a JSON object.")
        client = document.get("client.dll")
        if not isinstance(client, dict):
            raise ValueError("The offset response is missing the client.dll object.")
        value = client.get(field)
        if isinstance(value, bool) or not isinstance(value, int):
            raise ValueError(f"The {field} offset must be an integer.")
        if not MIN_REASONABLE_OFFSET <= value <= MAX_REASONABLE_OFFSET:
            raise ValueError(f"The {field} offset is outside the accepted range.")
        return value

    pawn = value_from(offset_document, "dwLocalPlayerPawn")
    jump = value_from(button_document, "jump")
    if pawn == jump or jump > MAX_REASONABLE_OFFSET - 8:
        raise ValueError("The offset response contains invalid jump data.")
    return pawn, jump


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
                if key in ("toggle_key", "exit_key", "menu_toggle_key"):
                    if not isinstance(value, int) or not 1 <= value <= 255:
                        value = default
                elif key == "menu_toggle_modifiers":
                    if not isinstance(value, int) or value < 0 or value > 15:
                        value = default
                elif key in ("enabled", "debug_mode"):
                    value = bool(value)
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

    def _event(self, kind: str, value=None):
        self.events.put((kind, value))

    def _log(self, message: str):
        self._event("log", message)

    def _ensure_pymem(self):
        try:
            import pymem
            import pymem.process
            return pymem
        except ImportError:
            self._event("log", "Required component pymem is missing. Complete the in-app setup before attaching.")
            self._event("status", ("Dependency missing — open setup", "error"))
            return None

    def _fetch_offsets(self) -> None:
        """Fetch current offsets from a2x/cs2-dumper and update the module-level
        constants in-place only after validating both HTTPS JSON documents.
        Falls back to the hardcoded values when the source is unavailable or
        malformed; received data is never executed or written to disk."""
        global OFFSET_LOCAL_PLAYER_PAWN, OFFSET_JUMP_BUTTON, OFFSET_JUMP_HANDLED
        try:
            offsets = _read_offset_json(OFFSET_SOURCE_BASE + "offsets.json")
            buttons = _read_offset_json(OFFSET_SOURCE_BASE + "buttons.json")
            pawn, jump = _validated_live_offsets(offsets, buttons)

            OFFSET_LOCAL_PLAYER_PAWN = pawn
            OFFSET_JUMP_BUTTON       = jump
            OFFSET_JUMP_HANDLED      = jump + 8
            self._event("log",
                f"[OFFSETS] Refreshed from the HTTPS source: pawn={hex(pawn)} jump={hex(jump)}.")
        except Exception as err:
            self._event("log",
                f"[OFFSETS] Refresh rejected ({type(err).__name__}: {err}); using built-in values.")

    def _attach_duplicated(self, pymem, cs2_pid: int):
        """Try the duplicate-handle route first; return a pymem instance or None."""
        duplicated = acquire_cs2_handle(cs2_pid, log=self._log)
        if duplicated is None:
            return None
        handle = duplicated.handle
        process = pymem_from_handle(pymem, handle, cs2_pid)
        self._event("log",
            f"[ATTACH] Duplicated handle 0x{handle:X} from {duplicated.source_name} "
            f"(pid {duplicated.source_pid}) | granted=0x{duplicated.granted_access:X}.")
        return process

    def run(self):
        pm = None
        client_base = None
        hijacked_handle = 0
        stage = "initializing"
        try:
            stage = "checking dependencies"
            pymem = self._ensure_pymem()
            if pymem is None:
                return
            # Fetch fresh offsets before doing anything so CS2 updates don't
            # require a new build.  Falls back to hardcoded values silently.
            stage = "refreshing offsets"
            self._fetch_offsets()
            stage = "waiting for cs2.exe"
            cs2_pid = None
            while not self.stop_event.is_set() and cs2_pid is None:
                cs2_pid = find_cs2_pid()
                if cs2_pid is None:
                    self.stop_event.wait(1)
            if self.stop_event.is_set() or cs2_pid is None:
                return

            self._event("log", f"[ATTACH] cs2.exe found | pid={cs2_pid}. Locating an existing handle.")
            self._event("status", ("Duplicating CS2 handle", "waiting"))
            stage = "duplicating cs2 handle"
            pm = self._attach_duplicated(pymem, cs2_pid)
            if pm is not None:
                hijacked_handle = int(pm.process_handle)
            else:
                self._event("log", "[ATTACH] No duplicable CS2 handle found; falling back to OpenProcess.")
                stage = "opening cs2.exe"
                try:
                    pm = pymem.Pymem(cs2_pid)
                except pymem.exception.CouldNotOpenProcess:
                    if find_cs2_pid() is None:
                        self._event("log", "CS2 exited before DragiWare could attach.")
                        self._event("close")
                        return
                    self._event("log", "Cannot open CS2. Run the launcher as Administrator.")
                    self._event("status", ("Administrator access required", "error"))
                    return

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
                    self._event("log", "CS2 closed before client.dll was ready. Shutting down DragiWare.")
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

            self._event("log", f"[MODULE] client.dll ready | base={hex(client_base)} | wait={time.monotonic() - module_wait_started:.1f}s.")

            # ── prove the duplicated handle can write, before the loop relies on it ──
            if hijacked_handle:
                stage = "verifying duplicated handle"
                try:
                    verify_write_access(pm, client_base + OFFSET_JUMP_BUTTON)
                    pm.read_bytes(client_base, 4)
                    self._event("log", "[ATTACH] Duplicated handle passed the read/write probe.")
                except Exception as error:
                    self._event("log",
                        f"[ATTACH] Duplicated handle failed the write probe "
                        f"({type(error).__name__}: {error}); reopening with OpenProcess.")
                    close_handle(hijacked_handle)
                    pm.process_handle = None
                    hijacked_handle = 0
                    try:
                        pm = pymem.Pymem(cs2_pid)
                        pm.read_bytes(client_base, 4)
                    except Exception as second:
                        self._event("log", f"[ATTACH] Reopen failed: {type(second).__name__}: {second}")
                        self._event("status", ("Attach failed", "error"))
                        return

            self._event("status", ("Attached — ready in game", "success"))
            self._event("attached")
            self._event("log",
                f"[OFFSETS] pawn={hex(OFFSET_LOCAL_PLAYER_PAWN)} "
                f"jump={hex(OFFSET_JUMP_BUTTON)} handled={hex(OFFSET_JUMP_HANDLED)}")

            stage = "active loop"
            toggle_pressed  = False
            last_check      = 0.0
            focused         = False
            previous_focus  = None
            _prev_space     = False   # previous Space state
            _prev_pawn      = 0       # previous pawn address
            _prev_ground    = None    # previous on-ground state
            _liveness_fails = 0       # consecutive liveness-check failures
            last_idle_reason = None
            last_idle_notice = 0.0
            current = self.settings.snapshot()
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

                # ── liveness + focus check every 200 ms ──────────────────────────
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
                    # PID-based focus keeps input inactive outside the CS2 window.
                    foreground_pid = foreground_process_id()
                    focused = (foreground_pid == cs2_pid)
                    if focused != previous_focus:
                        self._event("log", f"[FOCUS] CS2 is now {'FOCUSED' if focused else 'UNFOCUSED'} | foreground_pid={foreground_pid or 'none'} | cs2_pid={cs2_pid}.")
                    previous_focus, last_check = focused, now
                    current = self.settings.snapshot()

                # ── log Space key transitions ─────────────────────────────────────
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

                        if pawn != _prev_pawn:
                            self._event("log",
                                f"[PAWN] Address changed: {hex(_prev_pawn)} -> "
                                f"{'NULL' if not pawn else hex(pawn)}")
                            _prev_pawn = pawn

                        if pawn:
                            # Exactly as bhop_simple.py: read_bytes + struct.unpack
                            import struct as _struct
                            raw_vz    = pm.read_bytes(pawn + 0x3F8 + 8, 4)
                            vz        = _struct.unpack("<f", raw_vz)[0]
                            on_ground = abs(vz) < 64.0

                            if on_ground != _prev_ground:
                                self._event("log",
                                    f"[GROUND] {'ON GROUND' if on_ground else 'AIRBORNE'} "
                                    f"vz={vz:+.1f} pawn={hex(pawn)}")
                                _prev_ground = on_ground

                            if on_ground:
                                pm.write_longlong(client_base + OFFSET_JUMP_BUTTON,     65537)
                                pm.write_longlong(client_base + OFFSET_JUMP_BUTTON + 8, 0)
                            else:
                                pm.write_longlong(client_base + OFFSET_JUMP_BUTTON,     256)
                                pm.write_longlong(client_base + OFFSET_JUMP_BUTTON + 8, 65537)
                        else:
                            if _prev_pawn:
                                self._event("log", "[PAWN] NULL — not spawned or not in a match.")
                            _prev_pawn = 0
                            _prev_ground = None

                    except Exception as error:
                        self._event("log", f"[ACTION] {type(error).__name__}: {error}")

                    # 1ms sleep — same as bhop_simple.py
                    self.stop_event.wait(0.001)

                else:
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
                    self.stop_event.wait(0.005)

        except Exception as error:
            self._event("log", f"[FATAL] stage={stage} | {type(error).__name__}: {error}")
            for detail in traceback.format_exc().strip().splitlines():
                self._event("log", f"[TRACE] {detail}")
            self._event("status", ("Error — see Activity", "error"))
        finally:
            if pm:
                try:
                    if client_base:
                        pm.write_longlong(client_base + OFFSET_JUMP_BUTTON,     256)
                        pm.write_longlong(client_base + OFFSET_JUMP_BUTTON + 8, 0)
                except Exception:
                    pass
                try:
                    if hijacked_handle:
                        # Explicit CloseHandle for the duplicated handle: pymem
                        # did not create it and must not own its lifetime.
                        close_handle(hijacked_handle)
                        pm.process_handle = None
                    else:
                        pm.close_process()
                except Exception:
                    pass
            self._event("stopped")
