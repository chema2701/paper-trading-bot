"""MEXC service for the dashboard: observation thread, two simulated engines, controls.

Independent of the Alpaca IntegratedService: own lock, thread, files and errors.
A failure here never touches Alpaca entries, and Alpaca controls never touch MEXC.
"""
import threading
from datetime import datetime, timezone
from pathlib import Path

from . import capabilities, risk as risk_config
from .engine import FuturesEngine, SpotEngine, copy_db
from .observation import Collector
from .rules import RuleError

POLL_SECONDS = 10
MARKETS = ('spot', 'futures')


def _utc():
    return datetime.now(timezone.utc)


class MexcService:
    def __init__(self, root, client, clock=_utc, data_dir=None, runtime_dir=None, config_path=None, autostart_thread=True):
        root = Path(root)
        self.clock, self.lock = clock, threading.RLock()
        self.config_path = Path(config_path or root / 'config/mexc-sim.local.json')
        self.runtime = Path(runtime_dir or root / 'runtime/mexc')
        self.collector = Collector(client, data_dir or root / 'observation-data/mexc', clock)
        self.engines = dict(spot=None, futures=None)
        self.engine_errors = dict(spot=None, futures=None)
        self.observing = False
        self.last_poll = None
        self.poll_errors = []
        self.stop_event = threading.Event()
        self.thread = None
        self.config = risk_config.load(self.config_path)
        self.autostart_thread = autostart_thread
        self.source = 'api.mexc.com (público, solo GET)'

    # ---- lifecycle --------------------------------------------------------
    def start_worker(self):
        if self.autostart_thread and self.thread is None:
            self.thread = threading.Thread(target=self._loop, name='mexc-observation', daemon=True)
            self.thread.start()

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(15)
        with self.lock:
            for engine in self.engines.values():
                if engine:
                    engine.book.close()
                    engine.venue.close()

    def _loop(self):
        while not self.stop_event.wait(POLL_SECONDS):
            if self.observing:
                try:
                    self.tick()
                except Exception as error:      # noqa: BLE001 - shown, never raised into Alpaca
                    self.poll_errors = [f'Ciclo MEXC: {type(error).__name__}: {error}']

    def symbols(self, market):
        section = (self.config.get(market) and self.config[market].symbols) or []
        return list(section)

    def tick(self):
        with self.lock:
            spot_symbols, futures_symbols = self.symbols('spot'), self.symbols('futures')
            if not spot_symbols and not futures_symbols:
                self.poll_errors = ['Sin símbolos configurados para observar']
                return
            spot, futures, at = self.collector.poll(spot_symbols, futures_symbols)
            self.poll_errors = list(self.collector.errors)
            self.last_poll = at
            for market, quotes in (('spot', spot), ('futures', futures)):
                engine = self._engine(market)
                if engine and quotes:
                    engine.on_market(quotes, at)

    def _engine(self, market):
        if self.engines[market] is None and self.config.get(market) and self.collector.rules[market]:
            try:
                cls = SpotEngine if market == 'spot' else FuturesEngine
                self.engines[market] = cls(self.runtime / f'sim-{market}', self.config[market], self.collector.rules[market], self.clock)
                self.engine_errors[market] = None
            except RuleError as error:
                self.engine_errors[market] = str(error)
        elif self.engines[market] is not None:
            self.engines[market].rules = self.collector.rules[market] or self.engines[market].rules
        return self.engines[market]

    # ---- controls ---------------------------------------------------------
    def control(self, market, action):
        with self.lock:
            if action == 'observe':
                self.config = risk_config.load(self.config_path)
                self.observing = True
                return self.state()
            if action == 'pause_observation':
                self.observing = False
                for engine in self.engines.values():
                    if engine and engine.entries:
                        engine.pause()
                return self.state()
            if market not in MARKETS:
                raise RuleError('Mercado MEXC desconocido')
            if action == 'start_real':
                raise RuleError('Modo real no implementado: requiere API key con KYC, permisos y autorización expresa del propietario')
            engine = self._engine(market)
            if engine is None:
                raise RuleError(self._missing(market))
            actions = dict(start=engine.start, pause=engine.pause, stop=engine.stop, manage_only=engine.manage_only,
                           reconcile=engine.reconcile)
            if action not in actions:
                raise RuleError('Acción MEXC no disponible')
            if action == 'start' and not self.observing:
                raise RuleError('Inicia la observación MEXC antes de la sesión simulada')
            actions[action]()
            return self.state()

    def _missing(self, market):
        if self.config.get('error'):
            return self.config['error']
        missing = self.config['missing'][market]
        if missing:
            return f'Configuración {market} incompleta; faltan: {", ".join(missing)}'
        if self.engine_errors[market]:
            return self.engine_errors[market]
        return 'Reglas del mercado aún no descargadas; inicia la observación'

    def order(self, market, request_id, order):
        with self.lock:
            engine = self.engines.get(market)
            if engine is None:
                raise RuleError(self._missing(market) if market in MARKETS else 'Mercado desconocido')
            if market == 'futures':
                order = dict(order)
                for key in ('side', 'type', 'leverage', 'open_type'):
                    if order.get(key) not in (None, ''):
                        order[key] = int(order[key])
            return engine.submit(request_id, order)

    def cancel(self, market, request_id):
        with self.lock:
            engine = self.engines.get(market)
            if engine is None:
                raise RuleError('Mercado sin motor simulado')
            return engine.cancel(request_id)

    def protection(self, market, symbol, side, stop, take):
        with self.lock:
            engine = self.engines.get(market)
            if market != 'futures' or engine is None:
                raise RuleError('TP/SL por posición solo en futuros simulados')
            engine.set_protection(symbol, side, stop or None, take or None)
            return self.state()

    # ---- read model -------------------------------------------------------
    def state(self):
        with self.lock:
            markets = {}
            for market in MARKETS:
                engine = self.engines[market]
                info = dict(mode='simulated_local', real_mode=dict(available=False,
                            reason='No implementado. Sin claves, sin KYC verificado aquí y sin autorización de capital real.'),
                            configured=self.config.get(market) is not None, missing=self.config['missing'][market],
                            engine_error=self.engine_errors[market], symbols=self.symbols(market),
                            rules=[_rules(market, r) for r in self.collector.rules[market].values()],
                            rules_at=self.collector.rules_at[market] and self.collector.rules_at[market].isoformat())
                if engine:
                    info.update(session=engine.session, entries=engine.entries, blockers=engine.blockers(),
                                quotes={s: {k: str(v) for k, v in q.items()} for s, q in engine.quotes.items()},
                                account=engine.status(), orders=engine.book.intents(limit=100),
                                fills=_rows(engine.book.db, 'SELECT venue_seq,symbol,direction,qty,price,fee,liquidity,realized,at '
                                            'FROM fills ORDER BY venue_seq DESC LIMIT 100',
                                            ('seq', 'symbol', 'direction', 'qty', 'price', 'fee', 'liquidity', 'realized', 'at')),
                                events=_rows(engine.book.db, 'SELECT seq,at,kind,detail FROM events ORDER BY seq DESC LIMIT 60',
                                             ('seq', 'at', 'kind', 'detail')))
                else:
                    info.update(session=False, entries=False, blockers=[self._missing(market)], quotes={}, account=None,
                                orders=[], fills=[], events=[])
                markets[market] = info
            return dict(source=self.source, observing=self.observing, last_poll=self.last_poll and self.last_poll.isoformat(),
                        errors=self.poll_errors, config_path=str(self.config_path), config_error=self.config.get('error'),
                        template=risk_config.template(), inventory=self.collector.inventory(), markets=markets,
                        capabilities=capabilities.table(), docs_checked=capabilities.DOCS_CHECKED,
                        separation='Libros, diarios, riesgo y resultados separados de Alpaca PAPER y entre spot y futuros.')

    def backup(self, destination):
        """Copies both simulated books and venues into a NEW directory."""
        destination = Path(destination)
        if destination.exists():
            raise RuleError('El destino del respaldo ya existe')
        with self.lock:
            done = []
            for market, engine in self.engines.items():
                if engine:
                    copy_db(engine.book.db, destination / f'sim-{market}' / 'ledger.sqlite3')
                    copy_db(engine.venue.db, destination / f'sim-{market}' / 'venue.sqlite3')
                    done.append(market)
            return done


def _rules(market, r):
    if market == 'spot':
        return dict(symbol=r.symbol, order_types=list(r.order_types), qty_step=str(r.qty_step), price_decimals=r.price_decimals,
                    min_quote=str(r.min_quote), maker_fee=str(r.maker_fee), taker_fee=str(r.taker_fee), online=r.online)
    return dict(symbol=r.symbol, contract_size=str(r.contract_size), price_unit=str(r.price_unit), vol_unit=str(r.vol_unit),
                min_vol=str(r.min_vol), max_leverage=r.max_leverage, mmr=str(r.mmr), maker_fee=str(r.maker_fee),
                taker_fee=str(r.taker_fee), detail_taker_fee=str(r.detail_taker_fee), api_allowed=r.api_allowed, enabled=r.enabled)


def _rows(db, sql, keys):
    return [dict(zip(keys, row)) for row in db.execute(sql)]
