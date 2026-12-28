import sys, secrets, time, threading, webbrowser, io, socket
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
from urllib.parse import quote
root=Path(__file__).resolve().parent
sys.path.insert(0,str(root.parent/'scanlib'))
import av
av.logging.set_level(av.logging.PANIC)
from hub_address import hub_address
host='HANOHUB'
token=secrets.token_urlsafe(32)
latest=None
message='Verbinden...'
stop=threading.Event()
pref=root/'kanaal.txt'
saved=int(pref.read_text()) if pref.exists() else 0
channel_now=saved or 1
revision=0
lock=threading.Lock()

class Page(BaseHTTPRequestHandler):
    def log_message(self,*args): pass
    def do_POST(self):
        global revision,channel_now,latest,saved,message
        if (self.headers.get('Host')!=self.server.server_name_local or
            self.headers.get('Origin')!='http://'+self.server.server_name_local or
            not secrets.compare_digest(self.headers.get('X-Key',''),token)):
            return self.send_error(403)
        with lock:
            if self.path=='/bewaar' and latest and time.monotonic()-latest[0]<3 and self.headers.get('X-Channel')==str(channel_now):
                pref.write_text(str(channel_now))
                saved=channel_now
            elif self.path in ['/kanaal/'+str(n) for n in range(1,65)]:
                channel_now=int(self.path.split('/')[-1])
                revision+=1
                latest=None
                message='Kanaal wisselen...'
            else:return self.send_error(409)
        self.send_response(204);self.end_headers()
    def do_GET(self):
        if self.headers.get('Host')!=self.server.server_name_local:
            return self.send_error(403)
        if self.path=='/':
            data=(root/'index.html').read_bytes()
            mime='text/html; charset=utf-8'
        elif self.path=='/beeld' and secrets.compare_digest(self.headers.get('X-Key',''),token):
            with lock:pic,ch=latest,channel_now
            if pic and time.monotonic()-pic[0]<3:
                _,stamp,data=pic
                mime='image/jpeg'
            else:
                data=message.encode()
                mime='text/plain; charset=utf-8'
        else: return self.send_error(403)
        self.send_response(200)
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Frame-Options','DENY')
        self.send_header('Cross-Origin-Resource-Policy','same-origin')
        self.send_header('Content-Type',mime)
        if self.path=='/beeld':
            self.send_header('X-Channel',str(ch))
            self.send_header('X-Saved',str(saved))
        if mime=='image/jpeg':self.send_header('X-Time',str(stamp))
        self.send_header('Content-Length',str(len(data)))
        self.end_headers()
        try:self.wfile.write(data)
        except OSError:pass

def serve():
    s=ThreadingHTTPServer(('127.0.0.1',0),Page)
    s.server_name_local='127.0.0.1:'+str(s.server_port)
    threading.Thread(target=s.serve_forever,daemon=True).start()
    return s

def read(user,password,channel,port):
    global channel_now,message
    channel_now=channel
    while not stop.is_set():
        with lock:ver,ch=revision,channel_now
        if play(user,password,ch,port,ver)=='denied':return
        while ver==revision and not stop.wait(.15):pass

def play(user,password,channel,port,ver):
    global latest,message
    while not stop.is_set() and ver==revision:
        try:
            address=hub_address(host)
            with socket.create_connection((address,port),timeout=4):pass
        except (OSError, LookupError):
            message='Hub niet bereikbaar. Controleer RTSP en poort.'
            stop.wait(5)
            continue
        try:
            url=f'rtsp://{quote(user,safe="")}:{quote(password,safe="")}@{address}:{port}/Preview_{channel:02d}_main'
            with av.open(url,options={'rtsp_transport':'tcp','allowed_media_types':'video'},timeout=(8,6)) as src:
                for f in src.decode(video=0):
                    if stop.is_set() or ver!=revision:return
                    stamp=f.time if f.time is not None else time.monotonic()
                    out=io.BytesIO()
                    f.reformat(width=800,height=600,format='rgb24').to_image().save(out,'JPEG',quality=84)
                    with lock:
                        if ver!=revision:return
                        latest=time.monotonic(),stamp,out.getvalue()
                        message=f'Live op kanaal {channel_now}. Kies de camera op de website.'
        except Exception as e:
            if '401' in str(e) or '403' in str(e):
                message='Toegang geweigerd. Controleer de Hub-login en verbind opnieuw.'
                return 'denied'
            message='Geen videobeeld. Controleer kanaal en Hub-login.'
            if latest is None:return
        latest=None
        message='Stream onderbroken. Opnieuw verbinden...'
        stop.wait(3)

