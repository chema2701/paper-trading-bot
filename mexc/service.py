"""MEXC simulated trading service: observation, automatic decisions, controls, configuration.

Independent of the Alpaca IntegratedService: own lock, thread, files and errors.
Every order goes to the LOCAL simulated venue. The only network client is the
GET-only public market-data client; no account keys are read or required.
"""
import json
import os
import threading
from datetime import datetime, timedelta, timezone
from decimal import ROUND_DOWN
from pathlib import Path

from . import candidate, capabilities, chart as chart_mod, forecast, learning as learning_mod, neural, policy, portfolio, risk as risk_config
from . import universe as universe_mod
from .engine import FuturesEngine, SpotEngine, copy_db
from .observation import Collector
from .risk import MarketRisk
from .rules import D, RuleError

POLL_SECONDS = 10
RELEASE_TAG = None   # injected by the integrated server (integrated.launcher.RELEASE); mexc never imports `integrated`
QUOTE_STALE_SECONDS = 90
MARKETS = ('spot', 'futures')
RULES = 'rules'
NEURAL = 'neural'


EXIT_TEXT = dict(time='Salida por tiempo máximo configurado', reversal='Reversión de tendencia (reglas mexc-rules-v1)',
                 horizon=f'Horizonte del pronóstico cumplido ({neural.H} min)')


def _utc():
    return datetime.now(timezone.utc)


