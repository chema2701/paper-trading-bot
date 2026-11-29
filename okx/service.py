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
from mexc import chart as chart_view
from mexc import policy as rules

from . import LABEL, instruments as ins, profile as profile_mod
from .authorization import Authorization
from .client import DEMO_WS, WRONG_ENVIRONMENT, DemoClient, NetworkError, OkxError
from .credentials import CredentialError, CredentialStore
from .journal import OPEN_STATUSES, Journal, utc
from .market import REASON_LABELS, MarketData, market_of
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
DATA_SECONDS = 1              # data worker pace (bars/funding/backfill run here, never inside the trading cycle)
BARS_PER_PASS = 20            # at most this many candle requests per data pass (held instruments first)
LIVE_STALE = QUOTE_MAX_AGE    # the dashboard marks a quote as old beyond this age (same limit as trading)
NAMES = {'BTC': 'Bitcoin', 'ETH': 'Ethereum', 'SOL': 'Solana', 'XRP': 'XRP', 'DOGE': 'Dogecoin', 'ADA': 'Cardano', 'TRX': 'TRON',
         'LTC': 'Litecoin', 'BCH': 'Bitcoin Cash', 'DOT': 'Polkadot', 'LINK': 'Chainlink', 'AVAX': 'Avalanche', 'TON': 'Toncoin',
         'OKB': 'OKB', 'SUI': 'Sui', 'APT': 'Aptos', 'NEAR': 'NEAR Protocol', 'UNI': 'Uniswap', 'ATOM': 'Cosmos', 'ETC': 'Ethereum Classic',
         'FIL': 'Filecoin', 'ARB': 'Arbitrum', 'OP': 'Optimism', 'PEPE': 'Pepe', 'SHIB': 'Shiba Inu', 'XLM': 'Stellar', 'HBAR': 'Hedera',
         'AAVE': 'Aave', 'CRV': 'Curve', 'WLD': 'Worldcoin', 'POL': 'Polygon', 'ICP': 'Internet Computer', 'BNB': 'BNB', 'TRUMP': 'TRUMP',
         'PI': 'Pi', 'HYPE': 'Hyperliquid', 'ONDO': 'Ondo', 'ENA': 'Ethena', 'TAO': 'Bittensor', 'INJ': 'Injective', 'SEI': 'Sei'}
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
        self.authorization = Authorization(self.runtime / 'authorization.json', self.journal)
        self.trader.authorization = self.authorization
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
        self.data_thread = None
        self.balance_at = None                        # when the last balance (REST or account push) arrived
        self._book = []                               # cached open bot positions (amounts from OKX fills), rebuilt every cycle
        self._held = []                               # instruments with an open bot position (always observed)
        self.cycle = dict(last_ms=None, max_ms=0, manage_ms=None, at=None, count=0)
        self.data_stats = dict(pass_ms=None, polled_this_minute=0, due=0, at=None, minute=None)
        self.bar_polled = {}                          # inst_id -> minute (epoch // 60) of its last candle request
        settings = learning_mod.merge_settings(self._read(self.runtime / 'learning-settings.json', None))
        self.learning = learning_mod.LearningManager(self.runtime / 'learning', self.data_dir, self.runtime / 'models', clock,
                                                     settings=settings, spawn=learning_spawn, client=None)
        self.learning.command = [sys.executable, '-B', '-X', 'utf8', '-m', 'okx.train']
        self.learning.platform = 'OKX DEMO'
        self.learning.gate = lambda: self.control.get('observing', False)
        self.learning.incumbent_getter = lambda market: self.learning.published(market)
        self._rebuild_book()                          # positions visible (and always observed) from the journal right after a restart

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

        def step(name, ok, detail, required=True, group='conexion'):
            steps.append(dict(name=name, ok=bool(ok), detail=detail, required=required, group=group))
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
                    if error.code in WRONG_ENVIRONMENT else
                    ' — la clave tiene una lista blanca de IP que no incluye la IP pública actual de este equipo: añádela (o quita la '
                    'restricción) al editar la clave en OKX Demo; este programa no cambia la clave' if str(error.code) == '50110' else '')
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
            ' — spot operable; perpetuos NO' if level == '1' else
            ' — no compatible con esta integración (margen de cartera)' if level == '4' else ' — spot y perpetuos operables'), group='spot')
        swap_wanted = bool(self.valid and self.valid['swap']['enabled'])
        if level == '1':
            step('Perpetuos operables', False, 'NO: la cuenta demo está en modo Spot. Los perpetuos requieren cambiar la cuenta demo a modo '
                 'Futuros o Margen multimoneda en la web/app de OKX (la primera vez solo se puede hacer allí). Hasta entonces el bot '
                 'solo observa y opera spot' + ('' if swap_wanted else ' (además están desactivados en el perfil)'), required=False, group='perpetuos')
        ip = str(account.get('ip') or '')
        known = self.authorization.view()
        step('Autorización por instrumento', True, f'Permisos generales de la clave: {perm or "—"}; '
             + (f'vinculada a {len(ip.split(","))} IP' if ip else 'sin IP vinculada') + '. OKX puede limitar en la propia clave las '
             'criptomonedas operables (rechazo 50123) y no ofrece una consulta oficial para leer esa lista: cada instrumento queda '
             '«sin verificar» hasta que OKX acepte o rechace una orden. Con evidencia de OKX: '
             f'{len(known["authorized"])} autorizados ({", ".join(known["authorized"][:8]) or "ninguno"}), '
             f'{len(known["blocked"])} bloqueados por permisos ({", ".join(b["inst_id"] for b in known["blocked"][:8]) or "ninguno"}). '
             'Este programa nunca cambia permisos ni modo de la cuenta.', required=False, group='autorizacion')
        step('Modo de posición', True, 'Largo/corto' if account.get('posMode') == 'long_short_mode' else 'Neto', required=False, group='perpetuos')
        try:
            self._refresh_balance()
            usdt = self._usdt()
            budget = self.valid['per_entry_usd'] if self.valid else D(10)
            step('Saldo USDT en la cuenta demo', usdt['avail'] >= budget,
                 f'Disponible {usdt["avail"]:.2f} USDT · patrimonio total {self.balance.get("totalEq", "—")} USD (dato de OKX; incluye los '
                 'fondos iniciales de la demo, no son resultados del bot)', group='spot')
        except (OkxError, NetworkError) as error:
            step('Saldo de la cuenta demo', False, str(error), group='spot')
        spot_live = swap_live = 0
        try:
            found = self.trader.load_instruments()
            spot_live = sum(1 for i in found.values() if i.inst_type == 'SPOT' and i.tradable)
            swap_live = sum(1 for i in found.values() if i.inst_type == 'SWAP' and i.tradable)
            step('Instrumentos existentes en demo', spot_live + swap_live > 0,
                 f'{spot_live} spot /USDT y {swap_live} perpetuos USDT en estado live (catálogo público: existir no implica poder operarlos)')
        except (OkxError, NetworkError) as error:
            step('Instrumentos existentes en demo', False, str(error))
        avail = self.trader.load_account_instruments()
        if all(v is not None for v in avail.values()):
            step('Instrumentos disponibles para la cuenta', True, f'{len(avail["SPOT"])} spot y {len(avail["SWAP"])} perpetuos según GET '
                 '/account/instruments. «Disponible» no significa que la clave esté autorizada a operarlo (ver autorización por instrumento)',
                 required=False, group='autorizacion')
        else:
            step('Instrumentos disponibles para la cuenta', False, f'No verificado ({self.trader.account_instruments_error}); se usa el catálogo público',
                 required=False, group='autorizacion')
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

    def _sections(self, steps):
        """The four separate answers shown by the dashboard. 'passed' (used to allow observation/trading) means: connection OK
        and at least ONE market (spot or perpetuals) meets its requirements. It never claims perpetuals work in Spot mode."""
        def group_ok(group):
            items = [s for s in steps if s.get('group', 'conexion') == group and s['required']]
            return bool(items) and all(s['ok'] for s in items), [s['name'] for s in items if not s['ok']]
        conn_ok, conn_fail = group_ok('conexion')
        conn_ok = conn_ok and len(steps) > 3
        spot_ok, spot_fail = group_ok('spot')
        valid = self.valid or {}
        account = self.trader.account or {}
        level = str(account.get('acctLv')) if account else None
        spot_enabled = bool((valid.get('spot') or {}).get('enabled'))
        swap_enabled = bool((valid.get('swap') or {}).get('enabled'))
        spot_ready = conn_ok and spot_ok and spot_enabled and level in ('1', '2', '3')
        swap_ready = conn_ok and spot_ok and swap_enabled and level in ('2', '3')
        if not conn_ok:
            spot_reason = swap_reason = 'conexión o autenticación sin completar: ' + (', '.join(conn_fail) or 'comprobación incompleta')
        else:
            spot_reason = (None if spot_ready else 'desactivado en el perfil OKX' if not spot_enabled else
                           'modo de cuenta no compatible' if level not in ('1', '2', '3') else ', '.join(spot_fail) or 'requisitos sin cumplir')
            swap_reason = (None if swap_ready else 'la cuenta demo está en modo Spot: OKX no permite perpetuos en ese modo; cámbialo tú en '
                           'OKX Demo (este programa no lo cambia)' if level == '1' else 'desactivado en el perfil OKX' if not swap_enabled else
                           'modo de cuenta no compatible (margen de cartera)' if level == '4' else ', '.join(spot_fail) or 'requisitos sin cumplir')
        known = self.authorization.view()
        return dict(
            connection=dict(ok=conn_ok, text='Conexión y autenticación con OKX DEMO correctas' if conn_ok else
                            'Conexión o autenticación con fallos: ' + (', '.join(conn_fail) or 'comprobación incompleta')),
            spot=dict(ok=spot_ready, state='habilitado' if spot_ready else 'bloqueado', reason=spot_reason),
            swap=dict(ok=swap_ready, state='habilitado' if swap_ready else 'bloqueado', reason=swap_reason),
            authorization=dict(state='sin_verificar_por_consulta', authorized=known['authorized'],
                               blocked=[b['inst_id'] for b in known['blocked']], rechecking=known['rechecking'], text=known['source']),
            summary=('Conexión correcta' if conn_ok else 'Conexión con fallos') + ' · Spot ' + ('habilitado' if spot_ready else 'bloqueado')
                    + ' · Perpetuos ' + ('habilitados' if swap_ready else 'bloqueados')
                    + f' · Autorización por instrumento: {len(known["authorized"])} con evidencia, {len(known["blocked"])} bloqueados, resto sin verificar')

    def _finish_check(self, steps):
        sections = self._sections(steps)
        required_ok = all(s['ok'] for s in steps if s['required'] and s.get('group', 'conexion') in ('conexion', 'spot'))
        passed = bool(required_ok and sections['connection']['ok'] and (sections['spot']['ok'] or sections['swap']['ok']))
        self.check = dict(at=self.clock().isoformat(), passed=passed, steps=steps, sections=sections,
                          fingerprint=self.store.status().get('fingerprint'))
        self._write(self.check_path, self.check)
        self.journal.log('check', passed=passed, failed=[s['name'] for s in steps if not s['ok']], summary=sections['summary'])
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
            elif action == 'recheck_permissions':
                changed = self.authorization.recheck()
                self.journal.log('permissions_recheck', instruments=changed)
                self._note(f'Permisos por volver a comprobar: {len(changed)} instrumento(s). No se envía ninguna orden ahora: cada uno '
                           'se intentará una sola vez cuando la estrategia dé una señal con las operaciones iniciadas.')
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

    def save_universe(self, raw):
        """Universe size per market and refresh interval (persistent, in the OKX profile). Does not touch risk limits, so it is
        allowed while trading: instruments with open positions stay observed whatever the selection."""
        with self.lock:
            settings = profile_mod.universe_settings(raw, strict=True)
            current = dict(self.profile.get('raw') or {})
            if not current:
                raise TradeBlocked(self.profile.get('error') or 'Perfil OKX no disponible')
            before = current.get('universe')
            current['universe'] = settings
            profile_mod.validate(current)
            profile_mod.save(self.profile_path, current)
            self.profile = profile_mod.load(self.profile_path, self.mexc_profile_path)
            self.journal.log('universe_settings', before=before, after=settings)
            self.stamps.pop('universe', None)          # applied on the next cycle
            self._note(f'Universo: {settings["spot"]} spot, {settings["swap"]} perpetuos, actualización cada {settings["refresh_minutes"]} min')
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
            self._merge_balance(rows[0])

    def _merge_balance(self, row):
        """An account push carries only the subscribed currency: update it without dropping the other currencies of the REST balance."""
        current = dict(self.balance or {})
        details = {d.get('ccy'): d for d in current.get('details') or []}
        for d in row.get('details') or []:
            details[d.get('ccy')] = d
        current.update({k: v for k, v in row.items() if k != 'details'})
        current['details'] = list(details.values())
        self.balance = current
        self.balance_at = self.clock().isoformat()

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
        return list(dict.fromkeys(list(self._held) + self.market.observed()))

    def _update_tickers(self):
        stream = self.streams.get('public')
        if stream is not None:
            stream.set_args([dict(channel='tickers', instId=i) for i in self._watched()])

    # ---- lifecycle -------------------------------------------------------------------------------------------
    def start_worker(self):
        if self.autostart_thread and self.thread is None:
            self.thread = threading.Thread(target=self._loop, name='okx-demo', daemon=True)
            self.thread.start()
            self.data_thread = threading.Thread(target=self._data_loop, name='okx-demo-data', daemon=True)
            self.data_thread.start()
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
        if self.data_thread:
            self.data_thread.join(15)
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

    def _data_loop(self):
        while not self.stop_event.wait(DATA_SECONDS):
            if self.control.get('observing') and self._creds():
                try:
                    self.data_pass()
                except Exception as error:      # noqa: BLE001 - shown in the dashboard
                    self.market.bar_errors['_worker'] = f'Datos OKX DEMO: {type(error).__name__}: {error}'

    def data_pass(self, now=None):
        """Market data for the observed universe, OUTSIDE the trading lock: 1 m candles (each instrument once per minute,
        instruments with open positions first, at most BARS_PER_PASS requests per pass), funding and training backfill.
        Public endpoints only; the trading cycle keeps managing positions meanwhile."""
        started = time.monotonic()
        now = now or self.clock()
        minute = int(now.timestamp() // 60)
        if self.data_stats.get('minute') != minute:
            self.data_stats.update(minute=minute, polled_this_minute=0)
        watched = self._watched()
        due = [i for i in watched if self.bar_polled.get(i) != minute] if now.second >= 3 else []
        batch = due[:BARS_PER_PASS]
        if batch:
            self.market.poll_bars(batch)
            for inst_id in batch:
                self.bar_polled[inst_id] = minute
            self.data_stats['polled_this_minute'] += len(batch)
        if self._due('funding', 1800):
            self.market.funding([i for i in watched if i.endswith('-SWAP')])
        if self._due('backfill', 60) and self.learning.settings.get('enabled'):
            self.market.backfill(self.market.universe.get('swap') or [], int(self.learning.settings['history_days']),
                                 int(self.learning.settings['backfill_requests_per_cycle']))
        self.data_stats.update(pass_ms=round((time.monotonic() - started) * 1000, 1), due=max(0, len(due) - len(batch)),
                               watched=len(watched), at=now.isoformat())

    # ---- main cycle -----------------------------------------------------------------------------------------
    def refresh_universe(self, valid=None):
        valid = valid or self.valid
        self.market.refresh_universe(self.trader.instruments, valid['universe'], pinned=[p['inst_id'] for p in self.journal.positions()],
                                     account_ids=self.trader.account_instruments, budget=valid['per_entry_usd'],
                                     fees={k: v[0] for k, v in self.trader.fees.items()}, swap_allowed=self.trader.swap_allowed,
                                     swap_enabled=valid['swap']['enabled'], spot_enabled=valid['spot']['enabled'])
        self._update_tickers()
        return self.market.universe

    def tick(self):
        started = time.monotonic()
        with self.lock:
            self._tick()
            self._rebuild_book()
        ms = (time.monotonic() - started) * 1000
        self.cycle.update(last_ms=round(ms, 1), max_ms=round(max(self.cycle['max_ms'], ms), 1), at=self.clock().isoformat(),
                          count=self.cycle['count'] + 1)

    def _tick(self):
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
                self.trader.load_account_instruments()
                self.stamps.pop('universe', None)
            except (OkxError, NetworkError) as error:
                errors.append(f'Instrumentos/comisiones: {error}')
        if valid and self.trader.instruments and (not self.market.universe['refreshed_at'] or
                                                  self._due('universe', 60 * valid['universe']['refresh_minutes'])):
            try:
                self.refresh_universe(valid)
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
        errors += self.market.errors
        if not self.autostart_thread and self.data_thread is None:
            self.data_pass(now)               # tests/previews without background threads
        if self._due('equity', 60) and self.balance:
            usdt = self._usdt()
            self.journal.sample_equity(self.balance.get('totalEq'), usdt['eq'], usdt['avail'], usdt['upl'])
        if valid:
            managed = time.monotonic()
            self._manage(now, valid)
            self.cycle['manage_ms'] = round((time.monotonic() - managed) * 1000, 1)
            if self.trading:
                self._entries(now, valid)
        self.errors = errors + self.trader.errors[-5:]
        self.trader.errors = []

    def _fallback_quotes(self, errors):
        """REST tickers when the WebSocket quote is missing or stale (never invented). Instruments with an open position are asked
        one by one; the rest of the universe with ONE /market/tickers call per type, so a larger universe adds no requests."""
        stale = [i for i in self._watched() if (self.market.quote_age(i) or 1e9) > QUOTE_MAX_AGE]   # held instruments come first
        if not stale or not self._due('rest_quotes', 5):
            return
        held = [i for i in stale if i in self._held]
        for inst_id in held[:10]:
            try:
                rows = self.client.get('/api/v5/market/ticker', dict(instId=inst_id))
                if rows:
                    self.market._quote_from_ticker(rows[0], 'rest')
            except (OkxError, NetworkError) as error:
                errors.append(f'Cotización {inst_id}: {error}')
        rest = [i for i in stale if i not in self._held]
        if rest and self._due('rest_quotes_all', 15):
            wanted = set(rest)
            for kind in sorted({'SWAP' if i.endswith('-SWAP') else 'SPOT' for i in rest}):
                try:
                    for row in self.client.get('/api/v5/market/tickers', dict(instType=kind)):
                        if row.get('instId') in wanted:
                            self.market._quote_from_ticker(row, 'rest')
                except (OkxError, NetworkError) as error:
                    errors.append(f'Cotizaciones {kind}: {error}')

    def _refresh_balance(self):
        rows = self.client.get('/api/v5/account/balance')
        self.balance = rows[0] if rows else {}
        self.balance_at = self.clock().isoformat()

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
            if self.authorization.blocked(inst_id):
                d = self.authorization.detail(inst_id)
                self.decisions[inst_id] = dict(decision='bloqueada_permiso', at=now.isoformat(), reasons=[
                    f'OKX rechazó la entrada por permisos de la clave ({d.get("code")}: {d.get("meaning")}; {d.get("rejections")} rechazo(s), '
                    f'último {d.get("last_rejected_at")}). No se repite la orden: se vuelve a intentar solo tras «Volver a comprobar permisos».'])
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
            if intent['status'] == 'rejected':
                self.decisions[inst_id] = dict(decision='rechazada por OKX', reasons=[intent.get('reason') or 'rechazo sin detalle'],
                                               at=now.isoformat(), policy=POLICY, status='rejected', cl_ord_id=intent['cl_ord_id'])
                continue
            self.decisions[inst_id] = dict(decision='entrada enviada', reasons=why, at=now.isoformat(), policy=POLICY,
                                           status=intent['status'], cl_ord_id=intent['cl_ord_id'])
            count += 1
            exposure.add(inst.base)

    def _last_exit(self, inst_id):
        rows = [p for p in self.journal.positions(('closed',)) if p['inst_id'] == inst_id and p['closed_at']]
        return max((datetime.fromisoformat(p['closed_at']) for p in rows), default=None)

    # ---- portfolio views (shared by Cartera and the Mercado summary) ----------------------------------------
    def _rebuild_book(self):
        book = []
        for position in self.journal.positions():
            inst = self.trader.instruments.get(position['inst_id'])
            qty, entry_qty, avg_entry, exit_qty, avg_exit, fees = self.journal.position_amounts(position)
            entry = self.journal.intent(position['entry_cl_ord_id']) or {}
            ordered, filled = D(entry.get('sz') or '0'), D(entry.get('acc_fill_sz') or '0')
            book.append(dict(ordered=ordered, filled=filled, entry_status=entry.get('status'),position_id=position['position_id'], inst_id=position['inst_id'], inst_type=position['inst_type'],
                             direction=position['direction'], status=position['status'], qty=qty, entry_qty=entry_qty, exit_qty=exit_qty,
                             avg_entry=avg_entry, avg_exit=avg_exit, fees=fees, ct=inst.ct_val if inst else D(1),
                             base=inst.base if inst else position['inst_id'].split('-')[0], stop=position['stop_px'],
                             take=position['take_px'], protection=position['protection'], opened_at=position['opened_at'],
                             policy=position['policy'], note=position['note']))
        self._book = book
        self._held = [b['inst_id'] for b in book]
        return book

    def _value(self, row, now):
        """Valuation of one bot position from the last real quote (bid for longs, ask for shorts). Nothing is extrapolated."""
        quote = self.market.quotes.get(row['inst_id'])
        age = self.market.quote_age(row['inst_id'], now)
        sign = 1 if row['direction'] == 'long' else -1
        mark = None if quote is None else (quote['bid'] if row['direction'] == 'long' else quote['ask'])
        qty, avg, ct = row['qty'], row['avg_entry'], row['ct']
        entry_nominal = avg * qty * ct if avg else D(0)
        unrealized = (mark - avg) * qty * ct * sign if (mark is not None and qty > 0 and avg) else None
        return dict(mark=None if mark is None else str(mark), mark_basis='compra (bid)' if row['direction'] == 'long' else 'venta (ask)',
                    quote_source=None if quote is None else quote['source'], quote_age_s=None if age is None else round(age, 1),
                    stale=age is None or age > LIVE_STALE, nominal_entry=str(entry_nominal.quantize(D('0.0001'))),
                    nominal_now=None if mark is None else str((mark * qty * ct).quantize(D('0.0001'))),
                    unrealized=None if unrealized is None else str(unrealized.quantize(D('0.0001'))),
                    pct=None if unrealized is None or not entry_nominal else str((unrealized / entry_nominal * 100).quantize(D('0.01'))))

    def _stream_brief(self, now_s=None):
        out = {}
        for k, stream in list(self.streams.items()):
            st = stream.status(now_s)
            out[k] = dict(connected=st['connected'], last_message_age_s=st['last_message_age_s'], error=st['error'],
                          messages_per_minute=st['messages_per_minute'])
        return out

    def live(self):
        """Light snapshot for the ~1 s dashboard refresh: memory only (cached book + WebSocket/REST quotes already received).
        Never calls OKX and never takes the trading lock, so polling it cannot slow down position management."""
        now = self.clock()
        rows = []
        for row in list(self._book):
            rows.append(dict(position_id=row['position_id'], inst_id=row['inst_id'], **self._value(row, now)))
        upl = [D(r['unrealized']) for r in rows if r['unrealized'] is not None]
        return dict(at=now.isoformat(), platform='okx', environment='demo', observing=bool(self.control.get('observing')),
                    trading=self.trading, positions=rows, unrealized=str(sum(upl, D(0))), complete=len(upl) == len(rows),
                    stale=[r['inst_id'] for r in rows if r['stale']], streams=self._stream_brief(),
                    balance_at=self.balance_at, total_eq=(self.balance or {}).get('totalEq'), cycle_at=self.cycle.get('at'))

    def _spark(self, inst_id, points=120):
        bars = self.market.bars(inst_id)[-points:]
        return [[b['open_time'], b['close']] for b in bars]

    def portfolio(self):
        """Cartera OKX DEMO: bot positions (with real sparklines, margin, protection), other assets of the demo account
        (OKX initial funds are NOT attributed to the bot), orders, fills, history and costs."""
        with self.lock:
            now = self.clock()
            book = self._rebuild_book()
            usdt = self._usdt() if self.balance else None
            okx_by_inst = {}
            for p in self.okx_positions:
                okx_by_inst.setdefault(p.get('instId'), []).append(p)
            positions, bot_base = [], {}
            for row in book:
                value = self._value(row, now)
                okx_rows = okx_by_inst.get(row['inst_id']) or []
                okx_row = okx_rows[0] if okx_rows else None
                margin = lever = liq = margin_note = None
                if row['inst_type'] == 'SWAP':
                    lever = (okx_row or {}).get('lever') or (self.valid or {}).get('swap', {}).get('leverage')
                    if okx_row and (okx_row.get('margin') or okx_row.get('imr')):
                        margin = okx_row.get('margin') or okx_row.get('imr')
                        same = abs(D(okx_row.get('pos') or '0')) == row['qty']
                        margin_note = 'OKX (posición aislada)' if same else 'OKX: posición total del instrumento (incluye otras operaciones)'
                        liq = okx_row.get('liqPx') or None
                    elif lever:
                        margin = str((D(value['nominal_entry']) / D(str(lever))).quantize(D('0.0001')))
                        margin_note = 'estimado: nominal / apalancamiento (OKX aún no informó la posición)'
                else:
                    bot_base[row['base']] = bot_base.get(row['base'], D(0)) + row['qty']
                positions.append(dict(
                    position_id=row['position_id'], inst_id=row['inst_id'], base=row['base'], name=NAMES.get(row['base']),
                    kind='perpetuo' if row['inst_type'] == 'SWAP' else 'spot', inst_type=row['inst_type'], direction=row['direction'],
                    status=row['status'], qty=str(row['qty']), unit='contratos' if row['inst_type'] == 'SWAP' else row['base'],
                    ct_val=str(row['ct']), entry_qty=str(row['entry_qty']), exit_qty=str(row['exit_qty']),
                    avg_entry=_plain(row['avg_entry']) if row['avg_entry'] else None, fees=str(row['fees'].quantize(D('0.0001'))),
                    stop=row['stop'], take=row['take'], protection=row['protection'], opened_at=row['opened_at'], policy=row['policy'],
                    margin=margin, margin_note=margin_note, lever=lever, liq_px=liq, owner='bot', spark=self._spark(row['inst_id']),
                    ordered=str(row['ordered']), filled=str(row['filled']), entry_status=row['entry_status'],
                    partial=bool(row['ordered'] and row['filled'] < row['ordered']) or (row['exit_qty'] > 0 and row['qty'] > 0), **value))
            bot_inst = {r['inst_id'] for r in book}
            other_positions = [dict(inst_id=p.get('instId'), side=p.get('posSide'), pos=p.get('pos'), avg_px=p.get('avgPx'),
                                    mark_px=p.get('markPx'), upl=p.get('upl'), margin=p.get('margin') or p.get('imr'), lever=p.get('lever'),
                                    liq_px=p.get('liqPx'), owner='cuenta')
                               for p in self.okx_positions if p.get('instId') not in bot_inst]
            assets = []
            for d in (self.balance or {}).get('details') or []:
                ccy = d.get('ccy')
                try:
                    eq = D(d.get('eq') or '0')
                except ArithmeticError:
                    continue
                if eq == 0:
                    continue
                bot = bot_base.get(ccy, D(0))
                usd = d.get('eqUsd')
                assets.append(dict(ccy=ccy, name=NAMES.get(ccy), eq=str(eq), avail=d.get('availBal'), eq_usd=usd, bot_qty=str(bot),
                                   not_bot_qty=str(eq - bot), note='efectivo de la cuenta (fondos de OKX + resultados)' if ccy == 'USDT' else
                                   ('incluye la cantidad de posiciones spot del bot' if bot else 'fondos de la cuenta demo, no del bot')))
            assets.sort(key=lambda a: -float(a['eq_usd'] or 0))
            closed = [self.position_view(p) for p in self.journal.positions(('closed', 'void'))]
            closed_real = [c for c in closed if c['status'] == 'closed']
            realized = sum((c['realized'] for c in closed_real), D(0))
            fees_open = sum((r['fees'] for r in book), D(0))
            fees_closed = sum((c['fees'] for c in closed_real), D(0))
            upl = [D(p['unrealized']) for p in positions if p['unrealized'] is not None]
            exposure = sum((D(p['nominal_now']) for p in positions if p['nominal_now'] is not None), D(0))
            margin_used = sum((D(p['margin']) for p in positions if p['margin']), D(0))
            spot_invested = sum((D(p['nominal_entry']) for p in positions if p['inst_type'] == 'SPOT'), D(0))
            fills = self.journal.fills(limit=200)
            from .authorization import permission_code
            from .reconcile import classify
            order_classes, permission_rejections = {}, 0
            for intent in self.journal.intents(limit=1_000_000):
                c = classify(intent)
                order_classes[c] = order_classes.get(c, 0) + 1
                permission_rejections += bool(intent['status'] == 'rejected' and permission_code(intent['reason']))
            by_role = {}
            for f in fills:
                if f['position_id']:
                    key = f['role'] or 'sin asignar'
                    by_role[key] = by_role.get(key, D(0)) + D(f['fee'] or '0') * (D(f['fill_px']) if (f['fee_ccy'] and f['fee_ccy'] != 'USDT') else 1)
            valid = self.valid or {}
            summary = dict(
                at=now.isoformat(), balance_at=self.balance_at, balance_utime=_iso((self.balance or {}).get('uTime')),
                account_equity=(self.balance or {}).get('totalEq'), usdt=None if usdt is None else {k: str(v) for k, v in usdt.items()},
                bot_exposure=str(exposure.quantize(D('0.0001'))), bot_margin=str(margin_used.quantize(D('0.0001'))),
                bot_spot_invested=str(spot_invested.quantize(D('0.0001'))),
                bot_unrealized=str(sum(upl, D(0)).quantize(D('0.0001'))), valuation_complete=len(upl) == len(positions),
                bot_realized=str(realized.quantize(D('0.0001'))), fees_paid=str((-(fees_open + fees_closed)).quantize(D('0.0001'))),
                fees_open=str((-fees_open).quantize(D('0.0001'))), fees_closed=str((-fees_closed).quantize(D('0.0001'))),
                fees_by_role={k: str((-v).quantize(D('0.0001'))) for k, v in by_role.items()},
                bot_result=str((realized + sum(upl, D(0))).quantize(D('0.0001'))),
                order_classes=order_classes, permission_rejections=permission_rejections,
                open_count=len(positions), max_positions=valid.get('max_open_positions'), per_entry_usd=str(valid.get('per_entry_usd') or ''),
                fee_rates={k: dict(rate=str(v[0]), source=v[1]) for k, v in self.trader.fees.items()},
                attribution=('Patrimonio y efectivo son los de la cuenta OKX DEMO completa, incluidos los fondos iniciales que entrega OKX. '
                             'Los resultados, la exposición, el margen y las comisiones «del bot» se calculan solo con las ejecuciones de '
                             'órdenes del bot recibidas de OKX.'),
                funding_note='Las tasas de financiación de perpetuos no están incluidas en los resultados (no se registran en el diario).')
            return dict(platform='okx', environment='demo', label=LABEL, summary=summary, positions=positions,
                        other_positions=other_positions, assets=assets, closed=list(reversed(closed))[:200],
                        orders=[{k: v for k, v in i.items() if k != 'payload'} for i in self.journal.intents(limit=200)],
                        fills=fills, streams=self._stream_brief(), observing=bool(self.control.get('observing')), trading=self.trading,
                        stale_after_s=LIVE_STALE)

    def coverage(self):
        uni = self.market.universe
        observed = self.market.observed()
        published = {m: self.learning.published(m) for m in ('spot', 'futures')}
        return dict(rules=dict(policy=POLICY, instruments=len(observed), text='Las reglas okx-rules-v1 evalúan todos los instrumentos observados.'),
                    neural=dict(instruments=0, published={k: v for k, v in published.items() if v},
                                text=('Hay modelos OKX publicados pero la política actual no los usa para decidir: cobertura neuronal 0.'
                                      if any(published.values()) else
                                      'Sin modelo OKX publicado: cobertura neuronal 0 instrumentos. Ningún modelo MEXC se aplica a OKX.')),
                    pinned=uni.get('pinned') or [])

    def _data_inventory(self):
        """Stored 1 m bars per observed symbol (live + backfill where the trainer reads it). Cached 60 s: files are read, not OKX."""
        cached = getattr(self, '_inv_cache', None)
        if cached and time.monotonic() - cached[0] < 60:
            return cached[1]
        out = {}
        for market, sources in (('spot', ('bars',)), ('futures', ('bars', 'backfill'))):
            best = dict(symbol=None, bars=0, days=0)
            folder = self.data_dir / market
            names = set()
            for source in sources:
                base = folder / source
                if base.exists():
                    names.update(p.name for p in base.iterdir() if p.is_dir())
            for name in names:
                stamps, days = set(), set()
                for source in sources:
                    for path in (folder / source / name).glob('*.jsonl'):
                        days.add(path.stem)
                        try:
                            stamps.update(line.split(',', 1)[0] for line in path.read_text(encoding='utf-8').splitlines() if line)
                        except OSError:
                            continue
                if len(stamps) > best['bars']:
                    best = dict(symbol=name, bars=len(stamps), days=len(days))
            out[market] = dict(symbols=len(names), best=best, sources=list(sources))
        self._inv_cache = (time.monotonic(), out)
        return out

    def learning_view(self):
        """What the OKX learning loop is really doing, from its own files. A run that stopped for lack of data is an ATTEMPT,
        not a completed training; criteria come from the shared audited trainer and are never relaxed here."""
        from mexc import neural, trainer
        base = self.learning.view()
        runs = []
        try:
            runs = [json.loads(line) for line in (self.runtime / 'learning' / 'runs.jsonl').read_text(encoding='utf-8').splitlines() if line]
        except (OSError, ValueError):
            pass
        completed = [r for r in runs if r.get('version')]
        insufficient = [r for r in runs if r.get('status') == 'datos_insuficientes']
        running = base.get('running')
        stage_names = dict(preparar_datos='preparando datos', entrenar='entrenando', calibrar='entrenando (calibración)',
                           prueba_sellada_nueva='evaluando en una prueba sellada nueva', comparar='evaluando (comparación con referencias)')
        if running:
            stage = stage_names.get(((running.get('progress') or {}).get('stage')), 'entrenando')
        elif not base.get('enabled', True):
            stage = 'desactivado'
        elif not self.control.get('observing'):
            stage = 'en espera: la observación OKX DEMO está detenida (no se recopilan datos ni se entrena)'
        else:
            stage = 'recopilando datos y esperando que se cumplan todos los requisitos'
        inv = self._data_inventory()
        observed = self._observed_by_market()
        req = {}
        for market in ('spot', 'futures'):
            best = inv[market]['best']
            m = (base.get('markets') or {}).get(market) or {}
            pending = []
            if not observed.get(market):
                pending.append('sin instrumentos observados en este mercado' + (' (cuenta en modo Spot)' if market == 'futures' and not self.trader.swap_allowed else ''))
            if best['bars'] < trainer.MIN_SYMBOL_BARS[market]:
                pending.append(f'al menos un símbolo con {trainer.MIN_SYMBOL_BARS[market]} barras de 1 min (mejor: {best["symbol"] or "—"} con {best["bars"]})')
            if best['days'] < neural.MIN_DAYS:
                pending.append(f'{neural.MIN_DAYS} días con datos (hay {best["days"]})')
            pending.append(f'{neural.MIN_TRAIN_ROWS} filas de entrenamiento, {trainer.MIN_VALIDATION_ROWS} de validación y {trainer.MIN_TEST_ROWS} '
                           'filas NUEVAS para una prueba sellada (las pruebas ya examinadas no se reutilizan)')
            req[market] = dict(state=m.get('state'), reason=m.get('reason'), next_attempt_at=(base.get('next_attempt_at') or {}).get(market),
                               symbols=len(observed.get(market) or []), stored_symbols=inv[market]['symbols'], best=best, pending=pending,
                               sources=inv[market]['sources'],
                               note=('Spot aprende solo de velas recibidas en vivo: el entrenador común no usa histórico descargado de spot, '
                                     'así que hacen falta días de observación continua.' if market == 'spot' else
                                     'Perpetuos usan velas en vivo + histórico descargado y financiación.'))
        last = base.get('last_run')
        return dict(platform='okx', environment='demo', stage=stage, phase=base.get('phase'), wait_reason=base.get('wait_reason'),
                    enabled=base.get('enabled'), running=running, last_cycle_at=base.get('last_cycle_at'), next_cycle_at=base.get('next_cycle_at'),
                    attempts=len(runs), completed_trainings=len(completed), insufficient_attempts=len(insufficient),
                    last_attempt=last and dict(market=last.get('market'), status=last.get('status'), started_at=last.get('started_at'),
                                               finished_at=last.get('finished_at'), reason=last.get('reason'), version=last.get('version'),
                                               counts_as_training=bool(last.get('version'))),
                    requirements=req, registry=base.get('registry'), criteria=base.get('criteria'), fresh_bars=base.get('fresh_bars'),
                    settings=base.get('settings'), error=base.get('error'), examined=base.get('examined'))

    def reconcile(self, force=False):
        """Read-only contrast with OKX (GET only), at most once every 30 s; every report is kept as evidence."""
        from . import reconcile as rec
        folder = self.runtime / 'reconcile'
        latest = folder / 'latest.json'
        cached = self._read(latest, None)
        if cached and not force:
            try:
                if (self.clock() - datetime.fromisoformat(cached['at'])).total_seconds() < 30:
                    return dict(cached, cached=True)
            except (KeyError, ValueError):
                pass
        if not self._creds():
            raise TradeBlocked('Falta la clave DEMO: no se puede leer el historial de OKX')
        report = rec.run(self.client, self.journal.path, self.clock())
        folder.mkdir(parents=True, exist_ok=True)
        stamp = self.clock().strftime('%Y%m%dT%H%M%SZ')
        self._write(folder / f'{stamp}.json', report)
        self._write(latest, report)
        self.journal.log('okx_reconcile', ok=report['ok'], orders=report['orders']['verified'], fills=report['fills']['verified'],
                         order_issues=len(report['orders']['issues']), fill_issues=len(report['fills']['issues']))
        return dict(report, cached=False)

    def model_view(self):
        reg = self.learning.registry()
        published = {m: (reg.get(m) or {}).get('published') for m in ('spot', 'futures')}
        versions = [dict(market=m, **v) for m in ('spot', 'futures') for v in (reg.get(m) or {}).get('versions') or []]
        return dict(platform='okx', environment='demo', kind=KIND, operating_policy=POLICY, operating_text=POLICY_TEXT,
                    published=published, versions=versions, neural_in_control=False,
                    text=('La política que decide en OKX DEMO es ' + POLICY + ' (reglas). '
                          + ('Hay modelos OKX publicados, pero publicar un candidato no lo selecciona para operar: la política actual no los usa.'
                             if any(published.values()) else 'No existe modelo neuronal OKX publicado. Ningún modelo MEXC se aplica a OKX.')))

    def capabilities(self):
        valid = self.valid or {}
        uni = self.market.universe
        rep = uni.get('report') or {}
        out = {}
        for key, label in (('spot', 'Spot'), ('swap', 'Perpetuos')):
            requested = (valid.get('universe') or {}).get(key)
            enabled = (valid.get(key) or {}).get('enabled')
            tradable = bool(enabled) and (key == 'spot' or self.trader.swap_allowed)
            reason = None
            if not enabled:
                reason = 'desactivado en el perfil OKX'
            elif key == 'swap' and self.trader.account and not self.trader.swap_allowed:
                reason = ('La cuenta demo está en modo Spot: no puede operar perpetuos. Cámbiala a modo Futuros o Margen multimoneda en la '
                          'web/app de OKX (Demo Trading). Este programa no cambia el modo ni los permisos de tu cuenta.')
            pinned = [i for i in (uni.get('pinned') or []) if (i.endswith('-SWAP')) == (key == 'swap')]
            observed = len(uni.get(key) or []) - len(pinned)       # selected by the universe; pinned positions are shown apart
            selected = list(uni.get(key) or [])
            auth = {s: [i for i in selected if self.authorization.state(i) == s] for s in ('autorizado', 'bloqueado', 'recomprobar', 'sin_verificar')}
            r = rep.get(key) or {}
            reasons = [dict(category=c, label=REASON_LABELS.get(c, c), count=n) for c, n in sorted((r.get('reasons') or {}).items(), key=lambda x: -x[1])]
            if auth['bloqueado']:
                reasons.insert(0, dict(category='permiso', count=len(auth['bloqueado']),
                                       label='observados pero sin permiso de la clave (OKX 50123): no se abren entradas'))
            out[key] = dict(label=label, requested=requested, observed=observed, pinned=len(pinned), tradable=tradable, reason=reason,
                            eligible=r.get('eligible'), catalog=r.get('catalog'), live=r.get('live'), account=r.get('account'),
                            quoted=r.get('quoted'), technical_max=r.get('technical_max'),
                            receiving=sum(1 for i in selected if (self.market.quote_age(i) or 1e9) <= QUOTE_MAX_AGE),
                            authorized=len(auth['autorizado']), blocked=len(auth['bloqueado']), rechecking=len(auth['recomprobar']),
                            unverified=len(auth['sin_verificar']),
                            operable_now=0 if not tradable else len(selected) - len(auth['bloqueado']),
                            gap=None if requested is None else max(0, requested - observed), gap_reasons=reasons,
                            note=('Operable ahora = observados sin rechazo de permisos; los «sin verificar» se intentan cuando hay señal y la '
                                  'respuesta de OKX decide. Tener cotización o caber en el presupuesto no prueba que la clave pueda operarlos.'))
        open_count = len(self._book)
        out['positions'] = dict(open=open_count, max=valid.get('max_open_positions'),
                                available=None if valid.get('max_open_positions') is None else max(0, valid['max_open_positions'] - open_count))
        return out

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
            for inst_id in self._watched()[:160]:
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
                policy=dict(id=POLICY, text=POLICY_TEXT, neural=self.model_view()['text']),
                account=dict(config={k: (self.trader.account or {}).get(k) for k in ('acctLv', 'posMode', 'perm', 'uid')} if self.trader.account else None,
                             total_eq=(self.balance or {}).get('totalEq'), usdt=None if usdt is None else {k: str(v) for k, v in usdt.items()},
                             source='OKX /account/balance y canal account (no el capital virtual local)'),
                fees={k: dict(rate=str(v[0]), source=v[1]) for k, v in self.trader.fees.items()},
                positions=open_positions, closed_positions=list(reversed(closed)), okx_positions=self.okx_positions,
                orders=[{k: v for k, v in i.items() if k != 'payload'} for i in self.journal.intents(limit=60)],
                fills=self.journal.fills(limit=60), decisions=self.decisions, universe=self.market.universe,
                quotes=quotes, streams={k: s.status() for k, s in self.streams.items()},
                data=dict(bars_received=dict(self.market.counts), inventory=self.market.inventory(), backfill=self.market.backfill_state,
                          frequency='Cotizaciones: canal tickers por WebSocket (sin consultas privadas). Velas 1 m: cada minuto, en un '
                                    f'hilo de datos aparte (máx. {BARS_PER_PASS} por pasada, primero las posiciones abiertas). Conciliación '
                                    'privada con OKX: cada 10 s. Gestión de posiciones: cada 2 s. Entradas: una evaluación por vela cerrada. '
                                    'El panel se refresca cada segundo solo con datos ya recibidos.'),
                system=self.system_status, errors=self.errors, events=self.events, recent=self.journal.recent_events(30),
                capabilities=self.capabilities(), coverage=self.coverage(), performance=dict(cycle=self.cycle, data=self.data_stats,
                                                                                               rest_calls=getattr(self.client, 'calls', None)),
                universe_limits=profile_mod.UNIVERSE_LIMITS, key=None if not self.trader.account else dict(
                    perm=self.trader.account.get('perm'), ip_bound=bool(self.trader.account.get('ip')), label=self.trader.account.get('label')),
                account_instruments=None if self.trader.account_instruments is None else
                {k: (None if v is None else len(v)) for k, v in self.trader.account_instruments.items()},
                learning=self.learning_view(), model=self.model_view(), authorization=self.authorization.view(self.market.observed()),
                reason_labels=REASON_LABELS, last_reconcile=self._read(self.runtime / 'reconcile' / 'latest.json', None),
                closed_computer=CLOSED_COMPUTER,
                separation='Cuenta externa OKX DEMO: saldo, órdenes y ejecuciones de OKX. La simulación local MEXC es otra cuenta, con su propio libro; '
                           'no se trasladan saldos, operaciones ni modelos entre ellas.')

    def chart(self, inst_id, minutes=360):
        with self.lock:
            recent = list(self.market.bars(inst_id))            # the same bars the rule policy reads
            bars = recent[-int(minutes):]
            fills = [f for f in self.journal.fills(inst_id=inst_id, limit=200)]
            markers = [dict(at=_iso(f['ts']), px=f['fill_px'], side=f['side'], role=f['role'] or 'sin asignar', sz=f['fill_sz'], fee=f['fee'])
                       for f in fills]
            levels = [dict(entry=p['avg_entry'], stop=p['stop'], take=p['take'], direction=p['direction'])
                      for p in (self.position_view(x) for x in self.journal.positions()) if p['inst_id'] == inst_id]
            ema = chart_view.bot_ema(recent, [b['open_time'] for b in bars])
            return dict(inst_id=inst_id, bars=bars, markers=markers, levels=levels, platform='okx', environment='demo',
                        bot_ema=chart_view.bot_ema_payload(ema, 1))

    def equity_series(self, hours=24):
        return self.journal.equity_series((self.clock() - timedelta(hours=hours)).isoformat())
