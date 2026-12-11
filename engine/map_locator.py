"""Locate installed official and workshop map archives without a map allowlist."""
from pathlib import Path
from map_feed import normalize_map_name
from map_collision_import import VPK

def locate_map(game, name):
    name=normalize_map_name(name)
    if name is None:raise ValueError('Invalid map identifier')
    game=Path(game);base=name.rsplit('/',1)[-1]
    direct=[game/'maps'/(name+'.vpk'),game/'maps'/(name+'_dir.vpk')]
    for path in direct:
        if path.is_file():return path
    workshop=game.parents[3]/'workshop/content/730'
    roots=[game/'maps/workshop',workshop]
    if name.startswith('workshop/'):
        item=name.split('/')[1];roots=[game/'maps/workshop'/item,workshop/item]
    matches={p.resolve() for directory in roots if directory.is_dir()
             for pattern in (base+'.vpk',base+'_dir.vpk') for p in directory.rglob(pattern)}
    if len(matches)==1:return matches.pop()
    if len(matches)>1:raise ValueError('Ambiguous workshop map; full workshop map ID is required')
    if name.startswith('workshop/'):
        candidates={p.resolve() for directory in roots if directory.is_dir() for p in directory.rglob('*.vpk')
                    if not (p.stem.rsplit('_',1)[-1].isdigit() and not p.stem.isdigit())}
        compatible=[]
        for path in candidates:
            try:physics_resource(VPK(path),base);compatible.append(path)
            except (ValueError,KeyError,OSError):pass
        if len(compatible)==1:return compatible[0]
    raise FileNotFoundError('Map archive not installed: '+name)

def physics_resource(archive, name):
    base=name.rsplit('/',1)[-1].lower()
    candidates=[key for key in archive.entries if key.lower().endswith('/world_physics.vmdl_c')]
    exact=[key for key in candidates if key.lower()=='maps/'+base+'/world_physics.vmdl_c']
    if len(exact)==1:return exact[0]
    if len(candidates)==1:return candidates[0]
    raise ValueError('Map needs one identifiable static world physics resource')
