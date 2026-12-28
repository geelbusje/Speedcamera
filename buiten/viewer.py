"""Read-only origin. Bind only inside the private tunnel network, behind authenticated HTTPS."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import http.client,os,math
from pathlib import Path
INDEX=Path(__file__).with_name('index.html').read_bytes()
HOST='192.168.68.122:8765'
def frame(key):
    conn=http.client.HTTPConnection(HOST,timeout=3)
    try:
        conn.request('GET','/beeld',headers={'X-Key':key})
        r=conn.getresponse()
        if (r.status!=200 or r.getheader('X-Channel')!='1' or r.getheader('X-Saved')!='1'
                or r.getheader('Content-Type')!='image/jpeg'):
            raise ValueError()
        stamp=float(r.getheader('X-Time','nan'))
        data=r.read(1500001)
        if not math.isfinite(stamp) or len(data)>1500000 or not data.startswith(b'\xff\xd8') or not data.endswith(b'\xff\xd9'):
            raise ValueError()
        return data,stamp
    finally:
        conn.close()

class Viewer(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        stamp=None
        if self.path=='/':
            data=INDEX
            mime='text/html; charset=utf-8'
        elif self.path=='/beeld':
            try:data,stamp=frame(self.server.access)
            except (OSError,ValueError,http.client.HTTPException):
                return self.send_error(503)
            mime='image/jpeg'
        else:return self.send_error(404)
        self.send_response(200)
        if stamp is not None:
            self.send_header('X-Channel','1')
            self.send_header('X-Saved','1')
            self.send_header('X-Time',str(stamp))
        self.send_header('Content-Type',mime)
        self.send_header('Content-Length',str(len(data)))
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Referrer-Policy','no-referrer')
        self.send_header('Cache-Control','private, no-store')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.end_headers()
        self.wfile.write(data)

if __name__=='__main__':
    s=ThreadingHTTPServer(('127.0.0.1',8766),Viewer)
    s.access=Path(os.environ['NAS_KEY_FILE']).read_text().strip()
    s.serve_forever()
