"""Authenticated loopback map identification through game-state integration."""
import json,time,secrets,hmac,threading,os,re
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer

def normalize_map_name(value):
 if not isinstance(value,str) or len(value)>180:return None
 value=value.replace('\\','/').lower()
 if value.startswith('maps/'):value=value[5:]
 if value.endswith('.vpk'):value=value[:-4]
 if re.fullmatch(r'[a-z0-9_][a-z0-9_-]{0,95}',value):return value
 if re.fullmatch(r'workshop/[0-9]{1,20}/[a-z0-9_][a-z0-9_-]{0,95}',value):return value
 return None

def game_directory():
 candidates=[Path(os.environ.get('ProgramFiles(x86)','C:/Program Files (x86)'))/'Steam']
 try:
  import winreg
  with winreg.OpenKey(winreg.HKEY_CURRENT_USER,r'Software\Valve\Steam') as key:candidates.insert(0,Path(winreg.QueryValueEx(key,'SteamPath')[0]))
 except (ImportError,OSError):pass
 for steam in list(candidates):
  libraries=steam/'steamapps/libraryfolders.vdf'
  if libraries.is_file():
   candidates.extend(Path(value.replace('\\\\','\\')) for value in re.findall(r'"path"\s*"([^"]+)"',libraries.read_text(encoding='utf-8')))
 for steam in candidates:
  game=steam/'steamapps/common/Counter-Strike Global Offensive/game/csgo'
  if (game/'gameinfo.gi').is_file():return game
 raise FileNotFoundError('CS2 installation not found')

class MapFeed:
 def __init__(self,data,*,port=43073):
  self.data=Path(data);self.port=port;self.server=None;self.lock=threading.Lock();self.map=None;self.received=0.;self.note='Waiting for map reporting'
  path=self.data/'map-feed.json'
  try:
   self.token=json.loads(path.read_text())['token']
   if not isinstance(self.token,str) or not re.fullmatch('[0-9a-f]{48}',self.token):raise ValueError('Invalid map token')
  except (OSError,ValueError,KeyError):
   self.token=secrets.token_hex(24);self.data.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps({'token':self.token}))
 def accept(self,doc):
  auth=doc.get('auth',{});token=auth.get('token','') if isinstance(auth,dict) else ''
  if not isinstance(token,str) or not hmac.compare_digest(token,self.token):return False
  provider=doc.get('provider',{})
  if not isinstance(provider,dict) or provider.get('appid')!=730:return False
  map_doc=doc.get('map',{});value=map_doc.get('name') if isinstance(map_doc,dict) else None
  if value is not None:
   value=normalize_map_name(value)
   if value is None:self.note='Unsupported map identifier'
  with self.lock:self.map=value;self.received=time.monotonic()
  if value is not None:self.note='Waiting for active map reporting'
  return True
 def snapshot(self):
  with self.lock:return self.map if time.monotonic()-self.received<2.5 else None
 def start(self,install=True):
  owner=self
  class Handler(BaseHTTPRequestHandler):
   def do_POST(self):
    self.connection.settimeout(2)
    try:
     size=int(self.headers.get('Content-Length','0'))
     if not 0<size<=65536:raise ValueError('invalid size')
     doc=json.loads(self.rfile.read(size));accepted=isinstance(doc,dict) and owner.accept(doc)
     self.send_response(200 if accepted else 403);self.end_headers()
    except (ValueError,OSError,AttributeError):self.send_error(400)
   def log_message(self,*args):pass
  try:
   self.server=ThreadingHTTPServer(('127.0.0.1',self.port),Handler);self.server.daemon_threads=True
   threading.Thread(target=self.server.serve_forever,name='Velocity map feed',daemon=True).start()
   if install:
    cfg=game_directory()/'cfg/gamestate_integration_velocity.cfg'
    text='"Velocity map reporting"\n{\n "uri" "http://127.0.0.1:%d/"\n "timeout" "2"\n "buffer" "0.01"\n "throttle" "0.1"\n "heartbeat" "1"\n "auth" { "token" "%s" }\n "data" { "provider" "1" "map" "1" }\n}\n'%(self.port,self.token)
    if not cfg.is_file() or cfg.read_text(encoding='utf-8')!=text:cfg.write_text(text,encoding='utf-8');self.note='Map reporting installed; launch/restart CS2 once'
   return True
  except OSError as error:self.note='Map reporting unavailable: '+str(error);self.close();return False
 def close(self):
  if self.server:self.server.shutdown();self.server.server_close();self.server=None
