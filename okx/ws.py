"""Minimal RFC 6455 WebSocket client (standard library only) and OKX DEMO stream manager.

OKX rules (official v5 docs): the connection drops if nothing is pushed for 30 s, so the client sends the text `ping`
and expects `pong`; private channels need {"op":"login"} signed over timestamp(seconds)+'GET'+'/users/self/verify';
notice code 64008 announces a service upgrade (reconnect). Only the demo hosts in client.DEMO_WS are accepted.
"""
import base64
import hashlib
import json
import os
import socket
import ssl
import struct
import threading
import time
from urllib.parse import urlsplit

from .client import DEMO_WS, sign

GUID = '258EAFA5-E914-47DA-95CA-C5AB0DC85B11'
PING_EVERY = 20
BACKOFF = (1, 2, 5, 10, 20, 30)


class WsError(ConnectionError):
    pass


class WebSocket:
    def __init__(self, url, timeout=15, connector=None):
        if url not in DEMO_WS.values():
            raise WsError('Solo se permiten los WebSocket de OKX Demo Trading')
        parts = urlsplit(url)
        self.host, self.path = parts.hostname, parts.path or '/'
        port = parts.port or 443
        if connector is not None:
            self.sock = connector(self.host, port, timeout)
        else:
            raw = socket.create_connection((self.host, port), timeout=timeout)
            self.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=self.host)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        request = (f'GET {self.path} HTTP/1.1\r\nHost: {self.host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                   f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\nUser-Agent: paper-candidate-okx-demo/1\r\n\r\n')
        self.sock.sendall(request.encode())
        head = b''
        while b'\r\n\r\n' not in head:
            chunk = self.sock.recv(1024)
            if not chunk:
                raise WsError('Conexión cerrada durante el saludo WebSocket')
            head += chunk
            if len(head) > 16384:
                raise WsError('Respuesta de saludo demasiado larga')
        head, self._buffer = head.split(b'\r\n\r\n', 1)
        lines = head.decode('latin-1').split('\r\n')
        if ' 101 ' not in lines[0] + ' ':
            raise WsError(f'Saludo rechazado: {lines[0]}')
        headers = {k.strip().lower(): v.strip() for k, _, v in (line.partition(':') for line in lines[1:])}
        expected = base64.b64encode(hashlib.sha1((key + GUID).encode()).digest()).decode()
        if headers.get('sec-websocket-accept') != expected:
            raise WsError('Saludo WebSocket inválido')
        self.closed = False
        self.send_lock = threading.Lock()

    def _read(self, n):
        while len(self._buffer) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise WsError('Conexión cerrada por el servidor')
            self._buffer += chunk
        data, self._buffer = self._buffer[:n], self._buffer[n:]
        return data

    def _send_frame(self, opcode, payload):
        header = bytes([0x80 | opcode])
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack('>H', n)
        else:
            header += bytes([0x80 | 127]) + struct.pack('>Q', n)
        mask = os.urandom(4)
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
        with self.send_lock:
            self.sock.sendall(header + mask + masked)

    def send(self, text):
        self._send_frame(0x1, text.encode())

    def recv(self):
        """Next text message (str). Answers pings, ignores pongs. Raises socket.timeout when idle."""
        parts, opcode = [], None
        while True:
            b1, b2 = self._read(2)
            fin, op = b1 & 0x80, b1 & 0x0F
            n = b2 & 0x7F
            if n == 126:
                n = struct.unpack('>H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._read(8))[0]
            mask = self._read(4) if b2 & 0x80 else None
            payload = self._read(n)
            if mask:
                payload = bytes(b ^ mask[i % 4] for i, b in enumerate(payload))
            if op == 0x8:
                self.closed = True
                raise WsError('El servidor cerró la conexión')
            if op == 0x9:
                self._send_frame(0xA, payload)
                continue
            if op == 0xA:
                continue
            if op in (0x1, 0x2):
                opcode, parts = op, [payload]
            elif op == 0x0:
                parts.append(payload)
            if fin and opcode is not None:
                return b''.join(parts).decode('utf-8', 'replace')

    def close(self):
        try:
            self._send_frame(0x8, b'')
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass
        self.closed = True


class Stream:
    """One OKX DEMO WebSocket connection kept alive in a daemon thread, resubscribing after every reconnect."""

    def __init__(self, name, url, on_message, credentials=None, clock=time.time, factory=WebSocket):
        self.name, self.url, self.on_message, self.credentials = name, url, on_message, credentials
        self.clock, self.factory = clock, factory
        self.args = []
        self.stop_event = threading.Event()
        self.thread = None
        self.ws = None
        self.connected = False
        self.logged_in = False
        self.last_message = None
        self.messages = 0
        self.reconnects = 0
        self.last_error = None
        self.connected_since = None
        self.lock = threading.Lock()
        self.rate = []                      # timestamps of the last minute of data pushes

    def set_args(self, args):
        with self.lock:
            old, self.args = self.args, list(args)
            ws = self.ws if self.connected else None
        if ws is None:
            return
        removed = [a for a in old if a not in self.args]
        added = [a for a in self.args if a not in old]
        try:
            if removed:
                ws.send(json.dumps(dict(op='unsubscribe', args=removed)))
            for i in range(0, len(added), 50):
                ws.send(json.dumps(dict(op='subscribe', args=added[i:i + 50])))
        except OSError as error:
            self.last_error = f'{type(error).__name__}: {error}'

    def start(self):
        if self.thread is None or not self.thread.is_alive():
            self.stop_event.clear()
            self.thread = threading.Thread(target=self._run, name=f'okx-demo-{self.name}', daemon=True)
            self.thread.start()

    def stop(self):
        self.stop_event.set()
        ws = self.ws
        if ws is not None:
            ws.close()
        if self.thread is not None:
            self.thread.join(5)
        self.connected = self.logged_in = False

    def status(self, now=None):
        now = now or self.clock()
        self.rate = [t for t in self.rate if now - t <= 60]
        return dict(name=self.name, url=self.url, connected=self.connected, logged_in=self.logged_in if self.credentials else None,
                    last_message_age_s=None if self.last_message is None else round(now - self.last_message, 1),
                    messages_per_minute=len(self.rate), reconnects=self.reconnects, error=self.last_error,
                    subscriptions=len(self.args))

    def _login(self, ws):
        api_key, secret, passphrase = self.credentials()
        ts = str(int(self.clock()))
        ws.send(json.dumps(dict(op='login', args=[dict(apiKey=api_key, passphrase=passphrase, timestamp=ts,
                                                       sign=sign(secret, ts, 'GET', '/users/self/verify'))])))
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            msg = json.loads(ws.recv())
            if msg.get('event') == 'login' and str(msg.get('code')) == '0':
                return
            if msg.get('event') == 'error':
                raise WsError(f'Inicio de sesión WebSocket rechazado ({msg.get("code")}): {msg.get("msg")}')
        raise WsError('Sin respuesta al inicio de sesión WebSocket')

    def _run(self):
        attempt = 0
        while not self.stop_event.is_set():
            try:
                ws = self.factory(self.url)
                self.ws = ws
                if self.credentials:
                    self._login(ws)
                    self.logged_in = True
                with self.lock:
                    args = list(self.args)
                for i in range(0, len(args), 50):
                    ws.send(json.dumps(dict(op='subscribe', args=args[i:i + 50])))
                self.connected, self.connected_since, attempt = True, self.clock(), 0
                self.last_error = None
                ws.sock.settimeout(PING_EVERY)
                while not self.stop_event.is_set():
                    try:
                        text = ws.recv()
                    except socket.timeout:
                        ws.send('ping')
                        continue
                    if text == 'pong':
                        continue
                    msg = json.loads(text)
                    if msg.get('event') == 'notice':
                        raise WsError(f'Aviso de OKX {msg.get("code")}: {msg.get("msg")}')
                    if msg.get('event') == 'error':
                        self.last_error = f'{msg.get("code")}: {msg.get("msg")}'
                        continue
                    if 'data' in msg:
                        now = self.clock()
                        self.last_message, self.messages = now, self.messages + 1
                        self.rate.append(now)
                        if len(self.rate) > 5000:
                            self.rate = self.rate[-5000:]
                        self.on_message(self.name, msg)
            except Exception as error:      # noqa: BLE001 - any failure: reconnect with backoff, never crash the service
                if not self.stop_event.is_set():
                    self.last_error = f'{type(error).__name__}: {error}'
            finally:
                self.connected = self.logged_in = False
                if self.ws is not None:
                    self.ws.close()
                    self.ws = None
            if self.stop_event.is_set():
                break
            self.reconnects += 1
            self.stop_event.wait(BACKOFF[min(attempt, len(BACKOFF) - 1)])
            attempt += 1
