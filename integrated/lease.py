"""Process lease whose descriptor can be released from a different HTTP thread.

Accounting transactions still use contexto_datos; this lease only owns an engine
or model session. Kernel locks are interoperable with the legacy owner locks.
"""
import os
import threading

from broker.alpaca_paper import PaperError, regular_path
from execution.accounting_lock import _bloquear, _desbloquear, NOMBRE_BLOQUEO

_guard=threading.Lock()
_held=set()


class Lease:
    def __init__(self,directory):
        self.directory=regular_path(directory)
        self.key=os.path.normcase(str(self.directory.resolve()))
        self.fd=None

    def __enter__(self):
        with _guard:
            if self.key in _held:raise PaperError('Otra instancia o sesión tiene el bloqueo solicitado')
            self.directory.mkdir(parents=True,exist_ok=True)
            path=regular_path(self.directory/NOMBRE_BLOQUEO)
            fd=os.open(path,os.O_RDWR|os.O_CREAT|getattr(os,'O_BINARY',0),0o600)
            try:
                os.set_inheritable(fd,False);_bloquear(fd)
            except OSError:
                os.close(fd);raise PaperError('Otra instancia tiene el bloqueo de operaciones/modelo') from None
            self.fd=fd;_held.add(self.key)
        return self

    def __exit__(self,*args):
        with _guard:
            if self.fd is not None:
                try:_desbloquear(self.fd)
                finally:
                    os.close(self.fd);self.fd=None;_held.discard(self.key)


class ExistingLease(Lease):
    """Fence legacy writers using their actual existing kernel lock, no file writes."""
    def __enter__(self):
        with _guard:
            if self.key in _held:raise PaperError('Otro escritor activo en el libro original')
            try:
                fd=os.open(regular_path(self.directory/NOMBRE_BLOQUEO),os.O_RDWR)
                try:_bloquear(fd)
                except BaseException:os.close(fd);raise
            except OSError:raise PaperError('Otro escritor activo o bloqueo original no accesible; no iniciar') from None
            self.fd=fd;_held.add(self.key)
        return self
