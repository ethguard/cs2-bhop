"""Read-only VPK inspection and strict, un-decimated GLB physics import.

Use Source2Viewer-CLI to decode compiled map physics. No game files are edited.
Coordinate conversion is deliberately explicit: only Source2Viewer's Z-up
physics export profile is accepted here. Real-map alignment must be validated.
"""
from __future__ import annotations
import json,struct,zlib,math
from pathlib import Path
from collision import CollisionWorld

MAX_BYTES=512*1024*1024

class VPK:
    def __init__(self,path):
        self.path=Path(path);self.entries={}
        with self.path.open('rb') as f:
            raw=f.read(12)
            if len(raw)!=12:raise ValueError('Truncated VPK header')
            magic,version,size=struct.unpack('<III',raw)
            if magic!=0x55AA1234 or version not in (1,2) or size>64*1024*1024:raise ValueError('Unsupported VPK header')
            header=12 if version==1 else 28
            f.seek(header);tree=f.read(size)
            if len(tree)!=size:raise ValueError('Truncated VPK directory')
        self.data_offset=header+size;pos=0
        def word():
            nonlocal pos
            end=tree.find(b'\0',pos,min(len(tree),pos+4097))
            if end<0:raise ValueError('Invalid VPK string')
            value=tree[pos:end].decode('utf-8');pos=end+1;return value
        while (extension:=word()):
            while (directory:=word()):
                while (name:=word()):
                    if pos+18>len(tree):raise ValueError('Truncated VPK entry')
                    crc,preload,archive,offset,length,terminator=struct.unpack_from('<IHHIIH',tree,pos);pos+=18
                    if terminator!=0xffff or pos+preload>len(tree) or length+preload>MAX_BYTES:raise ValueError('Invalid VPK entry')
                    key=((directory+'/' if directory!=' ' else '')+name+('.'+extension if extension!=' ' else '')).replace('\\','/')
                    if '..' in key.split('/') or key.startswith('/') or ':' in key:raise ValueError('Invalid VPK path')
                    if key in self.entries:raise ValueError('Duplicate VPK path')
                    self.entries[key]=(crc,archive,offset,length,tree[pos:pos+preload]);pos+=preload

    def read(self,key):
        crc,archive,offset,length,preload=self.entries[key]
        if archive==0x7fff:path=self.path;offset+=self.data_offset
        else:
            if not self.path.stem.endswith('_dir'):raise ValueError('Unsupported split map archive')
            path=self.path.with_name(self.path.stem[:-4]+f'_{archive:03}.vpk')
        if offset+length>path.stat().st_size:raise ValueError('VPK entry is outside archive')
        with path.open('rb') as f:f.seek(offset);data=preload+f.read(length)
        if len(data)!=len(preload)+length or zlib.crc32(data)&0xffffffff!=crc:raise ValueError('VPK entry CRC mismatch')
        return data

def matrix(node):
    if 'matrix' in node:
        m=node['matrix']
        if len(m)!=16 or not all(math.isfinite(v) for v in m):raise ValueError('Invalid node matrix')
        return tuple(m)
    x,y,z,w=node.get('rotation',(0,0,0,1));sx,sy,sz=node.get('scale',(1,1,1));tx,ty,tz=node.get('translation',(0,0,0))
    if abs(x*x+y*y+z*z+w*w-1)>1e-4:raise ValueError('Non-unit node rotation')
    return ((1-2*y*y-2*z*z)*sx,(2*x*y+2*w*z)*sx,(2*x*z-2*w*y)*sx,0,
            (2*x*y-2*w*z)*sy,(1-2*x*x-2*z*z)*sy,(2*y*z+2*w*x)*sy,0,
            (2*x*z+2*w*y)*sz,(2*y*z-2*w*x)*sz,(1-2*x*x-2*y*y)*sz,0,tx,ty,tz,1)

IDENTITY=(1,0,0,0,0,1,0,0,0,0,1,0,0,0,0,1)
def matmul(a,b):return tuple(sum(a[k*4+r]*b[c*4+k] for k in range(4)) for c in range(4) for r in range(4))
def point(m,p):return tuple(sum(m[k*4+r]*p[k] for k in range(3))+m[12+r] for r in range(3))

def player_collision(extras):
    """Filter exported physics using player-solid and sensory-only interactions.

    CS2 scripts/collision_properties.txt defines default_block_sound as solid
    and no_collision_block_sound as sound-only. Do not treat either as unknown.
    """
    def tags(key):
        value=extras.get(key,[])
        if not isinstance(value,list) or any(not isinstance(tag,str) for tag in value):
            raise ValueError('Invalid collision interaction metadata')
        return {tag.lower() for tag in value if tag}
    if tags('InteractExclude') & {'player','player_movement'}:return False
    group=extras.get('CollisionGroup','').lower()
    if group=='default':return True
    if group=='collision_group_debris_block_projectile':return False
    if group!='conditionallysolid':raise ValueError('Unknown physics collision group: '+group)
    interact=tags('InteractAs')
    if interact & {'solid','contents_solid','solid_no_block_los','contents_solid_no_block_los',
                   'playerclip','passbullets','window','ladder'}:return True
    nonplayer={'csgo_grenadeclip','csgo_droneclip','sky','npcclip','navclip','water','blocklight','blocklos','blocksound'}
    if interact<=nonplayer:return False
    raise ValueError('Unknown player collision interactions: '+', '.join(sorted(interact-nonplayer)))

