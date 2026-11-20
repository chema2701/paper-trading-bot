"""OKX DEMO service: connection, requirement check, 24/7 observation, owner-started demo trading, learning.

Flow shown in the dashboard (Mercado → Cuenta externa OKX DEMO):
  1. Configurar conexión demo   (API key created in Demo Trading; stored encrypted with DPAPI)
  2. Comprobar conexión y requisitos  (demo auth, permissions, account mode, balance, instruments, fees, WebSockets)
  3. Iniciar observación        (public tickers + private orders/positions/account streams, 1m bars, data collection)
  4. Iniciar operaciones demo   (only on the owner's click; never resumed automatically after a restart)

Independent from the MEXC local simulation: own thread, lock, journal, data, models and credentials. Nothing is copied
between them. A failed connection never falls back to production, to the local simulator or to invented fills.
"""
import json
import os
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from mexc import learning as learning_mod
from mexc import policy as rules

from . import LABEL, instruments as ins, profile as profile_mod
from .client import DEMO_WS, WRONG_ENVIRONMENT, DemoClient, NetworkError, OkxError
from .credentials import CredentialError, CredentialStore
from .journal import OPEN_STATUSES, Journal, utc
from .market import MarketData, market_of
from .trader import Trader, TradeBlocked
from .ws import Stream, WebSocket

D = Decimal
POLICY = 'okx-rules-v1'
POLICY_TEXT = ('Reglas experimentales okx-rules-v1: misma lógica que mexc-rules-v1 (EMA20/EMA50, retorno 15 m, spread, rango, '
               'enfriamiento) aplicada a velas y cotizaciones de OKX. No es un modelo validado en OKX.')
LOOP_SECONDS = 2
RECONCILE_SECONDS = 10
QUOTE_MAX_AGE = 10            # seconds: older quotes block new entries and local exits
CHECK_VALID_HOURS = 24
KIND = 'okx-demo-mlpcal'
CLOSED_COMPUTER = ('Si cierras la computadora o se detiene este programa: las posiciones abiertas siguen en tu cuenta OKX DEMO. '
                   'El stop y el objetivo que OKX confirmó como «nativos» siguen activos en los servidores de OKX. Lo que depende '
                   'de este programa se detiene: nuevas entradas, salidas por tiempo o por reversión, y la protección «local» '
                   '(si alguna posición la tiene). Al volver a abrir, el bot primero reconcilia órdenes, ejecuciones y posiciones '
                   'con OKX y gestiona las posiciones abiertas; no abre nuevas entradas hasta que pulses «Iniciar operaciones demo».')


def _utc():
    return datetime.now(timezone.utc)


def _plain(value):
    """Decimal without exponent or trailing zeros (8 decimals max)."""
    return format(value.quantize(D('0.00000001')).normalize(), 'f')


def _iso(ms):
    return datetime.fromtimestamp(int(ms) / 1000, timezone.utc).isoformat() if ms else None


