"""Run the actual launcher against a temporary synthetic server, including browser reuse."""
import http.client
import json
import sys
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from integrated import __main__ as application
from integrated.launcher import launch
from integrated.server import IntegratedServer
from dashboard.auth import create_auth


def check():
    with tempfile.TemporaryDirectory() as directory:
        root=Path(directory);auth=root/'auth.local.json'
        create_auth(auth,'synthetic-check-only')
        (root/'runtime').mkdir()
        opened=threading.Event();servers=[];codes=[]
        def server(*args,**kwargs):
            instance=IntegratedServer(*args,**kwargs);servers.append(instance);return instance
        import socket
        with socket.socket() as sock:
            sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        args=['--demo','--port',str(port),'--capture',str(root/'absent'),'--auth-file',str(auth)]
        with patch.object(application,'ROOT',root),patch.object(application,'IntegratedServer',side_effect=server),patch('webbrowser.open',side_effect=lambda url:opened.set()) as browser:
            thread=threading.Thread(target=lambda:codes.append(launch(args)),daemon=True);thread.start()
            try:
                assert opened.wait(30),'Launcher failed before browser open'
                conn=http.client.HTTPConnection('127.0.0.1',port,timeout=5)
                try:
                    conn.request('GET','/api/build');build=json.load(conn.getresponse());assert build['simulation'] is True
                    conn.request('GET','/api/state');reply=conn.getresponse();assert reply.status==401;reply.read()
                finally:conn.close()
                assert launch(args)==0 and len(servers)==1 and browser.call_count==2
            finally:
                if servers:servers[0].shutdown()
                thread.join(15)
            assert codes==[0],'Unexpected exit'
    print('Launcher: dependencies, synthetic boot, login boundary, reuse, shutdown OK')


if __name__=='__main__':check()
