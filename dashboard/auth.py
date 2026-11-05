"""Local password hash, expiring server-side sessions and CSRF tokens."""
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
from collections import defaultdict, deque
from pathlib import Path

from broker.alpaca_paper import PaperError, regular_path

ITERATIONS = 600000


def create_auth(path, password):
    path = regular_path(path)
    if not path.name.endswith('.local.json') or not isinstance(password, str) or len(password) < 14 or len(password) > 256:
        raise PaperError('Use *.local.json y una contraseña de 14 a 256 caracteres')
    path.parent.mkdir(parents=True, exist_ok=True)
    salt = secrets.token_hex(24)
    digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(salt), ITERATIONS).hex()
    fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as f:
        json.dump(dict(version=1, salt=salt, digest=digest, iterations=ITERATIONS), f)
        f.flush()
        os.fsync(f.fileno())


class Auth:
    def __init__(self, path, clock=time.monotonic):
        path = regular_path(path)
        raw = json.loads(path.read_text(encoding='utf-8'))
        if (set(raw) != {'version','salt','digest','iterations'} or raw['version'] != 1
                or raw['iterations'] != ITERATIONS or len(bytes.fromhex(raw['salt'])) != 24
                or len(bytes.fromhex(raw['digest'])) != 32):
            raise PaperError('Archivo de autenticación inválido')
        self.salt, self.digest = raw['salt'], raw['digest']
        self.clock = clock
        self.sessions, self.attempts = {}, defaultdict(deque)
        self.lock = threading.RLock()

    def login(self, password, client):
        with self.lock:
            now = self.clock()
            attempts = self.attempts[client]
            while attempts and now-attempts[0] > 60:
                attempts.popleft()
            if len(attempts) >= 5:
                raise PermissionError('rate_limit')
            attempts.append(now)
        if not isinstance(password, str) or len(password) > 256:
            return None
        digest = hashlib.pbkdf2_hmac('sha256', password.encode(), bytes.fromhex(self.salt), ITERATIONS).hex()
        if not hmac.compare_digest(digest, self.digest):
            return None
        with self.lock:
            self.attempts[client].clear()
            self._expire()
            if len(self.sessions) >= 20:
                oldest = min(self.sessions, key=lambda k:self.sessions[k]['created'])
                del self.sessions[oldest]
            token = secrets.token_urlsafe(32)
            self.sessions[token] = dict(created=self.clock(), seen=self.clock(), csrf=secrets.token_urlsafe(32))
            return token

    def _expire(self):
        now = self.clock()
        for token, data in list(self.sessions.items()):
            if now-data['seen'] > 1800 or now-data['created'] > 28800:
                del self.sessions[token]

    def get(self, token):
        with self.lock:
            self._expire()
            session = self.sessions.get(token)
            if session:
                session['seen'] = self.clock()
            return None if session is None else dict(session)

    def logout(self, token):
        with self.lock:
            self.sessions.pop(token, None)