def load_physics_glb(path,*,profile='source2viewer_z_up',world_factory=CollisionWorld):
    if profile not in ('source2viewer_z_up','source2viewer_21'):raise ValueError('Unknown physics coordinate profile')
    path=Path(path)
    if not 20<=path.stat().st_size<=MAX_BYTES:raise ValueError('Invalid GLB size')
    raw=path.read_bytes();magic,version,total=struct.unpack_from('<III',raw)
    if magic!=0x46546c67 or version!=2 or total!=len(raw):raise ValueError('Invalid GLB header')
    pos=12;doc=None;binary=None
    while pos<len(raw):
        if pos+8>len(raw):raise ValueError('Truncated GLB chunk')
        size,kind=struct.unpack_from('<II',raw,pos);pos+=8
        if size%4 or pos+size>len(raw):raise ValueError('Invalid GLB chunk')
        if kind==0x4e4f534a:
            if doc is not None:raise ValueError('Duplicate GLB JSON chunk')
            doc=json.loads(raw[pos:pos+size])
        elif kind==0x004e4942:
            if binary is not None:raise ValueError('Duplicate GLB BIN chunk')
            binary=memoryview(raw)[pos:pos+size]
        pos+=size
    if doc is None or binary is None or doc.get('asset',{}).get('version')!='2.0':raise ValueError('Missing GLB data')
    if doc.get('extensionsRequired') or doc.get('skins') or doc.get('animations'):raise ValueError('Unsupported dynamic/compressed physics export')
    if len(doc.get('buffers',[]))!=1 or 'uri' in doc['buffers'][0] or doc['buffers'][0]['byteLength']>len(binary):raise ValueError('Unsupported GLB buffer')
    def accessor(index,positions=False):
        a=doc['accessors'][index]
        if 'sparse' in a or a.get('normalized'):raise ValueError('Sparse/normalized collision accessor unsupported')
        if positions:
            if a['componentType']!=5126 or a['type']!='VEC3':raise ValueError('Collision positions must be float VEC3')
            fmt,count='fff',3
        else:
            if a['type']!='SCALAR' or a['componentType'] not in (5121,5123,5125):raise ValueError('Invalid triangle index type')
            fmt,count={5121:'B',5123:'H',5125:'I'}[a['componentType']],1
        view=doc['bufferViews'][a['bufferView']]
        if view.get('buffer',0)!=0:raise ValueError('Invalid buffer index')
        size=struct.calcsize('<'+fmt);stride=view.get('byteStride',size);n=a['count'];offset=a.get('byteOffset',0);base=view.get('byteOffset',0)
        if n<0 or n>6_000_000 or stride<size or base<0 or offset<0 or base+view['byteLength']>len(binary) or offset+(max(0,n-1)*stride+size if n else 0)>view['byteLength']:raise ValueError('Collision accessor outside buffer')
        return [struct.unpack_from('<'+fmt,binary,base+offset+i*stride) if count>1 else struct.unpack_from('<'+fmt,binary,base+offset+i*stride)[0] for i in range(n)]
    def triangles():
        nodes=doc.get('nodes',[]);scene=doc.get('scene',0)
        if not doc.get('scenes') or not 0<=scene<len(doc['scenes']):raise ValueError('Missing collision scene')
        if profile=='source2viewer_21':
            basis=(0,0,.0254,0,.0254,0,0,0,0,.0254,0,0,0,0,0,1)
            for root in doc['scenes'][scene].get('nodes',[]):
                if any(abs(a-b)>1e-6 for a,b in zip(matrix(nodes[root]),basis)):raise ValueError('Unrecognized Source2Viewer physics basis')
        def walk(index,parent,ancestors):
            if index in ancestors or len(ancestors)>64 or not 0<=index<len(nodes):raise ValueError('Invalid collision node graph')
            node=nodes[index];transform=matmul(parent,matrix(node));ancestors=ancestors|{index}
            if not all(math.isfinite(v) for v in transform):raise ValueError('Nonfinite transform')
            include=True
            if profile=='source2viewer_21' and 'mesh' in node:
                include=player_collision(node.get('extras',{}))
            if 'mesh' in node and include:
                for primitive in doc['meshes'][node['mesh']]['primitives']:
                    if primitive.get('mode',4)!=4 or primitive.get('targets'):raise ValueError('Physics export must contain static triangles')
                    vertices=[point(transform,v) for v in accessor(primitive['attributes']['POSITION'],True)]
                    if profile=='source2viewer_21':vertices=[(v[2]/.0254,v[0]/.0254,v[1]/.0254) for v in vertices]
                    indices=accessor(primitive['indices']) if 'indices' in primitive else list(range(len(vertices)))
                    if len(indices)%3 or any(i>=len(vertices) or i<0 for i in indices):raise ValueError('Invalid physics indices')
                    for i in range(0,len(indices),3):yield tuple(vertices[n] for n in indices[i:i+3])
            for child in node.get('children',[]):yield from walk(child,transform,ancestors)
        for root in doc['scenes'][scene].get('nodes',[]):yield from walk(root,IDENTITY,set())
    return world_factory(triangles())
