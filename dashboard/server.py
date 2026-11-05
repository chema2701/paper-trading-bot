"""Authenticated, loopback-only HTTP API. No order endpoints exist."""
import hmac
import json
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit, unquote

STATIC = Path(__file__).parent/'static'
COOKIE = 'paper_dashboard_session'
ASSETS = {'/':('index.html','text/html; charset=utf-8'), '/app.css':('app.css','text/css; charset=utf-8'),
          '/app.js':('app.js','application/javascript; charset=utf-8'), '/favicon.svg':('favicon.svg','image/svg+xml')}


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 16

    def __init__(self, port, service, auth, origin=None):
        super().__init__(('127.0.0.1', port), Handler)
        self.service, self.auth = service, auth
        self.origin = origin or f'http://127.0.0.1:{self.server_port}'
        parsed = urlsplit(self.origin)
        if (parsed.scheme not in {'http','https'} or not parsed.netloc or parsed.path or parsed.query or parsed.fragment
                or parsed.username or parsed.password
                or (parsed.scheme == 'http' and parsed.hostname not in {'127.0.0.1','localhost'})):
            self.server_close()
            raise ValueError('Origen HTTPS privado o loopback requerido')
        self.secure = parsed.scheme == 'https'
        self.allowed_hosts = {parsed.netloc, f'127.0.0.1:{self.server_port}', f'localhost:{self.server_port}'}

    def get_request(self):
        connection, address = super().get_request()
        connection.settimeout(5)
        return connection, address


class Handler(BaseHTTPRequestHandler):
    server_version = 'PaperDashboard'
    sys_version = ''

    def log_message(self, *args):
        pass  # No URLs, cookies, passwords or account data in access logs.

    def respond(self, status, data, content_type='application/json; charset=utf-8', cookie=None):
        payload = data if isinstance(data, bytes) else json.dumps(data, ensure_ascii=False, allow_nan=False).encode()
        self.send_response(status)
        for key,value in {'Content-Type':content_type, 'Content-Length':str(len(payload)),
            'Cache-Control':'no-store', 'Pragma':'no-cache', 'X-Content-Type-Options':'nosniff',
            'X-Frame-Options':'DENY', 'Referrer-Policy':'no-referrer',
            'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"}.items():
            self.send_header(key,value)
        if cookie:
            self.send_header('Set-Cookie', cookie)
        self.end_headers()
        self.wfile.write(payload)

    def token(self):
        raw = self.headers.get('Cookie','')
        if len(raw)>4096:
            return ''
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
            return cookie[COOKIE].value if COOKIE in cookie else ''
        except CookieError:
            return ''

    def session_cookie(self, token='', clear=False):
        return (f'{COOKIE}={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age='+('0' if clear else '28800')+
                ('; Secure' if self.server.secure else ''))

    def valid_host(self):
        if self.headers.get('Host') not in self.server.allowed_hosts:
            self.respond(403, dict(error='Host no autorizado'))
            return False
        return True

    def session(self):
        result = self.server.auth.get(self.token())
        if result is None:
            self.respond(401, dict(error='Inicia sesión para consultar el panel'))
        return result

    def do_GET(self):
        if not self.valid_host():
            return
        path = unquote(urlsplit(self.path).path)
        try:
            if path in ASSETS:
                name, mime = ASSETS[path]
                self.respond(200, (STATIC/name).read_bytes(), mime)
                return
            session = self.session()
            if session is None:
                return
            if path == '/api/session':
                self.respond(200, dict(authenticated=True, csrf=session['csrf']))
            elif path == '/api/state':
                self.respond(200, self.server.service.state())
            elif path.startswith('/api/history/'):
                symbol = path.removeprefix('/api/history/')
                try:
                    self.respond(200, self.server.service.history(symbol))
                except KeyError:
                    self.respond(404, dict(error='Activo fuera del universo'))
            else:
                self.respond(404, dict(error='Ruta no disponible'))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.respond(500, dict(error='Respuesta no disponible; revisa estado de la fuente'))

    def body(self):
        if self.headers.get('Transfer-Encoding') or self.headers.get_content_type() != 'application/json':
            raise ValueError
        n = int(self.headers.get('Content-Length', '-1'))
        if not 0 <= n <= 16384:
            raise ValueError
        def reject(_):
            raise ValueError
        data = json.loads(self.rfile.read(n), parse_constant=reject)
        if not isinstance(data, dict):
            raise ValueError
        return data

    def do_POST(self):
        if not self.valid_host():
            return
        path = unquote(urlsplit(self.path).path)
        if path not in {'/api/session/login','/api/session/logout','/api/analysis/start','/api/analysis/pause'}:
            self.respond(404, dict(error='No existe un endpoint de órdenes o de ejecución'))
            return
        if self.headers.get('Origin') != self.server.origin:
            self.respond(403, dict(error='Origen no autorizado'))
            return
        try:
            data = self.body()
        except Exception:
            self.respond(400, dict(error='JSON de solicitud inválido'))
            return
        if path == '/api/session/login':
            try:
                token = self.server.auth.login(data.get('password'), self.client_address[0])
            except PermissionError:
                self.respond(429, dict(error='Demasiados intentos; espera un minuto'))
                return
            if token is None:
                self.respond(401, dict(error='Contraseña incorrecta'))
            else:
                self.respond(200, dict(authenticated=True, csrf=self.server.auth.get(token)['csrf']), cookie=self.session_cookie(token))
            return
        session = self.session()
        if session is None:
            return
        if not hmac.compare_digest(self.headers.get('X-CSRF-Token',''), session['csrf']):
            self.respond(403, dict(error='Solicitud sin token de sesión válido'))
            return
        if path == '/api/session/logout':
            self.server.auth.logout(self.token())
            self.respond(200, dict(authenticated=False), cookie=self.session_cookie(clear=True))
        else:
            if path.endswith('/start'):
                self.server.service.start()
            else:
                self.server.service.pause()
            self.respond(200, dict(refresh=self.server.service.state()['refresh'], entries_enabled=False))

    def reject_method(self):
        self.respond(405, dict(error='Método no permitido'))

    do_PUT = do_PATCH = do_DELETE = do_TRACE = do_OPTIONS = reject_method
