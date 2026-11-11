"""Reuse authentication, sessions, exact-origin/CSRF, CSP and loopback HTTPS preparation."""
import hmac
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from urllib.parse import unquote, urlsplit

from dashboard.server import DashboardServer, Handler

STATIC = Path(__file__).parent/'static'
ASSETS = {'/':('index.html','text/html; charset=utf-8'), '/app.js':('app.js','application/javascript; charset=utf-8'),
    '/neural.js':('neural.js','application/javascript; charset=utf-8'), '/neural.css':('neural.css','text/css; charset=utf-8')}


class ConsultationHandler(Handler):
    def token(self):
        raw = self.headers.get('Cookie', '')
        if len(raw)>4096:
            return ''
        cookie = SimpleCookie()
        try:
            cookie.load(raw)
            return cookie['paper_neural_consultation_session'].value if 'paper_neural_consultation_session' in cookie else ''
        except CookieError:
            return ''

    def session_cookie(self, token='', clear=False):
        return super().session_cookie(token, clear).replace('paper_dashboard_session=', 'paper_neural_consultation_session=', 1)

    def do_GET(self):
        path = unquote(urlsplit(self.path).path)
        if path in ASSETS:
            if not self.valid_host():
                return
            name, mime = ASSETS[path]
            self.respond(200, (STATIC/name).read_bytes(), mime)
            return
        super().do_GET()

    def do_POST(self):
        if unquote(urlsplit(self.path).path) in {'/api/analysis/start','/api/analysis/pause'}:
            if not self.valid_host():
                return
            if self.headers.get('Origin') != self.server.origin:
                self.respond(403, dict(error='Origen no autorizado'))
                return
            session = self.session()
            if session is None:
                return
            if not hmac.compare_digest(self.headers.get('X-CSRF-Token',''), session['csrf']):
                self.respond(403, dict(error='Solicitud sin token de sesión válido'))
                return
            self.respond(409, dict(error='Modo de consulta inmutable: no existe trabajador de mercado.'))
            return
        super().do_POST()


class ConsultationServer(DashboardServer):
    def __init__(self, port, service, auth, origin=None):
        super().__init__(port, service, auth, origin)
        self.RequestHandlerClass = ConsultationHandler
