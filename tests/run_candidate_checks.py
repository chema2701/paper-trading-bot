"""New isolated test root, loopback-only HTTP, no external sockets/subprocesses."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

root=Path(sys.argv[1]).resolve();output=Path(sys.argv[2]).resolve()
output.mkdir(parents=True,exist_ok=False);tempfile.tempdir=str(output)
sys.path[:0]=[str(root),str(root/'tests')]


def inside(path):
    if isinstance(path,int):return
    path=os.fsdecode(path)
    if path.startswith('file:'):
        from urllib.parse import urlparse,unquote
        path=unquote(urlparse(path).path)
        if os.name=='nt' and path.startswith('/') and len(path)>2 and path[2]==':':path=path[1:]
    if not Path(path).absolute().is_relative_to(output):raise PermissionError('Escritura fuera del directorio sintético')


def audit(event,args):
    if event=='open':
        path,mode,flags=args
        if (mode and any(x in mode for x in 'wax+')) or flags&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND):inside(path)
    elif event=='sqlite3.connect' and args[0]!=':memory:':inside(args[0])
    elif event in {'os.remove','os.rmdir','os.mkdir','os.chmod','os.truncate'}:inside(args[0])
    elif event=='os.rename':inside(args[0]);inside(args[1])
    elif event in {'socket.connect','socket.bind'}:
        if args[1][0] not in {'127.0.0.1','::1'}:raise PermissionError('Red externa prohibida')
    elif event in {'subprocess.Popen','os.system','os.exec','os.posix_spawn'}:raise PermissionError('Subprocesos prohibidos')


sys.addaudithook(audit)
suite=unittest.defaultTestLoader.loadTestsFromNames(sys.argv[3:])
result=unittest.TextTestRunner(verbosity=2,stream=sys.stdout).run(suite)
assert 'main' not in sys.modules
print(f'RESULTADO: {result.testsRun} pruebas; fallos={len(result.failures)}; errores={len(result.errors)}; solo loopback')
sys.exit(0 if result.wasSuccessful() else 1)
