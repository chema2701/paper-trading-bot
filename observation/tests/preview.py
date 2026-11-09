"""QA only: synthetic prices/probabilities, temporary auth, external network blocked."""
import argparse
import os
import sys
import threading
from pathlib import Path

p=argparse.ArgumentParser();p.add_argument('--output',required=True);p.add_argument('--port',type=int,default=8789)
args=p.parse_args();root=Path(args.output).resolve();root.mkdir(parents=True,exist_ok=False)
repo=Path(__file__).resolve().parents[2];sys.path[:0]=[str(repo)]


def audit(event,arguments):
    if event in {'sqlite3.connect','subprocess.Popen','os.system','os.exec','os.posix_spawn'}:
        raise PermissionError('QA: no database or child process')
    if event in {'socket.connect','socket.bind'}:
        target=arguments[1]
        if not isinstance(target,tuple) or target[0]!='127.0.0.1':raise PermissionError('QA: only loopback')
    if event=='socket.getaddrinfo' and arguments[0] not in {'127.0.0.1','localhost',None}:
        raise PermissionError('QA: no external DNS')
    if event=='open':
        name,mode,flags=arguments
        if isinstance(name,int):return
        path=Path(os.fsdecode(name)).resolve()
        writing=(mode and any(c in mode for c in 'wax+')) or flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_APPEND|os.O_TRUNC)
        if writing and not path.is_relative_to(root):raise PermissionError('QA: writes only under temporary root')
        if (path.name.endswith('.local.json') or path.name.startswith('.env')) and not path.is_relative_to(root):
            raise PermissionError('QA: no real credentials')
    if event in {'os.mkdir','os.remove','os.rmdir','os.chmod'}:
        path=Path(os.fsdecode(arguments[0])).resolve()
        if not path.is_relative_to(root):raise PermissionError('QA: temporary root only')


sys.addaudithook(audit)
from dashboard.auth import Auth,create_auth
from dashboard.server import DashboardServer
from multiasset.settings import Settings,example
from observation.service import ObservationService
from observation.source import ObservationSource
from observation.tests.test_observation import Clock,FixtureClient,MODEL

clock=Clock();settings=Settings.parse(example())
source=ObservationSource('QA-NO-CREDENTIALS',settings,MODEL,root/'data',clock=clock,client_factory=FixtureClient)
source.fetch();clock.advance(minutes=7);source.fetch()
# Fill only the educational daily chart/indicator fixtures; no prices are invented in connected mode.
dates=source.calendar.completed_sessions(clock())[-240:]
source.daily={s:[dict(date=d,close=100+j*2+i*.2,volume=1000000) for i,d in enumerate(dates)] for j,s in enumerate(settings.universe)}
source.daily_last_complete=dates[-1]
auth_path=root/'qa-auth.local.json';create_auth(auth_path,'only-local-model-qa-20261109')
service=ObservationService(source,settings);service.data=source._dashboard_data()
server=DashboardServer(args.port,service,Auth(auth_path));service.start_worker()
timer=threading.Timer(900,server.shutdown);timer.daemon=True;timer.start()
print('QA SOFTWARE FIXTURE ONLY: http://127.0.0.1:'+str(server.server_port),flush=True)
print('Temporary QA password: only-local-model-qa-20261109; no real credentials or market network.',flush=True)
try:server.serve_forever(poll_interval=.1)
except KeyboardInterrupt:pass
finally:
    timer.cancel();server.server_close();service.close()
    print('QA preview closed.',flush=True)