class OkxDemoService:
    def __init__(self, root, clock=_utc, runtime_dir=None, data_dir=None, profile_path=None, mexc_profile_path=None, client=None,
                 store=None, ws_factory=WebSocket, start_streams=True, learning_spawn=True, autostart_thread=True):
        root = Path(root)
        self.root, self.clock = root, clock
        self.runtime = Path(runtime_dir or root / 'runtime/okx-demo')
        self.data_dir = Path(data_dir or root / 'observation-data/okx-demo')
        self.profile_path = Path(profile_path or root / 'config/okx-demo.local.json')
        self.mexc_profile_path = Path(mexc_profile_path or root / 'config/mexc-sim.local.json')
        self.lock = threading.RLock()
        self.store = store or CredentialStore(self.runtime)
        self.client = client or DemoClient(self._creds)
        self.journal = Journal(self.runtime / 'journal.sqlite3')
        self.trader = Trader(self.client, self.journal)
        self.market = MarketData(self.client, self.data_dir, clock)
        self.control_path = self.runtime / 'control.json'
        self.check_path = self.runtime / 'check.json'
        self.control = self._read(self.control_path, dict(observing=False, hold=False, hold_reason=None))
        self.trading = False                          # never restored from disk: the owner clicks "Iniciar operaciones demo"
        self.interrupted = self.control.get('trading_session_at')   # a session that was active when the process stopped
        self.check = self._read(self.check_path, None)
        self.profile = profile_mod.load(self.profile_path, self.mexc_profile_path)
        self.decisions = {}
        self.errors = []
        self.events = []
        self.balance = None
        self.okx_positions = []
        self.system_status = dict(ongoing=[], checked_at=None)
        self.stamps = {}
        self.ws_factory, self.start_streams = ws_factory, start_streams
        self.streams = {}
        self.thread = None
        self.stop_event = threading.Event()
        self.autostart_thread = autostart_thread
        self.last_entry_bar = {}
        settings = learning_mod.merge_settings(self._read(self.runtime / 'learning-settings.json', None))
        self.learning = learning_mod.LearningManager(self.runtime / 'learning', self.data_dir, self.runtime / 'models', clock,
                                                     settings=settings, spawn=learning_spawn, client=None)
        self.learning.command = [sys.executable, '-B', '-X', 'utf8', '-m', 'okx.train']
        self.learning.gate = lambda: self.control.get('observing', False)
        self.learning.incumbent_getter = lambda market: self.learning.published(market)

    # ---- small helpers --------------------------------------------------------------------------------
    def _creds(self):
        try:
            return self.store.get()
        except (CredentialError, ValueError, OSError):
            return None

    @staticmethod
    def _read(path, default):
        try:
            return json.loads(Path(path).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return default

    def _write(self, path, data):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, indent=1, default=str), encoding='utf-8')
        os.replace(tmp, path)

    def _save_control(self):
        self._write(self.control_path, self.control)

    def _due(self, key, seconds):
        now = time.monotonic()
        if now - self.stamps.get(key, -1e9) >= seconds:
            self.stamps[key] = now
            return True
        return False

    def _note(self, text):
        self.events = ([dict(at=self.clock().isoformat(), text=text)] + self.events)[:40]

    @property
    def valid(self):
        return self.profile.get('valid')

    def check_ok(self):
        if not self.check or not self.check.get('passed'):
            return False
        try:
            at = datetime.fromisoformat(self.check['at'])
        except (KeyError, ValueError):
            return False
        return self.clock() - at <= timedelta(hours=CHECK_VALID_HOURS) and self.check.get('fingerprint') == self.store.status().get('fingerprint')

    # ---- credentials -------------------------------------------------------------------------------------
    def save_credentials(self, api_key, secret, passphrase):
        with self.lock:
            if self.trading:
                raise TradeBlocked('Pausa las operaciones demo antes de cambiar la clave')
            if self.journal.positions():
                raise TradeBlocked('Hay posiciones del bot abiertas en OKX DEMO: ciérralas antes de cambiar de clave/cuenta')
            status = self.store.save(api_key, secret, passphrase)
            self.check = None
            self._write(self.check_path, None)
            self.journal.log('credentials_saved', fingerprint=status.get('fingerprint'))
            self._restart_private()
            return status

    def delete_credentials(self):
        with self.lock:
            if self.trading or self.journal.positions():
                raise TradeBlocked('No se borra la clave mientras haya operaciones activas o posiciones del bot abiertas')
            self.store.delete()
            self.check = None
            self._write(self.check_path, None)
            self.journal.log('credentials_deleted')
            self._restart_private()
            return self.store.status()

    # ---- requirement check -------------------------------------------------------------------------------
    def run_check(self):
        steps = []

        def step(name, ok, detail, required=True):
            steps.append(dict(name=name, ok=bool(ok), detail=detail, required=required))
            return ok

        creds = self.store.status()
        if not step('Clave DEMO guardada y cifrada', creds.get('configured'), 'Guardada con DPAPI de Windows' if creds.get('configured')
                    else (creds.get('error') or 'Falta configurar la clave creada en Demo Trading')):
            return self._finish_check(steps)
        try:
            offset = self.client.sync_time()
            step('Reloj sincronizado con OKX', abs(offset) < 25, f'Diferencia {offset:+.2f} s (OKX rechaza más de 30 s)')
        except (OkxError, NetworkError) as error:
            step('Conexión REST con OKX (openapi.okx.com)', False, f'Sin conexión: {error}')
            return self._finish_check(steps)
        try:
            status = self.client.get('/api/v5/system/status')
            ongoing = [s for s in status if s.get('state') == 'ongoing']
            self.system_status = dict(ongoing=ongoing, checked_at=self.clock().isoformat())
            step('Estado del sistema OKX', True, 'Mantenimiento en curso: ' + '; '.join(s.get('title', '') for s in ongoing) if ongoing
                 else 'Sin mantenimiento en curso', required=False)
        except (OkxError, NetworkError) as error:
            step('Estado del sistema OKX', False, str(error), required=False)
        try:
            account = self.trader.load_account()
        except OkxError as error:
            hint = (' — la clave no corresponde a Demo Trading (créala en Trade → Demo Trading → Personal Center → Demo Trading API)'
                    if error.code in WRONG_ENVIRONMENT else '')
            step('Autenticación en OKX DEMO', False, f'{error.code}: {error.message}{hint}')
            return self._finish_check(steps)
        except NetworkError as error:
            step('Autenticación en OKX DEMO', False, f'Sin respuesta: {error}')
            return self._finish_check(steps)
        step('Autenticación en OKX DEMO', True, 'Clave aceptada por OKX con la cabecera x-simulated-trading: 1')
        perm = str(account.get('perm', ''))
        step('Permiso de trading', 'trade' in perm, f'Permisos de la clave: {perm or "—"}')
        if 'withdraw' in perm:
            step('Permiso de retiro', False, 'La clave tiene permiso de retiro: no hace falta; crea una con Leer + Operar', required=False)
        level = str(account.get('acctLv'))
        names = {'1': 'Spot', '2': 'Futuros', '3': 'Margen multimoneda', '4': 'Margen de cartera'}
        step('Modo de cuenta', level in ('1', '2', '3'), f'{names.get(level, level)}' + (
            ' — perpetuos NO disponibles: cambia a modo Futuros en la web de OKX (Demo) para operarlos' if level == '1' else
            ' — no compatible con esta integración (margen aislado)' if level == '4' else ' — spot y perpetuos disponibles'))
        step('Modo de posición', True, 'Largo/corto' if account.get('posMode') == 'long_short_mode' else 'Neto', required=False)
        try:
            self._refresh_balance()
            usdt = self._usdt()
            budget = self.valid['per_entry_usd'] if self.valid else D(10)
            step('Saldo USDT en la cuenta demo', usdt['avail'] >= budget,
                 f'Disponible {usdt["avail"]:.2f} USDT · patrimonio total {self.balance.get("totalEq", "—")} USD (dato de OKX)')
        except (OkxError, NetworkError) as error:
            step('Saldo de la cuenta demo', False, str(error))
        try:
            found = self.trader.load_instruments()
            spot = sum(1 for i in found.values() if i.inst_type == 'SPOT' and i.tradable)
            swap = sum(1 for i in found.values() if i.inst_type == 'SWAP' and i.tradable)
            step('Instrumentos disponibles en demo', spot + swap > 0, f'{spot} spot /USDT y {swap} perpetuos USDT en estado live')
        except (OkxError, NetworkError) as error:
            step('Instrumentos disponibles en demo', False, str(error))
        fees = self.trader.load_fees()
        step('Comisiones de la cuenta', True, ' · '.join(f'{k}: {v[0] * 100:.3f} % ({v[1]})' for k, v in fees.items()), required=False)
        step('Perfil de riesgo OKX', self.valid is not None, self.profile.get('error') or
             f'{self.valid["per_entry_usd"]} USDT por entrada (nominal + comisión), máx. {self.valid["max_open_positions"]} posiciones, '
             f'stop {self.valid["stop_loss_pct"] * 100:.2f} %, objetivo {self.valid["take_profit_pct"] * 100:.2f} %, apalancamiento {self.valid["swap"]["leverage"]}x')
        for kind, label in (('public', 'WebSocket público (cotizaciones)'), ('private', 'WebSocket privado (órdenes, posiciones, cuenta)')):
            try:
                ws = self.ws_factory(DEMO_WS[kind])
                try:
                    if kind == 'private':
                        probe = Stream('probe', DEMO_WS[kind], lambda *a: None, self._creds, time.time, self.ws_factory)
                        probe._login(ws)
                        step(label, True, 'Conectado e identificado en wspap.okx.com (demo)')
                    else:
                        step(label, True, 'Conectado a wspap.okx.com (demo)')
                finally:
                    ws.close()
            except Exception as error:      # noqa: BLE001 - reported, not raised
                step(label, False, f'{type(error).__name__}: {error}', required=kind == 'private')
        return self._finish_check(steps)

    def _finish_check(self, steps):
        passed = all(s['ok'] for s in steps if s['required']) and len(steps) > 3
        self.check = dict(at=self.clock().isoformat(), passed=passed, steps=steps, fingerprint=self.store.status().get('fingerprint'))
        self._write(self.check_path, self.check)
        self.journal.log('check', passed=passed, failed=[s['name'] for s in steps if not s['ok']])
        return self.check

    # ---- controls ---------------------------------------------------------------------------------------
    def control_action(self, action, confirm=False):
        with self.lock:
            if action == 'observe_start':
                if not self.check_ok():
                    raise TradeBlocked('Primero completa «Comprobar conexión y requisitos» (vigencia 24 h, misma clave)')
                self.control.update(observing=True, observing_since=self.clock().isoformat())
                self._save_control()
                self._start_streams()
                self._note('Observación iniciada')
            elif action == 'observe_stop':
                if self.trading:
                    raise TradeBlocked('Pausa las operaciones demo antes de detener la observación')
                if self.journal.positions() and confirm is not True:
                    raise TradeBlocked('Hay posiciones del bot abiertas: sin observación solo las protege el stop/objetivo nativo de OKX. '
                                       'Confirma para detener igualmente.')
                self.control.update(observing=False)
                self._save_control()
                self._stop_streams()
                self._note('Observación detenida')
            elif action == 'trade_start':
                if confirm is not True:
                    raise TradeBlocked('Confirma el inicio de operaciones en la cuenta OKX DEMO')
                blockers = self.blockers()
                if blockers:
                    raise TradeBlocked('No se puede iniciar: ' + '; '.join(blockers))
                self.trading = True
                self.interrupted = None
                self.control.update(hold=False, hold_reason=None, trading_session_at=self.clock().isoformat())
                self._save_control()
                self.journal.log('trading_started', policy=POLICY, profile={k: str(v) for k, v in self.valid.items()})
                self._note('Operaciones demo iniciadas por el propietario')
            elif action in ('trade_pause', 'stop'):
                self.trading = False
                self.control.update(hold=True, hold_reason='Pausa manual del propietario', trading_session_at=None)
                self._save_control()
                self.journal.log('trading_paused', action=action)
                self._note('Operaciones demo en pausa: sin nuevas entradas; las posiciones abiertas se siguen gestionando')
            elif action == 'close_all':
                if confirm is not True:
                    raise TradeBlocked('Confirma el cierre de todas las posiciones del bot en OKX DEMO')
                self.trading = False
                self.control.update(hold=True, hold_reason='Cierre manual de posiciones', trading_session_at=None)
                self._save_control()
                for position in self.journal.positions(('open',)):
                    self._close(position, 'Cierre manual solicitado por el propietario')
            else:
                raise TradeBlocked('Acción desconocida')
            return self.state()

    def blockers(self):
        out = []
        if not self.store.status().get('configured'):
            out.append('falta la clave DEMO')
        if not self.check_ok():
            out.append('comprobación de conexión pendiente o caducada')
        if not self.control.get('observing'):
            out.append('la observación no está iniciada')
        if self.valid is None:
            out.append(self.profile.get('error') or 'perfil OKX inválido')
        if self.system_status.get('ongoing'):
            out.append('mantenimiento de OKX en curso')
        if not self.trader.instruments:
            out.append('instrumentos aún no cargados')
        return out

    def save_profile(self, raw):
        with self.lock:
            if self.trading:
                raise TradeBlocked('Pausa las operaciones demo antes de cambiar el perfil')
            profile_mod.validate(raw)
            profile_mod.save(self.profile_path, raw)
            self.profile = profile_mod.load(self.profile_path, self.mexc_profile_path)
            self.journal.log('profile_saved', profile=raw)
            return self.state()

    # ---- streams ---------------------------------------------------------------------------------------
    def _on_private(self, name, msg):
        channel = msg.get('arg', {}).get('channel')
        rows = msg.get('data') or []
        if channel == 'orders':
            for row in rows:
                self.journal.apply_okx_order(row)
                if row.get('tradeId'):
                    self.journal.add_fill(dict(instId=row['instId'], tradeId=row['tradeId'], clOrdId=row.get('clOrdId'), ordId=row.get('ordId'),
                                               side=row.get('side'), posSide=row.get('posSide'), fillPx=row.get('fillPx'),
                                               fillSz=row.get('fillSz'), fee=row.get('fillFee'), feeCcy=row.get('fillFeeCcy'),
                                               fillPnl=row.get('fillPnl'), execType=row.get('execType'), ts=row.get('fillTime')), 'ws:orders')
            self.stamps.pop('reconcile', None)                  # refresh positions on the next loop
        elif channel == 'positions':
            self.okx_positions = [r for r in rows if r.get('pos') not in (None, '', '0')] if msg.get('eventType') == 'snapshot' else \
                self._merge_positions(rows)
        elif channel == 'account' and rows:
            self.balance = rows[0]

    def _merge_positions(self, rows):
        current = {p.get('posId'): p for p in self.okx_positions}
        for row in rows:
            if row.get('pos') in (None, '', '0'):
                current.pop(row.get('posId'), None)
            else:
                current[row.get('posId')] = row
        return list(current.values())

    def _start_streams(self):
        if not self.start_streams:
            return
        if 'public' not in self.streams:
            self.streams['public'] = Stream('public', DEMO_WS['public'], self.market.on_ws, None, time.time, self.ws_factory)
        if 'private' not in self.streams and self._creds():
            self.streams['private'] = Stream('private', DEMO_WS['private'], self._on_private, self._creds, time.time, self.ws_factory)
            self.streams['private'].set_args([dict(channel='orders', instType='ANY'), dict(channel='positions', instType='SWAP'),
                                              dict(channel='account', ccy='USDT')])
        self._update_tickers()
        for stream in self.streams.values():
            stream.start()

    def _stop_streams(self):
        for stream in self.streams.values():
            stream.stop()
        self.streams = {}

    def _restart_private(self):
        stream = self.streams.pop('private', None)
        if stream:
            stream.stop()
        if self.control.get('observing') and self.check_ok():
            self._start_streams()

    def _watched(self):
        held = [p['inst_id'] for p in self.journal.positions()]
        return list(dict.fromkeys(self.market.observed() + held))

    def _update_tickers(self):
        stream = self.streams.get('public')
        if stream is not None:
            stream.set_args([dict(channel='tickers', instId=i) for i in self._watched()])

    # ---- lifecycle -------------------------------------------------------------------------------------------
    def start_worker(self):
        if self.autostart_thread and self.thread is None:
            self.thread = threading.Thread(target=self._loop, name='okx-demo', daemon=True)
            self.thread.start()
            self.learning.start(self._observed_by_market)
            if self.control.get('observing') and self._creds():
                self._start_streams()     # observation (and position management) resumes; entries need the owner's click

    def _observed_by_market(self):
        uni = self.market.universe
        return dict(spot=list(uni.get('spot') or []), futures=list(uni.get('swap') or []))

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(15)
        self._stop_streams()
        self.learning.close()
        self.journal.close()

    def _loop(self):
        while not self.stop_event.wait(LOOP_SECONDS):
            if self.control.get('observing') and self._creds():
                try:
                    self.tick()
                except Exception as error:      # noqa: BLE001 - shown in the dashboard, never raised into other services
                    self.errors = [f'Ciclo OKX DEMO: {type(error).__name__}: {error}']

    # ---- main cycle -----------------------------------------------------------------------------------------
    def tick(self):
        with self.lock:
            errors = []
            now = self.clock()
            valid = self.valid
            if not self.trader.account or self._due('account', 3600):
                try:
                    self.trader.load_account()
                    self.client.sync_time()
                except (OkxError, NetworkError) as error:
                    errors.append(f'Cuenta: {error}')
            if not self.trader.instruments or self._due('instruments', 1800):
                try:
                    self.trader.load_instruments()
                    self.trader.load_fees()
                except (OkxError, NetworkError) as error:
                    errors.append(f'Instrumentos/comisiones: {error}')
            if valid and self.trader.instruments and (not self.market.universe['refreshed_at'] or
                                                      self._due('universe', 60 * valid['universe']['refresh_minutes'])):
                try:
                    settings = dict(spot=valid['universe']['spot'] if valid['spot']['enabled'] else 0,
                                    swap=valid['universe']['swap'] if valid['swap']['enabled'] and self.trader.swap_allowed else 0)
                    self.market.refresh_universe(self.trader.instruments, settings, pinned=[p['inst_id'] for p in self.journal.positions()])
                    self._update_tickers()
                except (OkxError, NetworkError) as error:
                    self.market.universe['error'] = str(error)
                    errors.append(f'Universo: {error}')
            if self._due('status', 300):
                try:
                    status = self.client.get('/api/v5/system/status')
                    self.system_status = dict(ongoing=[s for s in status if s.get('state') == 'ongoing'], checked_at=now.isoformat())
                except (OkxError, NetworkError) as error:
                    errors.append(f'Estado del sistema: {error}')
            if self._due('reconcile', RECONCILE_SECONDS):
                try:
                    self.trader.reconcile_orders()
                    self.trader.sync_fills()
                    self.trader.refresh_positions()
                    self._refresh_balance()
                    self.okx_positions = [p for p in self.client.get('/api/v5/account/positions', dict(instType='SWAP'))
                                          if p.get('pos') not in (None, '', '0')]
                except (OkxError, NetworkError) as error:
                    errors.append(f'Conciliación: {error}')
            self._fallback_quotes(errors)
            if now.second >= 3 and self._due('bars', 55):
                self.market.poll_bars(self._watched())
                errors += self.market.errors
            if self._due('funding', 1800):
                self.market.funding([i for i in self._watched() if i.endswith('-SWAP')])
            if self._due('backfill', 60) and self.learning.settings.get('enabled'):
                self.market.backfill(self.market.universe.get('swap') or [], int(self.learning.settings['history_days']),
                                     int(self.learning.settings['backfill_requests_per_cycle']))
            if self._due('equity', 60) and self.balance:
                usdt = self._usdt()
                self.journal.sample_equity(self.balance.get('totalEq'), usdt['eq'], usdt['avail'], usdt['upl'])
            if valid:
                self._manage(now, valid)
                if self.trading:
                    self._entries(now, valid)
            self.errors = errors + self.trader.errors[-5:]
            self.trader.errors = []

    def _fallback_quotes(self, errors):
        """REST tickers when the WebSocket quote is missing or stale (never invented)."""
        stale = [i for i in self._watched() if (self.market.quote_age(i) or 1e9) > QUOTE_MAX_AGE]
        if not stale or not self._due('rest_quotes', 5):
            return
        for inst_id in stale[:20]:
            try:
                rows = self.client.get('/api/v5/market/ticker', dict(instId=inst_id))
                if rows:
                    self.market._quote_from_ticker(rows[0], 'rest')
            except (OkxError, NetworkError) as error:
                errors.append(f'Cotización {inst_id}: {error}')

    def _refresh_balance(self):
        rows = self.client.get('/api/v5/account/balance')
        self.balance = rows[0] if rows else {}

    def _usdt(self):
        for d in (self.balance or {}).get('details') or []:
            if d.get('ccy') == 'USDT':
                return dict(eq=D(d.get('eq') or '0'), avail=D(d.get('availBal') or d.get('availEq') or '0'), upl=D(d.get('upl') or '0'))
        return dict(eq=D(0), avail=D(0), upl=D(0))

    # ---- positions management (exits) -----------------------------------------------------------------------
    def _close(self, position, reason):
        inst = self.trader.instruments.get(position['inst_id'])
        quote = self.market.quotes.get(position['inst_id'])
        if inst is None or quote is None or (self.market.quote_age(position['inst_id']) or 1e9) > QUOTE_MAX_AGE:
            self.decisions[position['inst_id']] = dict(decision='esperar_salida', at=self.clock().isoformat(),
                                                        reasons=[f'{reason}: sin cotización reciente; la protección nativa sigue en OKX'])
            return None
        try:
            return self.trader.close(position, inst, quote, reason)
        except (OkxError, NetworkError) as error:
            self.errors.append(f'Salida {position["inst_id"]}: {error}')
            return None

    def _manage(self, now, valid):
        for position in self.journal.positions(('open',)):
            inst_id = position['inst_id']
            pending = [i for i in self.journal.intents(OPEN_STATUSES) if i['position_id'] == position['position_id']]
            if pending:
                continue
            quote = self.market.quotes.get(inst_id)
            age = self.market.quote_age(inst_id)
            reason = None
            if quote is not None and age is not None and age <= QUOTE_MAX_AGE and position['protection'] != 'nativa':
                price = quote['bid'] if position['direction'] == 'long' else quote['ask']
                stop, take = D(position['stop_px']), D(position['take_px'])
                if (position['direction'] == 'long' and price <= stop) or (position['direction'] == 'short' and price >= stop):
                    reason = f'Stop local alcanzado ({price} vs {stop})'
                elif (position['direction'] == 'long' and price >= take) or (position['direction'] == 'short' and price <= take):
                    reason = f'Objetivo local alcanzado ({price} vs {take})'
            if reason is None:
                opened = datetime.fromisoformat(position['opened_at'])
                kind = rules.exit_reason(position['direction'], opened, self.market.bars(inst_id), now, valid['max_hold_minutes'])
                if kind == 'time':
                    reason = f'Tiempo máximo de {valid["max_hold_minutes"]} min'
                elif kind == 'reversal':
                    reason = 'Reversión de tendencia (okx-rules-v1)'
            if reason:
                self._close(position, reason)

    # ---- entries -------------------------------------------------------------------------------------------
    def _today_realized(self, now):
        start = now.replace(hour=0, minute=0, second=0, microsecond=0).isoformat()
        total = D(0)
        for position in self.journal.positions(('closed',)):
            if (position['closed_at'] or '') >= start:
                total += self.position_view(position)['realized']
        return total

    def _entries(self, now, valid):
        if self.system_status.get('ongoing'):
            self.decisions['_session'] = dict(decision='esperar', reasons=['Mantenimiento de OKX en curso'], at=now.isoformat())
            return
        open_positions = self.journal.positions()
        count = len(open_positions)
        exposure = {self.trader.instruments[p['inst_id']].base for p in open_positions if p['inst_id'] in self.trader.instruments}
        daily_block = valid['daily_loss_limit_enabled'] and self._today_realized(now) <= -valid['max_daily_loss']
        usdt = self._usdt()
        for inst_id in self.market.observed():
            inst = self.trader.instruments.get(inst_id)
            if inst is None:
                continue
            bars = self.market.bars(inst_id)
            last_bar = bars[-1]['open_time'] if bars else None
            if last_bar is not None and self.last_entry_bar.get(inst_id) == last_bar:
                continue               # one evaluation per closed bar and instrument
            reasons = []
            quote = self.market.quotes.get(inst_id)
            age = self.market.quote_age(inst_id)
            if any(p['inst_id'] == inst_id for p in open_positions):
                self.decisions[inst_id] = dict(decision='mantener', reasons=['Posición del bot abierta'], at=now.isoformat())
                continue
            if inst.base in exposure:
                reasons.append(f'Ya hay exposición del bot en {inst.base} (spot o perpetuo)')
            if count >= valid['max_open_positions']:
                reasons.append(f'Límite de {valid["max_open_positions"]} posiciones OKX alcanzado')
            if daily_block:
                reasons.append('Límite diario de pérdida alcanzado')
            if quote is None or age is None or age > QUOTE_MAX_AGE:
                reasons.append(f'Cotización ausente o antigua ({"—" if age is None else f"{age:.0f} s"})')
            if not inst.tradable:
                reasons.append(f'Instrumento en estado {inst.state}')
            if reasons:
                self.decisions[inst_id] = dict(decision='esperar', reasons=reasons, at=now.isoformat())
                continue
            self.last_entry_bar[inst_id] = last_bar
            allow_short = inst.inst_type == 'SWAP' and valid['swap']['allow_short']
            last_exit = self._last_exit(inst_id)
            direction, why, _ = rules.entry(bars, quote, now, allow_short, last_exit)
            if direction is None:
                self.decisions[inst_id] = dict(decision='esperar', reasons=why, at=now.isoformat(), policy=POLICY)
                continue
            fee = self.trader.fee(inst)
            margin_need = valid['per_entry_usd'] / (valid['swap']['leverage'] if inst.inst_type == 'SWAP' else 1)
            if usdt['avail'] < margin_need * (1 + fee):
                self.decisions[inst_id] = dict(decision='esperar', reasons=[f'Saldo USDT disponible {usdt["avail"]:.2f} insuficiente'],
                                               at=now.isoformat())
                continue
            decision = dict(policy=POLICY, direction=direction, reasons=why, quote=dict(bid=str(quote['bid']), ask=str(quote['ask']),
                            source=quote['source'], age_s=round(age, 2)), bar=last_bar)
            try:
                intent = self.trader.open(inst, direction, quote, valid['per_entry_usd'], valid['stop_loss_pct'], valid['take_profit_pct'],
                                          valid['swap']['leverage'], POLICY, decision)
            except ins.SizingError as error:
                self.decisions[inst_id] = dict(decision='descartada', reasons=[str(error)], at=now.isoformat(), policy=POLICY)
                continue
            except TradeBlocked as error:
                self.decisions[inst_id] = dict(decision='esperar', reasons=[str(error)], at=now.isoformat())
                continue
            except (OkxError, NetworkError) as error:
                self.decisions[inst_id] = dict(decision='error', reasons=[f'{error}'], at=now.isoformat())
                continue
            self.decisions[inst_id] = dict(decision='entrada enviada', reasons=why, at=now.isoformat(), policy=POLICY,
                                           status=intent['status'], cl_ord_id=intent['cl_ord_id'])
            count += 1
            exposure.add(inst.base)

    def _last_exit(self, inst_id):
        rows = [p for p in self.journal.positions(('closed',)) if p['inst_id'] == inst_id and p['closed_at']]
        return max((datetime.fromisoformat(p['closed_at']) for p in rows), default=None)

    # ---- views ---------------------------------------------------------------------------------------------
    def position_view(self, position):
        inst = self.trader.instruments.get(position['inst_id'])
        qty, entry_qty, avg_entry, exit_qty, avg_exit, fees = self.journal.position_amounts(position)
        ct = inst.ct_val if inst else D(1)
        sign = 1 if position['direction'] == 'long' else -1
        realized = (avg_exit - avg_entry) * exit_qty * ct * sign + fees if avg_exit is not None else fees
        quote = self.market.quotes.get(position['inst_id'])
        mark = None if quote is None else (quote['bid'] if position['direction'] == 'long' else quote['ask'])
        unrealized = (mark - avg_entry) * qty * ct * sign if (mark is not None and qty > 0 and avg_entry) else D(0)
        return dict(position_id=position['position_id'], inst_id=position['inst_id'], inst_type=position['inst_type'],
                    direction=position['direction'], status=position['status'], qty=str(qty), entry_qty=str(entry_qty),
                    avg_entry=_plain(avg_entry) if avg_entry else None,
                    avg_exit=None if avg_exit is None else _plain(avg_exit), mark=None if mark is None else str(mark),
                    nominal=str((avg_entry * qty * ct).quantize(D('0.0001'))) if avg_entry else '0',
                    unrealized=unrealized.quantize(D('0.0001')), realized=realized.quantize(D('0.0001')), fees=fees.quantize(D('0.0001')),
                    stop=position['stop_px'], take=position['take_px'], protection=position['protection'], opened_at=position['opened_at'],
                    closed_at=position['closed_at'], close_reason=position['close_reason'], policy=position['policy'], note=position['note'])

    def state(self):
        with self.lock:
            now = self.clock()
            creds = self.store.status()
            open_positions = [self.position_view(p) for p in self.journal.positions()]
            closed = [self.position_view(p) for p in self.journal.positions(('closed', 'void'))][-50:]
            usdt = self._usdt() if self.balance else None
            phase = ('sin_clave' if not creds.get('configured') else 'sin_comprobar' if not self.check_ok() else
                     'operando' if self.trading else 'observando' if self.control.get('observing') else 'lista')
            quotes = {}
            for inst_id in self._watched()[:80]:
                q = self.market.quotes.get(inst_id)
                age = self.market.quote_age(inst_id, now)
                quotes[inst_id] = None if q is None else dict(bid=str(q['bid']), ask=str(q['ask']), source=q['source'],
                                                              age_s=None if age is None else round(age, 1))
            return dict(
                platform='okx', environment='demo', label=LABEL, phase=phase, trading=self.trading,
                interrupted_session=self.interrupted, observing=bool(self.control.get('observing')), hold=self.control.get('hold'),
                hold_reason=self.control.get('hold_reason'), credentials=creds, check=self.check, check_valid=self.check_ok(),
                blockers=self.blockers(), profile=dict(valid={k: (str(v) if isinstance(v, Decimal) else v) for k, v in (self.valid or {}).items()},
                                                       error=self.profile.get('error'), path=self.profile.get('path'),
                                                       differences=self.profile.get('differences'), created=self.profile.get('created')),
                policy=dict(id=POLICY, text=POLICY_TEXT, neural='Sin modelo OKX publicado: no se aplica ningún modelo MEXC a OKX.'),
                account=dict(config={k: (self.trader.account or {}).get(k) for k in ('acctLv', 'posMode', 'perm', 'uid')} if self.trader.account else None,
                             total_eq=(self.balance or {}).get('totalEq'), usdt=None if usdt is None else {k: str(v) for k, v in usdt.items()},
                             source='OKX /account/balance y canal account (no el capital virtual local)'),
                fees={k: dict(rate=str(v[0]), source=v[1]) for k, v in self.trader.fees.items()},
                positions=open_positions, closed_positions=list(reversed(closed)), okx_positions=self.okx_positions,
                orders=[{k: v for k, v in i.items() if k != 'payload'} for i in self.journal.intents(limit=60)],
                fills=self.journal.fills(limit=60), decisions=self.decisions, universe=self.market.universe,
                quotes=quotes, streams={k: s.status() for k, s in self.streams.items()},
                data=dict(bars_received=dict(self.market.counts), inventory=self.market.inventory(), backfill=self.market.backfill_state,
                          frequency='Cotizaciones: canal tickers (hasta 10 por segundo por instrumento). Velas 1 m: cada minuto. '
                                    'Conciliación con OKX: cada 10 s. Gestión de posiciones: cada 2 s. Entradas: una evaluación por vela cerrada.'),
                system=self.system_status, errors=self.errors, events=self.events, recent=self.journal.recent_events(30),
                learning=self.learning.view(), closed_computer=CLOSED_COMPUTER,
                separation='Cuenta externa OKX DEMO: saldo, órdenes y ejecuciones de OKX. La simulación local MEXC es otra cuenta, con su propio libro; '
                           'no se trasladan saldos, operaciones ni modelos entre ellas.')

    def chart(self, inst_id, minutes=360):
        with self.lock:
            bars = [b for b in self.market.bars(inst_id)][-int(minutes):]
            fills = [f for f in self.journal.fills(inst_id=inst_id, limit=200)]
            markers = [dict(at=_iso(f['ts']), px=f['fill_px'], side=f['side'], role=f['role'] or 'sin asignar', sz=f['fill_sz'], fee=f['fee'])
                       for f in fills]
            levels = [dict(entry=p['avg_entry'], stop=p['stop'], take=p['take'], direction=p['direction'])
                      for p in (self.position_view(x) for x in self.journal.positions()) if p['inst_id'] == inst_id]
            return dict(inst_id=inst_id, bars=bars, markers=markers, levels=levels, platform='okx', environment='demo')

    def equity_series(self, hours=24):
        return self.journal.equity_series((self.clock() - timedelta(hours=hours)).isoformat())
