from http.server import ThreadingHTTPServer,SimpleHTTPRequestHandler
from pathlib import Path
from urllib.request import urlopen
from zipfile import ZipFile
from tempfile import TemporaryDirectory
import json,shutil
ROOT=Path('/site'); URL='https://github.com/geelbusje/Speedcamera/archive/refs/heads/main.zip'
class H(SimpleHTTPRequestHandler):
 def __init__(self,*a,**k): super().__init__(*a,directory=str(ROOT),**k)
 def do_POST(self):
  if self.path!='/github-update': self.send_error(404); return
  try:
   with TemporaryDirectory() as d:
    z=Path(d)/'r.zip'; z.write_bytes(urlopen(URL,timeout=30).read())
    with ZipFile(z) as f:f.extractall(d)
    src=next(Path(d).glob('Speedcamera-*'))
    for p in src.iterdir():
     if p.name in {'server.py','Dockerfile'}:continue
     t=ROOT/p.name
     if p.is_dir():shutil.copytree(p,t,dirs_exist_ok=True)
     else:shutil.copy2(p,t)
   self.reply(200,{'message':'Website bijgewerkt vanaf GitHub.'})
  except Exception as e:self.reply(500,{'message':f'Update mislukt: {e}'})
 def reply(self,c,o):
  b=json.dumps(o).encode();self.send_response(c);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)
ThreadingHTTPServer(('0.0.0.0',8765),H).serve_forever()