class MexcService:
    def __init__(self, root, client, clock=_utc, data_dir=None, runtime_dir=None, config_path=None, autostart_thread=True,
                 discover=False, learning_client=None, learning_spawn=True):
        root = Path(root)
        self.clock, self.lock = clock, threading.RLock()
        self.config_path = Path(config_path or root / 'config/mexc-sim.local.json')
        self.runtime = Path(runtime_dir or root / 'runtime/mexc')
        self.collector = Collector(client, data_dir or root / 'observation-data/mexc', clock)
        self.engines = dict(spot=None, futures=None)
        self.engine_errors = dict(spot=None, futures=None)
        self.decisions = dict(spot={}, futures={})
        self.observing = False
        self.last_poll = None
        self.poll_errors = []
        self.stop_event = threading.Event()
        self.thread = None
        self.autostart_thread = autostart_thread
        self.source = 'api.mexc.com (público, solo GET)'
        self.control_path = self.runtime / 'control.json'
        self.models_dir = self.runtime / 'models'
        self._model_cache = (None, None)
        self.holds = self._load_holds()
        self.selection_path = self.runtime / 'policy-selection.json'
        self.selection = self._load_selection()
        self.deciders, self.decider_errors = {}, {}
        self.forecast_logs = {m: forecast.ForecastLog(self.runtime / 'forecasts', m) for m in MARKETS}
        self.forecasts = dict(spot={}, futures={})
        self._funding_cache = {}
        self.client, self.discover = client, discover
        self.settings_path = self.runtime / 'app-settings.json'
        self.settings = self._load_settings()
        self.universe = universe_mod.Universe(client, self.runtime / 'universe.json', clock) if discover else None
        self.equity = portfolio.EquityLog(self.runtime / 'equity')
        self.learning = learning_mod.LearningManager(self.runtime / 'learning', self.collector.directory, self.models_dir, clock,
                                                     settings=self.settings['learning'], spawn=learning_spawn, client=learning_client)
        self.learning.on_published = self._published
        self.learning.gate = lambda: self.observing
        self.learning.incumbent_getter = self._incumbent
        self._pending_follow = {}
        self.shadow, self.shadow_errors = {}, {}
        self._inventory_cache = (None, None)
        self.bulk_active = False
        self.alerts, self.alert_errors = None, []     # phone alerts (alerts.service.AlertService), optional
        self.config = risk_config.load(self.config_path)
        if self.config['auto_start']:
            self.observing = True        # "connect": observation starts with the server when the owner enabled it

    # ---- persistence of the owner's explicit pause/stop -----------------------
    def _load_holds(self):
        try:
            data = json.loads(self.control_path.read_text(encoding='utf-8'))
            return {m: dict(data.get(m) or dict(hold=False)) for m in MARKETS}
        except (OSError, ValueError):
            return {m: dict(hold=False) for m in MARKETS}

    def _set_hold(self, market, hold, reason):
        self.holds[market] = dict(hold=hold, reason=reason, at=self.clock().isoformat())
        self.control_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.control_path.with_suffix('.tmp')
        tmp.write_text(json.dumps(self.holds), encoding='utf-8')
        os.replace(tmp, self.control_path)

    # ---- decision policy per market (persisted owner selection) ----------------
    def _load_selection(self):
        try:
            data = json.loads(self.selection_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            data = {}
        out = {}
        for m in MARKETS:
            item = data.get(m) or {}
            out[m] = dict(item) if item.get('policy') in (RULES, NEURAL) else dict(policy=RULES)
        return out

    def select_policy(self, market, choice, version=None, confirm_experimental=False, follow_latest=False):
        with self.lock:
            if market not in MARKETS:
                raise RuleError('Mercado MEXC desconocido')
            engine = self.engines.get(market)
            if engine is not None and engine.entries:
                raise RuleError('Pausa o detén la sesión de este mercado antes de cambiar la política de decisión')
            if choice == RULES:
                item = dict(policy=RULES)
            elif choice == NEURAL:
                if confirm_experimental is not True:
                    raise RuleError('Confirma que usas un candidato experimental, no validado, solo con dinero simulado')
                if market == 'spot':
                    raise RuleError('Spot no tiene candidato neuronal: la historia spot es insuficiente y no se usa un modelo '
                                    'de futuros para spot. Spot sigue con las reglas experimentales.')
                known = {c['version'] for c in candidate.candidates(self.models_dir, market)}
                if version not in known:
                    raise RuleError('Candidato neuronal desconocido para este mercado')
                try:
                    decider = forecast.NeuralDecider(self.models_dir, market, version)
                except forecast.ModelLoadError as error:
                    raise RuleError(str(error)) from None
                self.deciders[market], self.decider_errors[market] = decider, None
                item = dict(policy=NEURAL, version=version, experimental=True, validated=False, follow_latest=bool(follow_latest))
            else:
                raise RuleError('Política desconocida')
            item.update(selected_at=self.clock().isoformat(), by='propietario')
            self.selection[market] = item
            self.selection_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.selection_path.with_suffix('.tmp')
            tmp.write_text(json.dumps(self.selection, indent=1), encoding='utf-8')
            os.replace(tmp, self.selection_path)
            forecast._append(self.runtime / 'policy-selection-history.jsonl', dict(market=market, **item))
            if engine is not None:
                with engine.book.tx():
                    engine.book.event('policy_selected', self.clock(), market=market, **item)
            self.forecasts[market] = {}
            return self.state()

    def _decider(self, market):
        """The loaded neural decider for the market, or None. Never falls back silently: errors are kept and shown."""
        item = self.selection[market]
        if item['policy'] != NEURAL:
            return None
        current = self.deciders.get(market)
        if current is not None and current.version == item.get('version'):
            return current
        try:
            self.deciders[market] = forecast.NeuralDecider(self.models_dir, market, item.get('version'))
            self.decider_errors[market] = None
        except forecast.ModelLoadError as error:
            self.deciders[market] = None
            self.decider_errors[market] = str(error)
        return self.deciders[market]

    def policy_id(self, market):
        item = self.selection[market]
        return policy.VERSION if item['policy'] == RULES else f'neural:{item.get("version")}'

    def _funding(self, symbol):
        path = self.collector.directory / 'futures' / 'funding' / f'{symbol}.jsonl'
        try:
            stamp = path.stat().st_size
        except OSError:
            return []
        cached = self._funding_cache.get(symbol)
        if cached and cached[0] == stamp:
            return cached[1]
        rows = sorted((int(r['settle_ms']), float(r['rate'])) for r in neural._read_file(path))
        self._funding_cache[symbol] = (stamp, rows)
        return rows

    def _forecast_all(self, market, quotes, now):
        """One journaled forecast per symbol and closed bar, written BEFORE any decision can use it."""
        log = self.forecast_logs[market]
        log.resolve(lambda s: self.collector.bars(market, s), now)
        decider = self._inspect_decider(market)
        if decider is None:
            return
        selected = self.selection[market]['policy'] == NEURAL
        for symbol in quotes:
            if symbol not in decider.symbols:
                if selected:
                    self.forecasts[market][symbol] = dict(reason='Sin cobertura neuronal', at=now.isoformat(), model=decider.version)
                continue
            funding = self._funding(symbol) if market == 'futures' else []
            made, reason = decider.predict(symbol, self.collector.bars(market, symbol), funding, now)
            if made is None:
                self.forecasts[market][symbol] = dict(reason=reason, at=now.isoformat(), model=decider.version)
                continue
            self.forecasts[market][symbol] = log.record(made)

    def _position_policy(self, engine, symbol):
        """Policy that opened the current position (from the book's own decision events); rules if unknown."""
        row = engine.book.db.execute(
            "SELECT e.detail FROM events e JOIN intents i ON i.request_id=json_extract(e.detail,'$.request_id') "
            "WHERE e.kind='entry_decision' AND i.symbol=? AND i.status IN ('filled','partially_filled') "
            "ORDER BY e.seq DESC LIMIT 1", (symbol,)).fetchone()
        return json.loads(row[0]) if row else dict(policy=policy.VERSION)

    # ---- owner settings: universe and learning budget ------------------------------------
    def _load_settings(self):
        try:
            raw = json.loads(self.settings_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            raw = {}
        try:
            return dict(universe=universe_mod.merge_settings(raw.get('universe')), learning=learning_mod.merge_settings(raw.get('learning')))
        except ValueError:
            return dict(universe=universe_mod.merge_settings(None), learning=learning_mod.merge_settings(None))

    def save_settings(self, raw):
        with self.lock:
            if not isinstance(raw, dict):
                raise RuleError('Ajustes inválidos')
            try:
                new = dict(universe=universe_mod.merge_settings(raw.get('universe', self.settings['universe'])),
                           learning=learning_mod.merge_settings(raw.get('learning', self.settings['learning'])))
            except ValueError as error:
                raise RuleError(str(error)) from None
            self.settings_path.parent.mkdir(parents=True, exist_ok=True)
            history = self.settings_path.parent / 'settings-history.jsonl'
            forecast._append(history, dict(at=self.clock().isoformat(), settings=new))
            tmp = self.settings_path.with_suffix('.tmp')
            tmp.write_text(json.dumps(new, indent=1), encoding='utf-8')
            os.replace(tmp, self.settings_path)
            self.settings = new
            self.learning.settings = new['learning']
            if self.universe is not None:
                self.universe.refreshed_at = None      # the next cycle rediscovers with the new filters
            return self.state()

    def _is_dust(self, market, engine, symbol):
        """Spot residue that MEXC cannot sell: below the quantity increment, the minimum quantity or the minimum market amount.
        (Typical after a partial fill: the simulator fills only the best level.) It stays in the ledger and in the equity."""
        if market != 'spot' or engine is None or symbol not in engine.rules:
            return False
        rules = engine.rules[symbol]
        from .rules import floor_step
        sellable = floor_step(engine._available_base(symbol), rules.qty_step)
        quote = engine.quotes.get(symbol)
        return sellable <= 0 or sellable < rules.min_qty or (quote is not None and sellable * quote['bid'] < rules.min_quote_market)

    def _active(self, market, engine):
        """Open positions that count against the limits and need exit management (dust excluded)."""
        return [p for p in engine.open_positions() if not self._is_dust(market, engine, p['symbol'])]

    def _decision_event(self, engine, kind, request_id, now, **detail):
        """Audit event of a decision, written ONCE per request id (a blocked order is retried every cycle)."""
        known = engine.book.db.execute("SELECT 1 FROM events WHERE kind=? AND json_extract(detail,'$.request_id')=?", (kind, request_id)).fetchone()
        if known:
            return
        with engine.book.tx():
            engine.book.event(kind, now, request_id=request_id, **detail)

    def _held(self, market):
        engine = self.engines.get(market)
        if engine is None:
            return set()
        return {p['symbol'] for p in engine.open_positions()} | engine.pending_symbols()

    def _auto(self):
        return self.discover and self.universe is not None and self.settings['universe']['mode'] == 'auto'

    def observed_symbols(self, market):
        """Symbols observed this cycle: the discovered subset (auto) plus the owner's configured ones and every held symbol."""
        risk = self.config.get(market)
        base = list(risk.symbols) if risk else []
        if not risk:
            return []
        if self._auto():
            found = [s for s in self.universe.observed(market) if s not in set(self.settings['universe']['exclude'][market])]
            base = found + [s for s in base if s not in found]
        for s in sorted(self._held(market)):
            if s not in base:
                base.append(s)
        return base

    def _coverage(self, market):
        decider = self._inspect_decider(market)
        return set(decider.symbols) if decider else set()

    def _refresh_universe(self):
        if not self._auto() or not self.config.get('valid'):
            return
        settings = self.settings['universe']
        if not self.universe.due(settings):
            return
        valid = self.config['valid']
        pinned = {m: set((self.config.get(m).symbols if self.config.get(m) else [])) | self._held(m) for m in MARKETS}
        # the configured symbols come from the file, not from the previously extended risk
        raw = self.config.get('raw') or {}
        for m in MARKETS:
            pinned[m] |= set((raw.get(m) or {}).get('symbols') or [])
        covered = {m: self._coverage(m) for m in MARKETS}
        markets = tuple(m for m in MARKETS if valid[m]['enabled'])
        if not markets:
            return
        ok = self.universe.refresh(settings, valid['per_entry_usd'], valid['futures']['leverage'], pinned, covered, markets)
        for m in markets:
            if self.universe.rules[m]:
                self.collector.set_rules(m, self.universe.rules[m], keep=self._held(m))
        if not ok:
            self.poll_errors = [self.universe.error]

    def _inspect_decider(self, market):
        """Model whose forecasts are produced: the selected one, or the published/latest evaluated one as a shadow (never orders)."""
        if self.selection[market]['policy'] == NEURAL:
            return self._decider(market)
        if market == 'spot':
            return None
        packages = candidate.candidates(self.models_dir, market)
        if not packages:
            return None
        published = self.learning.published(market)
        pick = next((c for c in packages if c['version'] == published), packages[-1])
        current = self.shadow.get(market)
        if current is not None and current.version == pick['version']:
            return current
        try:
            self.shadow[market] = forecast.NeuralDecider(self.models_dir, market, pick['version'])
            self.shadow_errors[market] = None
        except forecast.ModelLoadError as error:
            self.shadow[market], self.shadow_errors[market] = None, str(error)
        return self.shadow[market]

    def _incumbent(self, market):
        """Model the learning loop must beat: the one selected for decisions, else the published one, else none."""
        item = self.selection[market]
        if item['policy'] == NEURAL and item.get('version'):
            return item['version']
        return self.learning.published(market)

    def _published(self, market, version):
        self._pending_follow[market] = version        # applied by the trading cycle; no lock inversion with the learning thread

    def _apply_follow(self):
        for market, version in list(self._pending_follow.items()):
            item = self.selection[market]
            self._pending_follow.pop(market, None)
            if item['policy'] != NEURAL or not item.get('follow_latest') or item.get('version') == version:
                continue
            try:
                decider = forecast.NeuralDecider(self.models_dir, market, version)
            except forecast.ModelLoadError as error:
                self.decider_errors[market] = f'Versión publicada {version} no cargó: {error}. Se conserva {item.get("version")}.'
                continue
            new = dict(policy=NEURAL, version=version, experimental=True, validated=False, follow_latest=True, previous_version=item.get('version'),
                       selected_at=self.clock().isoformat(), by='aprendizaje automático (versión publicada; solo nuevas entradas)')
            self.deciders[market], self.decider_errors[market] = decider, None
            self.selection[market] = new
            tmp = self.selection_path.with_suffix('.tmp')
            tmp.write_text(json.dumps(self.selection, indent=1), encoding='utf-8')
            os.replace(tmp, self.selection_path)
            forecast._append(self.runtime / 'policy-selection-history.jsonl', dict(market=market, **new))
            engine = self.engines.get(market)
            if engine is not None:
                with engine.book.tx():
                    engine.book.event('policy_selected', self.clock(), market=market, **new)

    # ---- lifecycle --------------------------------------------------------
    def start_worker(self):
        if self.autostart_thread and self.thread is None:
            self.thread = threading.Thread(target=self._loop, name='mexc-simulation', daemon=True)
            self.thread.start()
            self.learning.start(lambda: {m: self.observed_symbols(m) for m in MARKETS})

    def close(self):
        self.stop_event.set()
        if self.thread:
            self.thread.join(15)
        self.learning.close()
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
        risk = self.config.get(market)
        return list(risk.symbols) if risk else []

    def _engine(self, market):
        risk = self.config.get(market)
        if self.engines[market] is None and risk and self.collector.rules[market]:
            try:
                cls = SpotEngine if market == 'spot' else FuturesEngine
                engine = cls(self.runtime / f'sim-{market}', risk, self.collector.rules[market], self.clock)
                engine.guard = self._guard
                self.engines[market] = engine
                self.engine_errors[market] = None
            except RuleError as error:
                self.engine_errors[market] = str(error)
        elif self.engines[market] is not None:
            self.engines[market].rules = self.collector.rules[market] or self.engines[market].rules
            if risk:
                self.engines[market].risk = risk
        return self.engines[market]

    # ---- global limits shared by spot and futures ------------------------------
    def _base(self, market, symbol):
        rules = self.collector.rules[market].get(symbol)
        return rules.base if rules else symbol

    def _guard(self, market, symbol):
        valid = self.config['valid']
        if valid is None:
            raise RuleError('Configuración no válida')
        exposure, count = set(), 0
        for name, engine in self.engines.items():
            if engine is None:
                continue
            held = {p['symbol'] for p in self._active(name, engine)}
            pending = {i['symbol'] for i in engine.book.intents(('prepared', 'submitted', 'uncertain', 'new', 'partially_filled'))
                       if (i['payload'].get('side') in ('BUY', 1, 3))}
            count += len(held | pending)
            exposure |= {self._base(name, s) for s in held | pending}
        if self._base(market, symbol) in exposure:
            raise RuleError(f'Ya hay exposición simulada en {self._base(market, symbol)} (spot o futuros); una posición por subyacente')
        if count >= valid['max_open_positions']:
            raise RuleError(f'Límite global de {valid["max_open_positions"]} posiciones (spot + futuros) alcanzado')
        if valid['daily_loss_limit_enabled']:
            loss = sum((e.daily_realized() for e in self.engines.values() if e), D(0))
            if loss <= -valid['max_daily_loss']:
                raise RuleError(f'Pérdida diaria simulada global {loss} alcanzó el límite')

    # ---- main cycle -------------------------------------------------------
    def tick(self):
        with self.lock:
            self.config = risk_config.load(self.config_path)
            self._apply_follow()
            try:
                self._refresh_universe()
            except Exception as error:      # noqa: BLE001 - the previous universe / configured symbols keep running
                self.poll_errors = [f'Universo: {type(error).__name__}: {error}']
            for market in MARKETS:           # discovered symbols extend the configured ones; every limit of the config is unchanged
                risk = self.config.get(market)
                if risk is not None:
                    self.config[market] = MarketRisk(market, dict(risk.values, symbols=self.observed_symbols(market)))
            spot_symbols, futures_symbols = self.symbols('spot'), self.symbols('futures')
            if not spot_symbols and not futures_symbols:
                self.poll_errors = ['Sin mercados habilitados en la configuración']
                return
            self.bulk_active = bool(self._auto() and self.universe.refreshed_at is not None and not self.universe.cached
                                    and (self.universe.rules['spot'] or self.universe.rules['futures']))
            if self.bulk_active:
                spot, futures, at = self.collector.poll_bulk(spot_symbols, futures_symbols, funding_live=sorted(self._held('futures')))
            else:
                spot, futures, at = self.collector.poll(spot_symbols, futures_symbols)
            self.poll_errors = list(self.collector.errors) + ([self.universe.error] if self._auto() and self.universe.error else [])
            self.last_poll = at
            for market in MARKETS:           # decisions of symbols that are no longer observed disappear (held ones stay observed)
                keep = set(self.symbols(market)) | {'_session'}
                for symbol in [s for s in self.decisions[market] if s not in keep]:
                    del self.decisions[market][symbol]
            dry = {}
            for market, quotes in (('spot', spot), ('futures', futures)):
                engine = self._engine(market)
                if engine is None or not quotes:
                    continue
                try:
                    self._market_cycle(market, engine, quotes, at, dry)
                except Exception as error:      # noqa: BLE001 - a failure of one market never stops the other one
                    self.poll_errors = self.poll_errors + [f'Ciclo MEXC {market}: {type(error).__name__}: {error}']
            self._sample_equity(at)
            if self.alerts is not None:
                try:
                    self.alerts.observe(self, at, dry)
                    self.alert_errors = []
                except Exception as error:          # noqa: BLE001 - a notification failure never stops the simulation
                    self.alert_errors = [f'Alertas: {type(error).__name__}: {error}']

    def _market_cycle(self, market, engine, quotes, at, dry):
        previous = engine.last_update
        engine.on_market(quotes, at)
        if engine.review_required and previous is not None:
            since_ms = int(previous.timestamp() * 1000) - 60_000
            bars = {s: self.collector.bars(market, s, since_ms) for s in engine.quotes}
            engine.replay_gap(bars, previous, at)
        self._autostart(market, engine)
        self._forecast_all(market, quotes, at)
        if engine.session:
            self._exits(market, engine, at)
        if engine.entries:
            self._entries(market, engine, quotes, at)
        elif self.alerts is not None:
            try:
                if self.alerts.wants_opportunities():
                    dry[market] = self._dry_signals(market, engine, quotes, at)
            except Exception as error:      # noqa: BLE001 - alerts never stop observation or management
                self.alert_errors = [f'Señales: {type(error).__name__}: {error}']

    def _bars_of(self, market, symbol):
        return self.collector.bars(market, symbol)

    def _sample_equity(self, now):
        try:
            summ, _ = portfolio.summary(self.engines, now, QUOTE_STALE_SECONDS, self._bars_of)
            if summ['positions_count'] or self.engines['spot'] or self.engines['futures']:
                self.equity.sample(summ, now)
        except Exception as error:      # noqa: BLE001 - valuation history must never stop trading
            self.poll_errors = self.poll_errors + [f'Valoración: {type(error).__name__}: {error}']

    def _autostart(self, market, engine):
        if not self.config['auto_start'] or self.holds[market].get('hold') or engine.entries:
            return
        blockers = engine.blockers(for_start=True)
        if blockers:
            self.decisions[market]['_session'] = dict(decision='esperar', reasons=blockers, at=self.clock().isoformat())
            return
        engine.start()
        with engine.book.tx():
            engine.book.event('auto_start', self.clock(), reason='Iniciar simulación automáticamente al conectar', policy=self.policy_id(market))
        self.decisions[market].pop('_session', None)

    def _evaluate_entry(self, market, engine, symbol, quote, now, held, pending):
        """The single entry decision path, shared by execution (_entries) and by dry signals (_dry_signals).
        Returns (record, direction|None, bar, forecast|None, reasons)."""
        risk = self.config[market]
        if symbol in held or symbol in pending:
            return dict(decision='mantener', reasons=['Posición u orden simulada existente; se gestiona con la política que la abrió'],
                        at=now.isoformat(), policy=self._position_policy(engine, symbol).get('policy', policy.VERSION)), None, None, None, []
        pid = self.policy_id(market)
        capacity = self.entry_capacity(market, engine, symbol, quote)
        if capacity:
            return dict(decision='no operable', reasons=[capacity], at=now.isoformat(), policy=pid), None, None, None, []
        allow_short = market == 'futures' and risk.allow_short
        made = None
        if self.selection[market]['policy'] == NEURAL:
            direction, reasons, bar, made = self._neural_entry(market, engine, symbol, quote, now, allow_short)
        else:
            bars = self.collector.bars(market, symbol)
            direction, reasons, bar = policy.entry(bars, quote, now, allow_short, engine.last_exit(symbol))
        record = dict(decision=direction or ('sin cobertura neuronal' if reasons and reasons[0].startswith('Sin cobertura neuronal')
                                              else 'esperar'), reasons=list(reasons), at=now.isoformat(), policy=pid)
        if made:
            record.update(forecast_id=made['id'], probabilities=made['probabilities'], thresholds=made['thresholds'],
                          horizon_minutes=made['horizon_minutes'], expires_at=made['expires_at'])
        return record, direction, bar, made, reasons

    def _dry_signals(self, market, engine, quotes, now):
        """Signals WITHOUT orders, for phone alerts during observation (entries off).

        Same decision path and the same quality/risk controls an automatic entry would face
        (engine blockers: data freshness, uncertain orders, daily loss, review; rules/risk/balance of
        engine._prepare; global limits of _guard). Read-only: nothing is written to the book, no
        intent is prepared and self.decisions (what the dashboard shows) is not changed."""
        out = []
        held = {p['symbol'] for p in self._active(market, engine)}
        pending = engine.pending_symbols()
        blockers = engine.blockers()
        for symbol, quote in quotes.items():
            record, direction, bar, made, reasons = self._evaluate_entry(market, engine, symbol, quote, now, held, pending)
            if not direction:
                continue
            item = dict(market=market, symbol=symbol, direction=direction, bar=bar, forecast=made, reasons=list(reasons),
                        policy=record['policy'], quote=dict(quote), quote_at=engine.last_update, blocked=None)
            if blockers:
                item['blocked'] = '; '.join(blockers)
            else:
                try:
                    order = self._entry_order(market, engine, symbol, direction, quote)
                    item['order'] = engine._prepare(order)['record']
                    self._guard(market, symbol)
                except RuleError as error:
                    item['blocked'] = str(error)
            out.append(item)
        return out

    def _entries(self, market, engine, quotes, now):
        held = {p['symbol'] for p in self._active(market, engine)}
        pending = engine.pending_symbols()
        for symbol, quote in quotes.items():
            record, direction, bar, made, reasons = self._evaluate_entry(market, engine, symbol, quote, now, held, pending)
            pid = record['policy']
            if direction:
                request_id = f'auto-{market}-{symbol}-{bar}'
                try:
                    order = self._entry_order(market, engine, symbol, direction, quote)
                    if not engine.book.intent(request_id):
                        self._decision_event(engine, 'entry_decision', request_id, now, symbol=symbol, direction=direction, policy=pid,
                                             forecast_id=made and made['id'], probabilities=made and made['probabilities'], reasons=reasons)
                    result = engine.submit(request_id, order, origin='auto')
                    record.update(decision='entrada ' + direction, order_status=result['status'], request_id=result['request_id'])
                except RuleError as error:
                    record.update(decision='bloqueada', reasons=reasons + [str(error)])
            self.decisions[market][symbol] = record

    def _neural_entry(self, market, engine, symbol, quote, now, allow_short):
        """Returns (direction|None, reasons, bar, forecast|None) from the selected, already journaled forecast."""
        decider = self._decider(market)
        if decider is None:
            return None, [f'Modelo seleccionado no cargado: {self.decider_errors.get(market)}. No se usan reglas en su lugar.'], None, None
        if symbol not in decider.symbols:
            return None, [f'Sin cobertura neuronal: {decider.version} no se entrenó con {symbol}. Descubrir un activo no autoriza a aplicar '
                          'un modelo entrenado para otros; este activo no se opera con el modelo.'], None, None
        made = self.forecasts[market].get(symbol)
        if not made or 'probabilities' not in made:
            return None, [(made or {}).get('reason') or 'Sin pronóstico registrado para la última barra'], None, None
        if made['id'] not in self.forecast_logs[market].items:
            return None, ['Pronóstico no registrado: no se decide'], None, None
        p, th = made['probabilities'], made['thresholds']
        shown = ', '.join(f'{k} {p[k]:.3f} (umbral {"—" if th.get(k) is None else th[k]})' for k in p)
        waits = forecast.gates(made, quote, now, engine.last_exit(symbol))
        side = candidate.decide(p, th, allow_short)
        if side is None:
            if all(th.get(k) is None for k in p):
                waits.append('El candidato no tiene umbral con expectativa neta positiva en validación: no abre posiciones')
            else:
                waits.append('Probabilidad calibrada por debajo del umbral congelado' + ('' if allow_short else ' (cortos no permitidos)'))
        if waits:
            return None, waits + [shown], made['bar_open_time'], made
        return side, [f'Probabilidad calibrada {side} sobre el umbral congelado: {shown}; horizonte {made["horizon_minutes"]} min'], \
            made['bar_open_time'], made


    def _entry_order(self, market, engine, symbol, direction, quote):
        risk = self.config[market]
        rules = engine.rules[symbol]
        if market == 'spot':
            price = quote['ask']
            tick = D(1).scaleb(-rules.price_decimals)
            stop, take = policy.levels('long', price, risk.stop_loss_pct, risk.take_profit_pct, tick)
            budget = (risk.per_entry_usd / (1 + rules.taker_fee)).quantize(D('0.01'), rounding=ROUND_DOWN)
            return dict(symbol=symbol, side='BUY', type='MARKET', quote_qty=str(budget), stop_price=str(stop), take_price=str(take))
        price = quote['ask'] if direction == 'long' else quote['bid']
        leverage = risk.leverage
        vol = self.futures_volume(rules, price, risk.per_entry_usd)
        if vol < rules.min_vol:
            raise RuleError(self._minimum_reason(rules, price, risk.per_entry_usd))
        stop, take = policy.levels(direction, price, risk.stop_loss_pct, risk.take_profit_pct, rules.price_unit)
        return dict(symbol=symbol, side=1 if direction == 'long' else 3, type=5, vol=str(vol), leverage=leverage,
                    stop_loss_price=str(stop), take_profit_price=str(take))

    @staticmethod
    def futures_volume(rules, price, budget):
        """Largest contract count whose NOMINAL exposure plus entry fee fits the budget (leverage-independent)."""
        per_contract = rules.contract_size * price * (1 + rules.taker_fee)
        units = (budget / per_contract / rules.vol_unit).to_integral_value(ROUND_DOWN)
        return units * rules.vol_unit

    @staticmethod
    def _minimum_reason(rules, price, budget):
        minimum = rules.min_vol * rules.contract_size * price * (1 + rules.taker_fee)
        return (f'No operable: el mínimo de {rules.min_vol} contrato(s) equivale a {minimum:.4f} USDT de exposición nominal con costos, '
                f'por encima del presupuesto de {budget} USDT. No se aumenta el importe ni se cambian mínimos.')

    def entry_capacity(self, market, engine, symbol, quote):
        """Reason why the per-entry budget cannot respect the market minimums, or None."""
        risk, rules = self.config[market], engine.rules.get(symbol)
        if rules is None:
            return 'Reglas del símbolo no disponibles'
        budget = risk.per_entry_usd
        if market == 'futures':
            price = max(quote['ask'], quote['bid'])
            if self.futures_volume(rules, price, budget) < rules.min_vol:
                return self._minimum_reason(rules, price, budget)
            return None
        spendable = budget / (1 + rules.taker_fee)
        if spendable < rules.min_quote_market:
            return f'No operable: el importe mínimo de MEXC ({rules.min_quote_market} USDT) supera el presupuesto neto de costos ({spendable:.4f}).'
        smallest = max(rules.min_qty, rules.qty_step)
        if smallest * quote['ask'] > spendable:
            return (f'No operable: la cantidad mínima de MEXC ({smallest}) cuesta {smallest * quote["ask"]:.4f} USDT, '
                    f'más que el presupuesto neto de costos ({spendable:.4f}).')
        return None

    def _exits(self, market, engine, now):
        risk = self.config.get(market)
        if risk is None:
            return
        for position in engine.open_positions():
            if position['opened_at'] is None:
                continue
            origin = self._position_policy(engine, position['symbol'])
            if position['symbol'] not in engine.rules or position['symbol'] not in engine.quotes:
                # Lot of a pair that is not observed now (no MEXC rules/quote): no order can be built or valued. It stays in the
                # book untouched and is retried every cycle; one such lot must never break the cycle of the other symbols/markets.
                self.decisions[market][position['symbol']] = dict(
                    decision='salida aplazada', at=now.isoformat(), policy=origin.get('policy'),
                    reasons=['Sin reglas o cotización de MEXC para este par en este ciclo (no está en el universo observado): '
                             'la posición se conserva en el libro y se gestionará cuando haya datos.'])
                continue
            if self._is_dust(market, engine, position['symbol']):
                from .rules import floor_step
                qty = engine._available_base(position['symbol'])
                self.decisions[market][position['symbol']] = dict(
                    decision='residuo no vendible', at=now.isoformat(), policy=origin.get('policy'),
                    reasons=[f'Residuo de {qty} (menos que el paso de cantidad o que el importe mínimo de venta de MEXC): no se puede vender. '
                             'Queda en el libro y en el patrimonio, no cuenta para los límites y no genera órdenes ni eventos repetidos.'])
                continue
            if str(origin.get('policy', '')).startswith('neural:'):
                held = now - position['opened_at']
                reason = ('time' if held >= timedelta(minutes=risk.max_hold_minutes) else
                          'horizon' if held >= timedelta(minutes=neural.H) else None)
            else:
                reason = policy.exit_reason(position['direction'], position['opened_at'], self.collector.bars(market, position['symbol']),
                                            now, risk.max_hold_minutes)
            if reason is None or position['symbol'] in engine.pending_symbols():
                continue
            symbol = position['symbol']
            stamp = position['opened_at'].strftime('%Y%m%dT%H%M')
            request_id = f'exit-{market}-{symbol}-{stamp}-{reason}-{int(now.timestamp() // 60)}'
            if market == 'spot':
                qty = engine._available_base(symbol)
                from .rules import floor_step
                order = dict(symbol=symbol, side='SELL', type='MARKET', quantity=str(floor_step(qty, engine.rules[symbol].qty_step)))
            else:
                order = dict(symbol=symbol, side=4 if position['direction'] == 'long' else 2, type=5, vol=str(position['size']))
            try:
                if not engine.book.intent(request_id):
                    self._decision_event(engine, 'exit_decision', request_id, now, symbol=symbol, reason=reason,
                                         policy=origin.get('policy'), entry_request_id=origin.get('request_id'))
                result = engine.submit(request_id, order, origin='auto_exit')
                self.decisions[market][symbol] = dict(decision='salida ' + reason, order_status=result['status'], at=now.isoformat(),
                                                      reasons=[EXIT_TEXT.get(reason, reason)], policy=origin.get('policy'))
            except RuleError as error:
                self.decisions[market][symbol] = dict(decision='salida bloqueada', reasons=[str(error)], at=now.isoformat(),
                                                      policy=origin.get('policy'))

    # ---- controls ---------------------------------------------------------
    def _all(self, action):
        """start_all / pause_all / stop_all over every enabled market. Partial results are reported, never hidden."""
        report = {}
        if action == 'start_all':
            self.config = risk_config.load(self.config_path)
            self.observing = True
            if any(self._engine(m) is None or not self.engines[m].quotes for m in MARKETS if self.config.get(m)) or not self.last_poll:
                self.tick()
        for market in MARKETS:
            engine = self._engine(market)
            if engine is None:
                report[market] = self._missing(market)
                continue
            try:
                if action == 'start_all':
                    engine.start()
                    self._set_hold(market, False, None)
                    report[market] = 'sesión simulada iniciada'
                elif action == 'pause_all':
                    engine.pause()
                    self._set_hold(market, True, 'Entradas pausadas por el propietario (salidas gestionadas)')
                    report[market] = 'nuevas entradas pausadas; las salidas siguen gestionadas' if engine.session else 'sesión no activa'
                else:
                    engine.stop()
                    self._set_hold(market, True, 'Simulación detenida por el propietario')
                    report[market] = 'sesión detenida'
            except RuleError as error:
                report[market] = f'no se pudo: {error}'
        self.last_action = dict(action=action, at=self.clock().isoformat(), report=report)
        state = self.state()
        state['action_report'] = report
        return state

    def learning_action(self, action):
        with self.lock:
            if action == 'check_now':
                self.learning.state['next_attempt_at'] = {}
                self.learning.state['check_requested_at'] = self.clock().isoformat()
                self.learning._save()
            else:
                raise RuleError('Acción de aprendizaje no disponible')
            return self.state()

    def prepare_shutdown(self):
        """Safe closing: pause new entries (keeping the exit logic until the process ends), copy both books, write a receipt."""
        with self.lock:
            stamp = self.clock().strftime('%Y%m%dT%H%M%SZ')
            destination = self.runtime / 'shutdown-backups' / stamp
            for market, engine in self.engines.items():
                if engine and engine.entries:
                    engine.pause()
                    self._set_hold(market, True, 'Cierre seguro preparado por el propietario')
            copied = self.backup(destination)
            positions = {m: [dict(symbol=p['symbol'], direction=p['direction'], stop=p['stop'], take=p['take']) for p in e.open_positions()]
                         for m, e in self.engines.items() if e}
            summ, _ = portfolio.summary(self.engines, self.clock(), QUOTE_STALE_SECONDS, self._bars_of)
            self.equity.sample(summ, self.clock())
            receipt = dict(at=self.clock().isoformat(), backup=str(destination), books=copied, open_positions=positions,
                           equity=summ['total']['equity'], ready=True,
                           warning='Mientras el servidor esté cerrado no se ejecutan stop, take-profit ni salidas por tiempo; al volver a abrirlo se '
                                   'reconstruyen con las barras reales del hueco y la sesión NO se reanuda sola: pulsa «Iniciar operaciones simuladas».',
                           how='Cierra solo la consola de Abrir-Paper.cmd con Ctrl+C y vuelve a ejecutar Abrir-Paper.cmd.')
            (self.runtime / 'shutdown-receipt.json').write_text(json.dumps(receipt, indent=1), encoding='utf-8')
            return receipt

    def control(self, market, action):
        with self.lock:
            if action in ('start_all', 'pause_all', 'stop_all'):
                try:
                    return self._all(action)
                finally:
                    if action == 'start_all':
                        self.learning.kick()
            if action == 'observe':
                self.config = risk_config.load(self.config_path)
                self.observing = True
                self.learning.kick()
                return self.state()
            if action == 'pause_observation':
                self.observing = False
                for name, engine in self.engines.items():
                    if engine and engine.entries:
                        engine.pause()
                        self._set_hold(name, True, 'Observación pausada por el propietario')
                return self.state()
            if market not in MARKETS:
                raise RuleError('Mercado MEXC desconocido')
            if action == 'start_real':
                raise RuleError('Modo real bloqueado: solo existe la simulación local con datos públicos')
            engine = self._engine(market)
            if engine is None:
                raise RuleError(self._missing(market))
            if action == 'start':
                if not self.observing:
                    raise RuleError('Inicia la observación MEXC antes de la sesión simulada')
                engine.start()
                self._set_hold(market, False, None)
            elif action in ('pause', 'stop', 'manage_only'):
                getattr(engine, action)()
                self._set_hold(market, True, dict(pause='Entradas pausadas por el propietario', stop='Simulación detenida por el propietario',
                                                   manage_only='Solo salidas por decisión del propietario')[action])
            elif action == 'reconcile':
                engine.reconcile()
            else:
                raise RuleError('Acción MEXC no disponible')
            return self.state()

    def save_config(self, raw):
        with self.lock:
            if any(e and e.session for e in self.engines.values()):
                raise RuleError('Detén la simulación (spot y futuros) antes de cambiar la configuración')
            valid = risk_config.validate(raw)
            spot, futures = risk_config.markets(valid)
            for market, risk, key in (('spot', spot, 'initial_quote_balance'), ('futures', futures, 'initial_margin_balance')):
                ledger = self.runtime / f'sim-{market}' / 'ledger.sqlite3'
                engine = self.engines[market]
                if engine is not None:
                    initial = D(engine.book.meta('initial'))
                elif ledger.is_file():
                    import sqlite3
                    db = sqlite3.connect(f'file:{ledger}?mode=ro', uri=True)
                    try:
                        row = db.execute("SELECT v FROM meta WHERE k='initial'").fetchone()
                    finally:
                        db.close()
                    initial = D(row[0]) if row else None
                else:
                    initial = None
                if initial is not None and initial != risk.values[key]:
                    raise RuleError(f'El libro {market} ya existe con capital {initial}; no se reinicializa. '
                                    'Mantén el reparto o archiva el libro manualmente.')
            risk_config.save(self.config_path, raw, self.runtime / 'config-history')
            self.config = risk_config.load(self.config_path)
            self._model_cache = (None, None)      # symbols may have changed
            for engine in self.engines.values():
                if engine is not None:
                    engine.risk = self.config.get(engine.market) or engine.risk
            if self.config['auto_start']:
                self.observing = True      # enabling the option connects the data feed now
            return self.state()

    def _missing(self, market):
        if self.config.get('error'):
            return self.config['error']
        if self.config['valid'] and not self.config['valid'][market]['enabled']:
            return f'Mercado {market} deshabilitado en la configuración'
        if self.engine_errors[market]:
            return self.engine_errors[market]
        return 'Reglas del mercado aún no descargadas; espera la primera conexión de datos'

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
                            reason='Bloqueado. El bot opera solo con dinero simulado; ninguna ruta envía órdenes, cancelaciones, '
                                   'transferencias ni retiros a MEXC.'),
                            configured=self.config.get(market) is not None, hold=self.holds[market],
                            engine_error=self.engine_errors[market], symbols=self.symbols(market),
                            decisions=self.decisions[market], decider=self.decider_state(market),
                            forecasts=self.forecasts[market], forecast_log=self.forecast_logs[market].summary(),
                            forecast_recent=self.forecast_logs[market].recent(30),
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
            raw = self.config.get('raw')
            summ, positions = portfolio.summary(self.engines, self.clock(), QUOTE_STALE_SECONDS, self._bars_of, ledger_dir=self.runtime)
            for row in positions:
                row['dust'] = self._is_dust(row['market'], self.engines.get(row['market']), row['symbol'])
            return dict(portfolio=dict(summary=summ, positions=positions, last_sample=self.equity.latest),
                        assets=self.assets(), universe=self.universe_state(), learning=self.learning.view(), settings=self.settings,
                        last_action=getattr(self, 'last_action', None), now=self.clock().isoformat(), release=getattr(self, 'release', RELEASE_TAG),
                        source=self.source, observing=self.observing, last_poll=self.last_poll and self.last_poll.isoformat(),
                        errors=self.poll_errors, config_path=str(self.config_path), config_error=self.config.get('error'),
                        config=raw if isinstance(raw, dict) else risk_config.template(), config_missing=self.config['missing'],
                        auto_start=self.config['auto_start'], policy=policy.DESCRIPTION, model=self.model_status(),
                        candidates=self.candidates_state(),
                        brain=dict(model='MLP congelado de acciones (observador Alpaca, modo consulta)', decides_in_mexc=False,
                                   mexc_deciders={m: self.policy_id(m) for m in MARKETS},
                                   crypto={m: self._brain_ref(m) for m in MARKETS}),
                        inventory=self.inventory(), markets=markets,
                        capabilities=capabilities.table(), docs_checked=capabilities.DOCS_CHECKED,
                        separation='Capital virtual único repartido entre spot y futuros; libros, diarios y resultados separados de Alpaca.')

    def _brain_ref(self, market):
        decider = self._inspect_decider(market)
        selected = self.selection[market]['policy'] == NEURAL
        return dict(version=decider.version if decider else None, symbols=sorted(decider.symbols) if decider else [],
                    role='decide' if selected else ('sombra (solo pronostica; decide ' + policy.VERSION + ')' if decider else None),
                    available=decider is not None, error=self.decider_errors.get(market) if selected else self.shadow_errors.get(market))

    def inventory(self):
        at, cached = self._inventory_cache
        now = self.clock()
        if cached is None or (now - at).total_seconds() >= 60:
            cached = self.collector.inventory()
            self._inventory_cache = (now, cached)
        return cached

    def universe_state(self):
        if self.universe is None:
            return dict(active=False, mode='manual', note='Descubrimiento no activo en este servidor: se usan los símbolos configurados.')
        cov = {m: self._coverage(m) for m in MARKETS}
        return dict(active=self._auto(), mode=self.settings['universe']['mode'], settings=self.settings['universe'], bulk=self.bulk_active,
                    refreshed_at=self.universe.refreshed_at and self.universe.refreshed_at.isoformat(), cached=self.universe.cached,
                    error=self.universe.error, counts=self.universe.counts, source='GET públicos masivos de MEXC (exchangeInfo, ticker 24 h, contract detail/ticker)',
                    rows={m: self.universe.view(m, cov[m]) for m in MARKETS}, observed={m: self.symbols(m) for m in MARKETS},
                    coverage={m: sorted(cov[m]) for m in MARKETS})

    def assets(self):
        """One row per observed symbol: state, reasons, decision, forecast, quote. 'Observed' != 'operable' != 'neural coverage'."""
        out = []
        for market in MARKETS:
            engine = self.engines[market]
            cov = self._coverage(market)
            decider = self._inspect_decider(market)
            entries = self.universe.entries[market] if self.universe else {}
            held = self._held(market)
            for symbol in self.symbols(market):
                row = entries.get(symbol, {})
                decision = self.decisions[market].get(symbol, {})
                quote = engine.quotes.get(symbol) if engine else None
                capacity = None
                if engine and quote and symbol in engine.rules and self.config.get(market):
                    try:
                        capacity = self.entry_capacity(market, engine, symbol, quote)
                    except Exception:      # noqa: BLE001
                        capacity = None
                made = self.forecasts[market].get(symbol) or {}
                operable = bool(row.get('eligible', True)) and capacity is None and quote is not None
                out.append(dict(
                    symbol=symbol, market=market, observed=True, held=symbol in held, operable=operable,
                    status=('residuo no vendible' if symbol in held and self._is_dust(market, engine, symbol) else
                            'posición abierta' if symbol in held else 'operable' if operable else 'observado, no operable'),
                    reasons=list(row.get('reasons') or []) + ([capacity] if capacity else []),
                    volume24=row.get('volume24'), spread_bps=row.get('spread_bps'),
                    neural_covered=symbol in cov, neural_model=decider.version if decider else None,
                    neural_note=None if symbol in cov else 'Sin cobertura: el modelo no se entrenó con este activo',
                    rules_ok=row.get('rules_ok'), rules_reason=row.get('rules_reason'),
                    decision=decision.get('decision'), decision_reasons=decision.get('reasons'), decision_policy=decision.get('policy'),
                    decision_at=decision.get('at'), probabilities=made.get('probabilities'), thresholds=made.get('thresholds'),
                    expires_at=made.get('expires_at'), quote_at=quote and quote.get('received_at'),
                    bid=str(quote['bid']) if quote else None, ask=str(quote['ask']) if quote else None, pinned=row.get('pinned')))
        return out

    # ---- chart, valuation history and network inspection (read-only) ---------------------------------------------
    def chart(self, market, symbol, rng):
        with self.lock:
            if market not in MARKETS or symbol not in set(self.symbols(market)) | self._held(market):
                raise RuleError('Activo no observado en este mercado')
            engine = self.engines[market]
            quote = engine.quotes.get(symbol) if engine else None
            result = chart_mod.build(self.collector.directory, market, symbol, rng, engine, quote, self.clock())
            result['forecasts'] = [dict(t=f['bar_open_time'] + 60_000, p=f['probabilities']) for f in self.forecast_logs[market].items.values()
                                   if f['symbol'] == symbol and f['bar_open_time'] >= result['candles'][0][0]] if result['candles'] else []
            return result

    def equity_series(self, hours):
        with self.lock:
            return dict(points=self.equity.series(hours, now=self.clock()), hours=hours, latest=self.equity.latest,
                        basis='Patrimonio = billetera/efectivo del libro + valoración de salida neta de comisión de cierre; muestras solo con cotizaciones vigentes')

    def inspect(self, market, symbol):
        with self.lock:
            decider = self._inspect_decider(market) if market in MARKETS else None
            if decider is None:
                raise RuleError('No hay modelo cripto cargado para este mercado (spot no tiene candidato)')
            made = self.forecasts[market].get(symbol)
            if not made or 'inputs' not in made:
                known = [f for f in self.forecast_logs[market].items.values() if f['symbol'] == symbol and f['model'] == decider.version]
                made = max(known, key=lambda f: f['bar_open_time']) if known else None
            if made is None:
                raise RuleError((self.forecasts[market].get(symbol) or {}).get('reason') or f'Sin pronóstico registrado para {symbol}')
            selected = self.selection[market]['policy'] == NEURAL
            return dict(market=market, symbol=symbol, model=decider.describe(), role='decide' if selected else 'sombra', forecast=made,
                        network=decider.inspect(made), inference_only=True,
                        note='Valores reales de la inferencia registrada; no hay entrenamiento ni animación inventada en esta vista.')

    def decider_state(self, market):
        item = dict(self.selection[market])
        if item['policy'] == RULES:
            return dict(item, id=policy.VERSION, label='Reglas experimentales mexc-rules-v1 (sin probabilidades)', loaded=True,
                        error=None, validated=False)
        decider = self._decider(market)
        return dict(item, id=self.policy_id(market), label=f'Candidato neuronal cripto {item.get("version")} (experimental, no validado)',
                    loaded=decider is not None, error=self.decider_errors.get(market), model=decider and decider.describe())

    def candidates_state(self):
        out = {}
        for market in MARKETS:
            rows = []
            for c in candidate.candidates(self.models_dir, market):
                rows.append({k: c.get(k) for k in ('version', 'status', 'base_version', 'created_at', 'thresholds', 'horizon_minutes',
                                                   'symbols', 'summary', 'limitations', 'validated', 'experimental', 'artifacts',
                                                   'selection_sha256', 'sealed_test_sha256', 'versions', 'code_sha256', 'origin', 'decision', 'comparison',
                                                   'thresholds_frozen', 'test_sealed')}
                            | dict(selected=self.selection[market].get('version') == c['version']
                                   and self.selection[market]['policy'] == NEURAL))
            out[market] = rows
        return out

    def model_status(self):
        """Neural model state per market (cached 120 s; reads journal line counts)."""
        at, cached = self._model_cache
        now = self.clock()
        if cached is not None and (now - at).total_seconds() < 120:
            return cached
        result = {m: neural.status(self.collector.directory, self.models_dir, m, self.symbols(m)) for m in MARKETS}
        self._model_cache = (now, result)
        return result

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
        return dict(symbol=r.symbol, order_types=list(r.order_types), qty_step=str(r.qty_step), min_qty=str(r.min_qty), price_decimals=r.price_decimals,
                    min_quote=str(r.min_quote), maker_fee=str(r.maker_fee), taker_fee=str(r.taker_fee), online=r.online)
    return dict(symbol=r.symbol, contract_size=str(r.contract_size), price_unit=str(r.price_unit), vol_unit=str(r.vol_unit),
                min_vol=str(r.min_vol), max_leverage=r.max_leverage, mmr=str(r.mmr), maker_fee=str(r.maker_fee),
                taker_fee=str(r.taker_fee), detail_taker_fee=str(r.detail_taker_fee), api_allowed=r.api_allowed, enabled=r.enabled)


def _rows(db, sql, keys):
    return [dict(zip(keys, row)) for row in db.execute(sql)]