def main():
    import tkinter as tk
    from tkinter import ttk
    win=tk.Tk()
    win.title('Straatmeter | Reolink Home Hub')
    box=ttk.Frame(win,padding=24);box.pack()
    ttk.Label(box,text='Camerakeuze   /   '+host,font=('Segoe UI',14,'bold')).grid(row=0,columnspan=2,pady=10)
    fields=[]
    for i,(label,val) in enumerate([('Hub-gebruiker','admin'),('Hub-wachtwoord',''),('RTSP-kanaal',str(channel_now)),('RTSP-poort','554')],1):
        ttk.Label(box,text=label).grid(row=i,column=0,sticky='w')
        ent=ttk.Entry(box,width=28,show='*' if i==2 else '')
        ent.insert(0,val);ent.grid(row=i,column=1,pady=5);fields.append(ent)
    fields[1].focus_set()
    status=ttk.Label(box,text='Alleen lokaal. Sluit dit venster om te stoppen.',wraplength=340)
    status.grid(row=5,columnspan=2,pady=12)
    server=serve()
    def show():
        webbrowser.open('http://'+server.server_name_local+'/#'+token)
    def start():
        global message,latest
        u,p,ch,port=[f.get() for f in fields]
        if not (u and p and ch.isdecimal() and 1<=int(ch)<=64 and port.isdecimal() and 1<=int(port)<=65535):
            status.config(text='Controleer de vier velden.');return
        latest=None;message='Verbinden...'
        fields[1].delete(0,'end')
        btn.config(state='disabled')
        th=threading.Thread(target=read,args=(u,p,int(ch),int(port)),daemon=True)
        th.start()
        def refresh():
            status.config(text=message)
            if th.is_alive():win.after(500,refresh)
            else:btn.config(state='normal')
        refresh();show()
    btn=ttk.Button(box,text='Verbinden',command=start);btn.grid(row=6,column=0)
    ttk.Button(box,text='Website openen',command=show).grid(row=6,column=1)
    def check():
        global message
        if btn.instate(['disabled']):return
        port=fields[3].get()
        if not port.isdecimal() or not 1<=int(port)<=65535:
            status.config(text='Controleer de poort.')
            return
        def probe():
            global message
            try:
                with socket.create_connection((hub_address(host),int(port)),timeout=3) as sock:
                    sock.sendall(b'OPTIONS * RTSP/1.0\r\nCSeq: 1\r\n\r\n')
                    ok=sock.recv(64).startswith(b'RTSP/')
                result='RTSP bereikbaar. Vul je Hub-login in en klik op Verbinden.' if ok else 'Geen RTSP-antwoord. Controleer de poort.'
            except OSError:
                result='RTSP niet bereikbaar. Vink RTSP aan bij Serverinstellingen op de Hub en sla op.'
            def finish():
                global message
                if not btn.instate(['disabled']):
                    message=result
                    status.config(text=result)
            win.after(0,finish)
        threading.Thread(target=probe,daemon=True).start()
    ttk.Button(box,text='RTSP controleren',command=check).grid(row=7,columnspan=2,pady=8)
    win.after(300,check)
    win.mainloop();stop.set()
if __name__=='__main__':main()
