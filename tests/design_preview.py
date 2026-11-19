"""Read-only UI fixture for headless layout checks; no engine or broker exists."""
import json
import sys
import threading
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote

def local_only(event,args):
    if event in ('socket.connect','socket.bind'):
        address=args[1]
        if not isinstance(address,tuple) or address[0] not in ('127.0.0.1','::1','localhost'):
            raise RuntimeError('The design preview forbids external network connections')
sys.addaudithook(local_only)

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from multiasset.settings import Settings,example
from neural_view.capture import VerifiedCapture
from neural_view.service import ConsultationService
from integrated.workspace import Workspace

OUT=Path(sys.argv[1]).resolve();OUT.mkdir(parents=True,exist_ok=False)
archive=ConsultationService(Settings.parse(example()),ROOT/'research/experiments/v1-iex-20261108',
    VerifiedCapture(ROOT.parent/'red-neuronal-v1/captura-20261109'))
from integrated.profile import PROFILE
workspace=Workspace(ROOT,ROOT.parents[3]/'2026-11-09/trading-bot-prospective-protocol-v1')
def state():
    return dict(profile=PROFILE,operations=dict(entries_enabled=False,running=False,last_error=None),
        policy=dict(authorized=False,reason='Vista de diseño de solo lectura. Sin motor ni bróker.',version='ui-review-only'),
        can_start=False,environment='software_test_fixture',preflight=[],finance=None,
        archive=archive.state(),observation=None,learning=dict(state='recopilando',active_model='frozen'),
        activity=[],last_cycle=None,neural_explorer=None)

class Handler(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def send(self,status,payload,mime='application/json; charset=utf-8'):
        data=payload if isinstance(payload,bytes) else json.dumps(payload,ensure_ascii=False).encode()
        self.send_response(status);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(data)))
        self.send_header('Cache-Control','no-store');self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; frame-src 'self'")
        self.end_headers();self.wfile.write(data)
    def do_GET(self):
        path=unquote(urlsplit(self.path).path)
        if path in ('/','/app.css','/app.js'):
            filename={'/':'index.html','/app.css':'app.css','/app.js':'app.js'}[path]
            mime={'/':'text/html; charset=utf-8','/app.css':'text/css; charset=utf-8','/app.js':'application/javascript; charset=utf-8'}[path]
            return self.send(200,(ROOT/'integrated/static'/filename).read_bytes(),mime)
        if path=='/favicon.svg':return self.send(200,b'<svg xmlns="http://www.w3.org/2000/svg"/>','image/svg+xml')
        if path=='/api/session':return self.send(200,dict(csrf='read-only-design-fixture'))
        if path=='/api/state':return self.send(200,state())
        if path=='/api/workspace':return self.send(200,workspace.snapshot())
        if path.startswith('/api/history/'):
            try:return self.send(200,archive.history(path.rsplit('/',1)[1]))
            except KeyError:return self.send(404,dict(error='Fuera del universo'))
        return self.send(404,dict(error='Solo vista de diseño'))
    def do_POST(self):self.send(405,dict(error='Esta vista de prueba no ejecuta acciones'))

server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
metadata=dict(url=f'http://127.0.0.1:{server.server_port}',read_only=True,engine_present=False,external_requests=0)
(OUT/'preview.json').write_text(json.dumps(metadata),encoding='utf-8');print(json.dumps(metadata),flush=True)
def stop():
    while not (OUT/'stop-preview').exists():threading.Event().wait(.25)
    server.shutdown()
threading.Thread(target=stop,daemon=True).start()
if '--check' in sys.argv:
    def check():
        try:
            conn=http.client.HTTPConnection('127.0.0.1',server.server_port,timeout=15)
            for path in ('/','/app.css','/app.js','/api/state','/api/history/SPY'):
                conn.request('GET',path);response=conn.getresponse();body=response.read()
                assert response.status==200,(path,response.status)
                if path.endswith('/SPY'):
                    print('Cached SPY bars:',len(json.loads(body).get('bars',[])),flush=True)
            conn.request('POST','/api/control',body='{}');response=conn.getresponse();response.read();assert response.status==405
            conn.close();(OUT/'http-check.json').write_text(json.dumps(dict(passed=True,external_requests=0,orders_possible=False)),encoding='utf-8')
        finally:server.shutdown()
    threading.Thread(target=check,daemon=True).start()
try:server.serve_forever(poll_interval=.2)
finally:server.server_close()
