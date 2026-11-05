"""Disposable localhost QA preview. No paper credentials or external network.

This helper uses a PUBLIC synthetic test password. Production startup uses
dashboard configure-auth/serve and never this helper.
"""
import os
import sys
from pathlib import Path

repo,output,mode=Path(sys.argv[1]).resolve(),Path(sys.argv[2]).resolve(),sys.argv[3]
output.mkdir(parents=True,exist_ok=False)
sys.path.insert(0,str(repo))
def audit(event,args):
    if event in {'sqlite3.connect','subprocess.Popen','os.system'}:raise PermissionError('QA sin bases/procesos')
    if event in {'socket.connect','socket.bind'} and args[1][0]!='127.0.0.1':raise PermissionError('QA solo loopback')
    if event=='open':
        p,m,f=args
        if (m and any(x in m for x in 'wax+')) or f&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC):
            if not isinstance(p,int) and not Path(os.fsdecode(p)).resolve().is_relative_to(output):raise PermissionError('Escritura fuera de QA')
    if event=='os.mkdir' and not Path(args[0]).resolve().is_relative_to(output):raise PermissionError('Directorio fuera de QA')
sys.addaudithook(audit)
from dashboard.auth import create_auth,Auth
from dashboard.server import DashboardServer
from dashboard.service import AnalysisService
from dashboard.sources import DemoSource,SnapshotSource
from multiasset.settings import Settings,example
settings=Settings.parse(example())
source=DemoSource(settings) if mode=='demo' else SnapshotSource(sys.argv[4],settings)
authfile=output/'qa-auth.local.json'
create_auth(authfile,'solo-vista-local-sintetica')
service=AnalysisService(source,settings,initial=source.fetch())
server=DashboardServer(8787,service,Auth(authfile))
service.start_worker()
print('QA local: http://127.0.0.1:8787 · solo datos históricos/simulados · sin conexión externa',flush=True)
try:server.serve_forever(poll_interval=.2)
except KeyboardInterrupt:pass
finally:server.server_close();service.close()
