"""Data-only offset refresh, adapted from the offset-updater idea in PR #2.

Credit: CoderandHacker69, ethguard/cs2-bhop PR #2. Unlike source rewriting,
this works inside a frozen executable as well as from a Python checkout.
"""
from __future__ import annotations

import json
import time
import urllib.request
from dataclasses import asdict, dataclass
from pathlib import Path

SOURCE_API = "https://api.github.com/repos/sezzyaep/CS2-OFFSETS/commits/main"
RAW_BASE = "https://raw.githubusercontent.com/sezzyaep/CS2-OFFSETS/"
MAX_BYTES = 4 * 1024 * 1024
CACHE_MAX_AGE = 30 * 60


@dataclass(frozen=True)
class LiveOffsets:
    pawn: int
    jump: int
    flags: int
    revision: str
    build_number: int
    engine_build: int
    velocity: int | None = None
    duck: int | None = None
    scene_pointer: int | None = None
    scene_origin: int | None = None
    collision: int | None = None
    collision_mins: int | None = None
    collision_maxs: int | None = None
    collision_is_pointer: bool = True
    health: int | None = None
    move_type: int | None = None

    def validate(self):
        for value in (self.pawn, self.jump):
            if type(value) is not int or not 0x1000 <= value <= 0x7FFFFFF0:
                raise ValueError("Invalid client.dll offset")
        if self.duck is not None and (type(self.duck) is not int or not 0x1000 <= self.duck <= 0x7FFFFFF0 or min(abs(self.duck-self.jump),abs(self.duck-self.pawn))<16):
            raise ValueError("Invalid or overlapping duck button offset")
        if self.pawn == self.jump:
            raise ValueError("Conflicting client.dll offsets")
        if type(self.build_number) is not int or not 1000 <= self.build_number <= 1000000:
            raise ValueError("Invalid game build number")
        if type(self.engine_build) is not int or not 0x1000 <= self.engine_build <= 0x7FFFFFF0:
            raise ValueError("Invalid engine build offset")
        if type(self.flags) is not int or not 0 < self.flags < 0x10000:
            raise ValueError("Invalid player flags offset")
        if self.velocity is not None and (type(self.velocity) is not int or not 0 < self.velocity < 0x10000):
            raise ValueError("Invalid player velocity offset")
        for key in ('scene_pointer','scene_origin','collision','collision_mins','collision_maxs','health','move_type'):
            value=getattr(self,key)
            if value is not None and (type(value) is not int or not 0<value<0x10000):raise ValueError('Invalid automatic movement field')
        if type(self.collision_is_pointer) is not bool:raise ValueError('Invalid collision storage kind')
        if len(self.revision) != 40 or any(c not in "0123456789abcdef" for c in self.revision):
            raise ValueError("Invalid offset revision")
        return self


def read_json(url):
    request = urllib.request.Request(url, headers={"User-Agent": "Velocity-offsets/2.3"})
    with urllib.request.urlopen(request, timeout=8) as response:
        if not response.geturl().startswith("https://"):
            raise ValueError("Offset response must use HTTPS")
        payload = response.read(MAX_BYTES + 1)
    if len(payload) > MAX_BYTES:
        raise ValueError("Offset document too large")
    document = json.loads(payload)
    if not isinstance(document, dict):
        raise ValueError("Invalid offset document")
    return document


class OffsetFetcher:
    def __init__(self, cache_directory: Path):
        self.cache = cache_directory / "offsets-v2.json"

    def fetch(self):
        """Return (validated snapshot, used_cache); never fall back to old literals."""
        try:
            revision = read_json(SOURCE_API)["sha"]
            # All three documents must come from exactly the same upstream commit.
            if not isinstance(revision, str) or len(revision) != 40 or any(c not in "0123456789abcdef" for c in revision):
                raise ValueError("Invalid source revision")
            base = RAW_BASE + revision + "/"
            document = read_json(base + "offsets.json")
            offsets = document["client.dll"]
            buttons = read_json(base + "buttons.json")["client.dll"]
            schema = read_json(base + "client_dll.json")["client.dll"]
            info = read_json(base + "info.json")
            flags = schema["classes"]["C_BaseEntity"]["fields"]["m_fFlags"]
            if isinstance(flags, dict):
                flags = flags["offset"]
            fields = schema["classes"]["C_BaseEntity"]["fields"]
            velocity = fields.get("m_vecAbsVelocity")
            if isinstance(velocity, dict):
                velocity = velocity["offset"]
            def field(cls,name):
                value=schema['classes'].get(cls,{}).get('fields',{}).get(name)
                return value.get('offset') if isinstance(value,dict) else value
            collision=field('C_BaseEntity','m_pCollision')
            pointer=collision is not None
            if collision is None:collision=field('C_BaseModelEntity','m_Collision')
            snapshot = LiveOffsets(offsets["dwLocalPlayerPawn"], buttons["jump"],
                                   flags, revision, info["build_number"],
                                   document["engine2.dll"]["dwBuildNumber"], velocity, buttons.get("duck"),
                                   field('C_BaseEntity','m_pGameSceneNode'),field('CGameSceneNode','m_vecAbsOrigin'),
                                   collision,field('CCollisionProperty','m_vecMins'),field('CCollisionProperty','m_vecMaxs'),pointer,field('C_BaseEntity','m_iHealth'),field('C_BaseEntity','m_nActualMoveType')).validate()
        except (OSError, ValueError, KeyError, TypeError) as network_error:
            try:
                cached = json.loads(self.cache.read_text(encoding="utf-8"))
                age = time.time() - cached["fetched_at"]
                if not 0 <= age <= CACHE_MAX_AGE:
                    raise ValueError("Cached offsets expired")
                return LiveOffsets(**cached["offsets"]).validate(), True
            except (OSError, ValueError, KeyError, TypeError):
                raise RuntimeError("Current CS2 offsets could not be verified. Check your connection and restart.") from network_error
        try:
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.cache.with_suffix(".tmp")
            temporary.write_text(json.dumps({"fetched_at": time.time(), "offsets": asdict(snapshot)}), encoding="utf-8")
            temporary.replace(self.cache)
        except OSError:
            pass  # A read-only install can still use the verified in-memory snapshot.
        return snapshot, False
