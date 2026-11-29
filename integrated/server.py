"""Authenticated local controls, CSRF/exact origin and durable idempotency."""
import hmac
import json
from pathlib import Path
from urllib.parse import unquote, urlsplit, parse_qs

from broker.alpaca_paper import PaperError
from dashboard.auth import Auth
from dashboard.server import DashboardServer, Handler

STATIC = Path(__file__).parent/'static'
NEURAL = Path(__file__).parent.parent/'neural_view/static'
DASHBOARD = Path(__file__).parent.parent/'dashboard/static'
# SHA256 of the server code set when this process imported it (see launcher.code_fingerprint).
# None means the server was not started through the launcher: never treated as current.
LOADED_CODE = None


class SessionAuth(Auth):
    def valid(self, token):
        with self.lock:
            self._expire()
            return token in self.sessions


class IntegratedHandler(Handler):
    def respond(self,status,data,content_type='application/json; charset=utf-8',cookie=None):
        payload=data if isinstance(data,bytes) else json.dumps(data,ensure_ascii=False,allow_nan=False).encode()
        embedded=urlsplit(self.path).path=='/neural/'
        self.send_response(status)
        headers={'Content-Type':content_type,'Content-Length':str(len(payload)),
            'Cache-Control':'no-store','Pragma':'no-cache','X-Content-Type-Options':'nosniff',
            'X-Frame-Options':'SAMEORIGIN' if embedded else 'DENY','Referrer-Policy':'no-referrer',
            'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-src 'self'; frame-ancestors "+("'self'" if embedded else "'none'")+"; base-uri 'none'; form-action 'self'"}
        for k,v in headers.items():self.send_header(k,v)
        if cookie:self.send_header('Set-Cookie',cookie)
        self.end_headers();self.wfile.write(payload)

    def session_cookie(self, token='', clear=False):
        value=super().session_cookie(token, clear).replace('paper_dashboard_session=', 'paper_integrated_session=', 1)
        if self.server.mobile_origin and self.headers.get('Origin')==self.server.mobile_origin and '; Secure' not in value:value+='; Secure'
        return value

    def token(self):
        # Reuse the hardened cookie parser, with a distinct cookie namespace.
        from http.cookies import SimpleCookie, CookieError
        raw = self.headers.get('Cookie','')
        if len(raw) > 4096:
            return ''
        try:
            c = SimpleCookie(); c.load(raw)
            return c['paper_integrated_session'].value if 'paper_integrated_session' in c else ''
        except CookieError:
            return ''

    def do_GET(self):
        if not self.valid_host():
            return
        path = unquote(urlsplit(self.path).path)
        try:
            if path=='/api/build':
                from .launcher import RELEASE
                self.respond(200,dict(application='candidata-paper',release=RELEASE,code=LOADED_CODE,origin=self.server.origin,mobile_origin=self.server.mobile_origin,simulation=bool(self.server.service.engine and self.server.service.engine.provider.synthetic)))
                return
            assets = {'/': ('index.html','text/html; charset=utf-8'),
                '/app.js': ('app.js','application/javascript; charset=utf-8'),
                '/mexc.js': ('mexc.js','application/javascript; charset=utf-8'),
                '/terminal.js': ('terminal.js','application/javascript; charset=utf-8'),
                '/okx.js': ('okx.js','application/javascript; charset=utf-8'),
                '/alerts.js': ('alerts.js','application/javascript; charset=utf-8'),
                '/viability.js': ('viability.js','application/javascript; charset=utf-8'),
                '/app.css': ('app.css','text/css; charset=utf-8')}
            if path in assets:
                name, mime = assets[path]
                self.respond(200, (STATIC/name).read_bytes(), mime)
                return
            if path == '/favicon.svg':
                self.respond(200, (DASHBOARD/'favicon.svg').read_bytes(), 'image/svg+xml')
                return
            if path.startswith('/neural/') and path.removeprefix('/neural/') in {'','app.js','app.css','neural.js','neural.css','favicon.svg'}:
                name = path.removeprefix('/neural/') or 'index.html'
                folder = NEURAL if (NEURAL/name).is_file() else DASHBOARD
                data = (folder/name).read_bytes()
                mime = 'text/html; charset=utf-8' if name.endswith('.html') else 'text/css; charset=utf-8' if name.endswith('.css') else 'image/svg+xml' if name.endswith('.svg') else 'application/javascript; charset=utf-8'
                if name == 'index.html':
                    for asset in ['app.js','app.css','neural.js','neural.css','favicon.svg']:
                        data = data.replace(('/'+asset).encode(), ('/neural/'+asset).encode())
                if name == 'app.js':
                    data = data.replace(b"'/api/", b"'/neural/api/")
                self.respond(200, data, mime)
                return
            session = self.session()
            if session is None:
                return
            if path in {'/api/session', '/neural/api/session'}:
                self.respond(200, dict(authenticated=True, csrf=session['csrf']))
            elif path == '/api/state':
                self.server.service.touch(self.token())
                self.respond(200, self.server.service.state())
            elif path == '/api/workspace':
                self.respond(200, self.server.service.workspace_state())
            elif path == '/api/mexc/state':
                if self.server.mexc is None:
                    self.respond(404, dict(error='Módulo MEXC no configurado en este servidor'))
                else:
                    self.respond(200, self.server.mexc.state())
            elif path in ('/api/mexc/chart', '/api/mexc/equity', '/api/mexc/inspect'):
                self.mexc_get(path)
            elif path == '/api/alerts/state':
                if self.server.alerts is None:
                    self.respond(404, dict(error='Alertas al teléfono no configuradas en este servidor'))
                else:
                    state = self.server.alerts.state()
                    state['cycle_errors'] = list(getattr(self.server.mexc, 'alert_errors', []) or [])
                    self.respond(200, state)
            elif path == '/api/viability':
                # Prospective PAPER tracking of the frozen viabilidad-v1 strategies (read-only, no orders).
                if self.server.viability is None:
                    self.respond(404, dict(error='Seguimiento de viabilidad no configurado en este servidor'))
                else:
                    self.respond(200, self.server.viability.state())
            elif path in ('/api/okx/state', '/api/okx/chart', '/api/okx/equity', '/api/okx/live', '/api/okx/portfolio', '/api/okx/reconcile'):
                self.okx_get(path)
            elif path == '/api/activity':
                try:
                    before=parse_qs(urlsplit(self.path).query).get('before',[None])[0]
                    if before is not None:before=int(before)
                    self.respond(200,self.server.service.audit.page(before))
                except (ValueError,PaperError):
                    self.respond(400,dict(error='Cursor de actividad inválido'))
            elif path == '/neural/api/state':
                s = self.server.service.state()
                result = s['observation'] or s['archive']
                if result is None:
                    self.respond(409, dict(error='Artefacto o captura no disponibles'))
                    return
                result['neural_explorer'] = s['neural_explorer']
                self.respond(200, result)
            elif path.startswith('/api/history/') or path.startswith('/neural/api/history/'):
                self.respond(200, self.server.service.history(path.rsplit('/',1)[1]))
            else:
                self.respond(404, dict(error='Ruta no disponible'))
        except KeyError:
            self.respond(404, dict(error='Activo fuera del universo'))
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception:
            self.respond(500, dict(error='Estado no disponible; operaciones de entrada apagadas ante fallo'))

    def mexc_get(self, path):
        """Read-only MEXC views (chart, valuation history, network inspection). They never change a book or start anything."""
        from mexc.rules import RuleError
        mexc = self.server.mexc
        if mexc is None:
            self.respond(404, dict(error='Módulo MEXC no configurado en este servidor'))
            return
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        try:
            if path == '/api/mexc/chart':
                self.respond(200, mexc.chart(query.get('market'), query.get('symbol'), query.get('range', '6h')))
            elif path == '/api/mexc/equity':
                self.respond(200, mexc.equity_series(min(720, max(1, int(query.get('hours', '24'))))))
            else:
                self.respond(200, mexc.inspect(query.get('market'), query.get('symbol')))
        except (RuleError, ValueError, KeyError) as error:
            self.respond(409, dict(ok=False, error=str(error)))

    def okx_get(self, path):
        """Read-only OKX DEMO views. Credentials are never part of any response."""
        okx = self.server.okx
        if okx is None:
            self.respond(404, dict(error='Módulo OKX DEMO no configurado en este servidor'))
            return
        query = {k: v[0] for k, v in parse_qs(urlsplit(self.path).query).items()}
        try:
            if path == '/api/okx/state':
                self.respond(200, json.loads(json.dumps(okx.state(), default=str)))
            elif path == '/api/okx/live':
                self.respond(200, json.loads(json.dumps(okx.live(), default=str)))       # memory only: never calls OKX
            elif path == '/api/okx/portfolio':
                self.respond(200, json.loads(json.dumps(okx.portfolio(), default=str)))
            elif path == '/api/okx/reconcile':      # GET-only contrast with OKX (orders/fills history, positions, balance)
                from okx.client import NetworkError, OkxError
                from okx.trader import TradeBlocked
                try:
                    self.respond(200, json.loads(json.dumps(okx.reconcile(), default=str)))
                except (OkxError, NetworkError, TradeBlocked, RuntimeError) as error:
                    self.respond(409, dict(ok=False, environment='okx-demo', error=f'No se pudo contrastar con OKX: {error}'))
            elif path == '/api/okx/chart':
                self.respond(200, json.loads(json.dumps(okx.chart(query.get('instId', ''), min(1440, max(30, int(query.get('minutes', '360'))))), default=str)))
            else:
                self.respond(200, okx.equity_series(min(720, max(1, int(query.get('hours', '24'))))))
        except (ValueError, KeyError) as error:
            self.respond(409, dict(ok=False, error=str(error)))

    def do_POST(self):
        if not self.valid_host():
            return
        path = unquote(urlsplit(self.path).path).replace('/neural/api/', '/api/', 1)
        if path in PHONE_POST:
            return self.phone_post(path)
        allowed = {'/api/session/login','/api/session/logout','/api/control','/api/legacy-spy','/api/learning','/api/alerts/control'} | MEXC_POST | OKX_POST
        if path not in allowed:
            self.respond(404, dict(error='Acción no disponible'))
            return
        origin=self.headers.get('Origin')
        if not origin or origin not in (self.server.origin,self.server.mobile_origin):
            self.respond(403, dict(error='Origen no autorizado'))
            return
        try:
            body = self.body()
        except Exception:
            self.respond(400, dict(error='JSON inválido'))
            return
        if path == '/api/session/login':
            try:
                token = self.server.auth.login(body.get('password'), self.client_address[0])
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
            self.respond(403, dict(error='CSRF de sesión inválido'))
            return
        if path == '/api/alerts/control':
            return self.alerts_post(body)
        if path in MEXC_POST:
            return self.mexc_post(path, body)
        if path in OKX_POST:
            return self.okx_post(path, body)
        try:
            if path == '/api/learning':
                self.respond(200,self.server.service.learning_action(body.get('action'),body.get('selection'),self.token(),body.get('id')))
            elif path == '/api/legacy-spy':
                from .legacy_spy import action
                self.respond(200,action(self.server.service,self.token(),body))
            elif path == '/api/session/logout':
                self.server.service.lost_session(self.token())
                self.server.auth.logout(self.token())
                self.respond(200, dict(authenticated=False), cookie=self.session_cookie(clear=True))
            else:
                result = self.server.service.control(body.get('action'), self.token(), body.get('id'))
                self.respond(200 if result['ok'] else 409, result)
        except PaperError as e:
            self.respond(409, dict(error=str(e)))
        except Exception:
            if self.server.service.engine:
                self.server.service.engine.entries = False
            self.respond(503, dict(error='No se pudo registrar el control de forma durable; entradas apagadas'))


    def mexc_post(self, path, body):
        """MEXC simulated controls. Isolated: errors here never disarm Alpaca entries."""
        from mexc.rules import RuleError
        mexc = self.server.mexc
        if mexc is None:
            self.respond(404, dict(error='Módulo MEXC no configurado en este servidor'))
            return
        try:
            market = body.get('market')
            if path == '/api/mexc/control':
                result = mexc.control(market, body.get('action'))
            elif path == '/api/mexc/order':
                result = dict(order=mexc.order(market, body.get('id'), body.get('order') or {}))
            elif path == '/api/mexc/cancel':
                result = dict(order=mexc.cancel(market, body.get('id')))
            elif path == '/api/mexc/config':
                result = mexc.save_config(body.get('config'))
            elif path == '/api/mexc/policy':
                result = mexc.select_policy(market, body.get('policy'), body.get('version'), body.get('confirm_experimental'),
                                            body.get('follow_latest') is True)
            elif path == '/api/mexc/settings':
                result = mexc.save_settings(body.get('settings'))
            elif path == '/api/mexc/learning':
                result = mexc.learning_action(body.get('action'))
            elif path == '/api/mexc/prepare-shutdown':
                result = dict(receipt=mexc.prepare_shutdown())
            else:
                result = mexc.protection(market, body.get('symbol'), body.get('side'), body.get('stop'), body.get('take'))
            self.respond(200, dict(ok=True, simulated=True, **({'state': result} if 'markets' in result else result)))
        except (RuleError, ValueError, TypeError, KeyError) as error:
            self.respond(409, dict(ok=False, simulated=True, error=str(error)))
        except Exception:
            self.respond(500, dict(ok=False, simulated=True, error='Fallo interno MEXC; Alpaca no se ve afectada'))


    def okx_post(self, path, body):
        """OKX DEMO controls. Isolated from Alpaca and MEXC. The credential body is never echoed or logged."""
        from okx.client import NetworkError, OkxError
        from okx.credentials import CredentialError
        from okx.profile import ProfileError
        from okx.trader import TradeBlocked
        okx = self.server.okx
        if okx is None:
            self.respond(404, dict(error='Módulo OKX DEMO no configurado en este servidor'))
            return
        try:
            if path == '/api/okx/credentials':
                if body.get('action') == 'delete':
                    result = dict(credentials=okx.delete_credentials())
                else:
                    result = dict(credentials=okx.save_credentials(body.get('api_key'), body.get('secret'), body.get('passphrase')))
                body.clear()
            elif path == '/api/okx/check':
                result = dict(check=okx.run_check())
            elif path == '/api/okx/control':
                result = dict(state=okx.control_action(body.get('action'), body.get('confirm') is True))
            elif path == '/api/okx/universe':
                result = dict(state=okx.save_universe(body.get('universe')))
            else:
                result = dict(state=okx.save_profile(body.get('profile')))
            self.respond(200, json.loads(json.dumps(dict(ok=True, environment='okx-demo', **result), default=str)))
        except (CredentialError, ProfileError, TradeBlocked, OkxError, NetworkError, ValueError, TypeError, KeyError) as error:
            body.clear()
            self.respond(409, dict(ok=False, environment='okx-demo', error=str(error)))
        except Exception:
            body.clear()
            self.respond(500, dict(ok=False, environment='okx-demo', error='Fallo interno OKX DEMO; MEXC y Alpaca no se ven afectadas'))


    def phone_post(self, path):
        """Routes used ONLY by the Android app through the USB tunnel (adb reverse to 127.0.0.1).
        No dashboard session: pairing needs the one-time code shown in the authenticated dashboard; receipts
        need an HMAC with the device key. Requests carrying an Origin header (browsers) are refused, so a web
        page cannot drive them; the Host check of valid_host() already ran."""
        from alerts.service import AlertError
        alerts = self.server.alerts
        if alerts is None:
            self.respond(404, dict(error='Alertas no configuradas'))
            return
        if self.headers.get('Origin') is not None or not str(self.client_address[0]).startswith('127.'):
            self.respond(403, dict(error='Solo la app del teléfono por el túnel USB'))
            return
        try:
            body = self.body()
        except Exception:
            self.respond(400, dict(error='JSON inválido'))
            return
        try:
            if path == '/api/mobile/pair/start':
                result = alerts.pair_start(body)
            elif path == '/api/mobile/pair/finish':
                result = alerts.pair_finish(body)
            elif path == '/api/mobile/token':
                result = alerts.renew_token(body)
            else:
                result = alerts.ack(body)
            self.respond(200, dict(ok=True, **result))
        except AlertError as error:
            self.respond(409, dict(ok=False, error=str(error)))
        except Exception:
            self.respond(500, dict(ok=False, error='Fallo interno de alertas; la simulación no se ve afectada'))
        finally:
            body.clear()

    def alerts_post(self, body):
        """Dashboard controls of phone alerts (session + CSRF + exact origin already checked)."""
        from alerts.service import AlertError
        alerts = self.server.alerts
        if alerts is None:
            self.respond(404, dict(error='Alertas no configuradas'))
            return
        action = body.get('action')
        try:
            if action == 'settings':
                result = dict(state=alerts.update_settings(body.get('settings')))
            elif action == 'firebase_client':
                result = dict(state=alerts.save_firebase_client(body.get('json')))
            elif action == 'server_credential':
                result = dict(state=alerts.save_account(body.get('json')))
            elif action == 'delete_server_credential':
                result = dict(state=alerts.delete_account())
            elif action == 'pair_open':
                usb = None
                try:
                    from alerts import usb as usb_mod
                    usb = usb_mod.reverse()
                except (ValueError, OSError, __import__('subprocess').SubprocessError) as error:
                    usb = dict(error=str(error))
                result = dict(pairing=alerts.open_pairing(), usb=usb, state=alerts.state())
            elif action == 'usb':
                from alerts import usb as usb_mod
                result = dict(usb=usb_mod.reverse(), state=alerts.state())
            elif action == 'pair_cancel':
                result = dict(state=alerts.cancel_pairing())
            elif action == 'revoke':
                result = dict(state=alerts.revoke(body.get('device_id')))
            elif action == 'test':
                result = dict(state=alerts.send_test())
            elif action in ('remote_settings', 'remote_provision', 'remote_revoke', 'remote_check'):
                # Remote, read-only dashboard of the phone (alerts.remote). Explicit owner buttons only.
                from alerts.remote import RemoteError
                remote = alerts.remote
                if remote is None:
                    raise AlertError('El dashboard remoto no está disponible en este servidor')
                try:
                    if action == 'remote_settings':
                        remote.update(body.get('settings'))
                    elif action == 'remote_provision':
                        remote.provision(str(body.get('device_id', '')))
                    elif action == 'remote_revoke':
                        remote.revoke(str(body.get('device_id', '')))
                    else:
                        remote.publish_once()
                        remote.lookup()
                except RemoteError as error:
                    raise AlertError(str(error)) from None
                result = dict(state=alerts.state())
            else:
                raise AlertError('Acción de alertas no disponible')
            self.respond(200, dict(ok=True, **result))
        except (AlertError, ValueError, OSError) as error:
            self.respond(409, dict(ok=False, error=str(error)))
        except Exception:
            self.respond(500, dict(ok=False, error='Fallo interno de alertas; la simulación no se ve afectada'))
        finally:
            body.clear()


PHONE_POST = {'/api/mobile/pair/start', '/api/mobile/pair/finish', '/api/mobile/ack', '/api/mobile/token'}


OKX_POST = {'/api/okx/credentials', '/api/okx/check', '/api/okx/control', '/api/okx/profile', '/api/okx/universe'}


MEXC_POST = {'/api/mexc/control', '/api/mexc/order', '/api/mexc/cancel', '/api/mexc/protection', '/api/mexc/config',
             '/api/mexc/policy', '/api/mexc/settings', '/api/mexc/learning', '/api/mexc/prepare-shutdown'}


class IntegratedServer(DashboardServer):
    def __init__(self, port, service, auth, origin=None):
        super().__init__(port, service, auth, origin)
        self.mexc=None
        self.okx=None
        self.alerts=None
        self.viability=None
        self.mobile_origin=None
        self.RequestHandlerClass = IntegratedHandler
        service.auth_valid = auth.valid
