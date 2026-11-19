"""One cache/worker, explicit activation and browser-session ownership."""
import copy
import hashlib
import threading
import time
from pathlib import Path

from broker.alpaca_paper import PaperError, number
from execution.accounting_lock import contexto_datos
from multiasset.provider import instant
from neural_view.model import Inspector
from research.predictive.features import TARGETS
from .profile import PROFILE, session_profile
from .policy import VERSION, validation_status


class IntegratedService:
    def __init__(self, audit, observer=None, consultation=None, engine=None, inspector=None,
                 clock=None, monotonic=time.monotonic, registry=None, configuration=None, workspace=None, operations_locked=None):
        self.audit, self.observer, self.consultation, self.engine = audit, observer, consultation, engine
        # When set (production with MEXC as operating platform), Alpaca stays read-only: no new entries or exits.
        self.operations_locked = operations_locked
        self.inspector = inspector
        self.clock = clock or (lambda: __import__('datetime').datetime.now(__import__('datetime').timezone.utc))
        self.monotonic = monotonic
        self.registry = registry
        self.configuration=configuration
        self.workspace=workspace
        self.learning_job=dict(state='idle',action=None,version=None)
        self.learning_thread=None
        self.lock = threading.RLock()
        self.stop_event, self.wake = threading.Event(), threading.Event()
        self.thread = None
        self.owner = None
        self.heartbeat = None
        self.last_error = None
        self.preflight_result = []
        self.preflight_at = None
        self.execution = None
        self.finance = None
        self.neural = None
        self.last_cycle = None
        self.auth_valid = lambda _: False
        if self.engine:self.engine.browser_entry_guard=self._browser_entry_guard
        self.audit.event('startup', dict(entries_enabled=False, activation='manual_required'))

    def start_worker(self):
        if self.observer:
            self.observer.start_worker()
        if self.thread is None:
            self.thread = threading.Thread(target=self._loop, daemon=True, name='integrated-paper')
            self.thread.start()

    def touch(self, token):
        with self.lock:
            if self.owner == token:
                self.heartbeat = self.monotonic()

    def _owner(self, token):
        if self.owner is not None and self.owner != token and self.auth_valid(self.owner):
            raise PaperError('Operaciones pertenecen a otra sesión autenticada')

    def _browser_entry_guard(self):
        if not self.owner or self.heartbeat is None or self.monotonic()-self.heartbeat>90 or not self.auth_valid(self.owner) or self.stop_event.is_set():
            self.engine.entries=False
            raise PaperError('Sesión autenticada ausente o caducada antes del envío; nuevas compras pausadas')

    def _checks(self):
        checks = []
        if self.learning_job['state']=='running':
            checks.append(dict(name='Aprendizaje manual',ok=False,detail='Espera a que finalice el trabajo de análisis antes de activar operaciones'))
        def check(name, callback):
            try:
                detail = callback()
                checks.append(dict(name=name, ok=True, detail=detail or 'Correcto'))
                return detail
            except Exception as e:
                # Never serialize transport/OS exception bodies or credentials.
                detail = str(e) if isinstance(e, PaperError) else 'No disponible; revisar configuración o registro local'
                checks.append(dict(name=name, ok=False, detail=detail))
        engine = self.engine
        if self.configuration:checks.extend(copy.deepcopy(self.configuration))
        if engine is None:
            if not self.configuration:
                checks.extend([dict(name='Credenciales PAPER',ok=False,detail='Credenciales ausentes; configurar archivo privado existente'),
                    dict(name='Libro independiente',ok=False,detail='Libro sin preparar; ejecutar prepare-account mediante copia consistente')])
        else:
            check('Endpoint y cuenta PAPER', lambda: engine.provider.account() and 'Endpoint paper fijo; UUID y estado de cuenta verificados')
            account_ok=checks[-1]['ok']
            check('Otro escritor activo',engine.check_writer)
            writer_ok=checks[-1]['ok']
            if account_ok and writer_ok:
                if not engine.session:check('Conciliación GET',lambda:engine.begin(engine.config.account_id) or 'Órdenes, FILL, efectivo y posiciones conciliados')
                else:check('Conciliación GET',lambda:engine._sync() and 'Evidencia GET coherente')
            if engine.last_snapshot:
                check('Libro conciliado sin bloqueo persistente',lambda:engine.book.ready())
                def protections():
                    issues=engine.protection_issues(engine.book.report())
                    if issues:raise PaperError('; '.join(issues))
                    return 'Protecciones verificadas; stop DAY fraccionario vence al cierre. TP/tiempo fraccionarios son locales.'
                check('Protección de posiciones gestionadas',protections)
                if engine.policy_status().get('mode')=='experimental_paper':
                    from .trial import reference_inventory
                    reference=reference_inventory(engine.book.report(),engine.policy_status())
                    checks.append(dict(name='SPY exclusivamente como referencia',
                        ok=not reference.get('qty') or number(reference['qty'])==0 or reference['exempt_from_owned_protection'],
                        detail=reference['notice']))
                check('Efectivo y reservas, sin margen',lambda:engine._risk(engine.last_snapshot))
                check('Mercado y reloj', lambda: self._market_check())
            else:
                checks.append(dict(name='Conciliación',ok=False,detail='Pendiente o inconsistente; revisar GET y bloqueo del escritor sin borrar movimientos'))
            self.finance=engine.status()
        if self.observer is None:
            checks.append(dict(name='Datos auténticos recientes', ok=False, detail='Observador paper no configurado'))
        else:
            def fresh():
                state = self.observer.state()
                snap = state['model_observation']
                received = snap['metadata'].get('last_received_at')
                age = None if received is None else (self.clock()-instant(received)).total_seconds()
                if not snap['enabled'] or snap['metadata'].get('last_error') or age is None or not 0 <= age <= 90:
                    raise PaperError('Inicia observación y espera datos auténticos recientes (máximo 90 s)')
                if snap['mode'] == 'software_test_fixture' and (engine is None or not engine.provider.synthetic):
                    raise PaperError('Datos sintéticos no pueden habilitar cuenta conectada')
                return 'Barras cerradas recibidas; seguimiento REST por minuto'
            check('Datos auténticos recientes', fresh)
        policy=engine.policy_status() if engine else dict(authorized=False,reason='Requiere motor y validación independiente de la política '+VERSION)
        checks.append(dict(name='Estrategia autorizada para comprar',ok=policy['authorized'],detail=policy['reason']))
        for c in checks:
            c['resolution']='Cumplido' if c['ok'] else c['detail']
        self.preflight_result = checks
        self.preflight_at=self.monotonic()
        return checks

    def _market_check(self):
        snap = self.engine.last_snapshot
        clock = snap['clock']
        age = abs((self.clock()-instant(clock['timestamp'])).total_seconds())
        if clock.get('is_open') is not True or age > 30 or self.clock() >= instant(clock['next_close']):
            raise PaperError('Mercado cerrado o reloj no reciente; no se encolan entradas')
        return 'Sesión regular abierta'

    def control(self, kind, token, key):
        owner_hash = hashlib.sha256(token.encode()).hexdigest()
        # Pause is visible to the in-flight final network guard before the
        # HTTP request waits for the service/engine mutex.
        if kind in {'pause','stop','pause_observation'} and self.engine and self.owner == token:
            self.engine.entries = False
            self.engine.book.request_pause()
        with self.lock:
            if self.stop_event.is_set():
                raise PaperError('Servidor en cierre; no admite nueva activación')
            if kind in {'start','manage'} and self.learning_job['state']=='running':
                raise PaperError('Espera a que finalice el trabajo de análisis antes de activar operaciones')
            if kind not in {'observe', 'pause_observation', 'preflight', 'start', 'manage', 'pause', 'stop'}:
                raise PaperError('Control desconocido')
            if kind in {'start','manage'} and self.operations_locked:
                self.audit.event('control_blocked', dict(action=kind, reason=self.operations_locked))
                raise PaperError(self.operations_locked)
            self._owner(token)
            def perform():
                try:
                    if kind == 'observe':
                        if self.observer is None:
                            raise PaperError('Configura credenciales paper para iniciar observación auténtica')
                        self.observer.start()
                    elif kind=='pause_observation':
                        if self.observer is None:raise PaperError('Observador no configurado')
                        if self.engine and self.engine.entries:self.engine.pause()
                        self.observer.pause();self.preflight_result=[]
                    elif kind in {'preflight', 'start','manage'}:
                        with contexto_datos(self.engine.book.path.parent) if self.engine else _null():
                            checks = self._checks()
                        if kind=='manage':
                            essential={'Endpoint y cuenta PAPER','Otro escritor activo','Conciliación GET','Libro conciliado sin bloqueo persistente'}
                            if not essential.issubset({c['name'] for c in checks if c['ok']}):raise PaperError('Gestión bloqueada: falta cuenta, exclusividad o conciliación actual')
                            if not self.engine or not self.engine.session or not self.engine.last_snapshot:
                                raise PaperError('Gestión bloqueada: requiere cuenta, escritor exclusivo y conciliación GET coherente')
                            with contexto_datos(self.engine.book.path.parent):self.engine.book.ready()
                            self.engine.management=True;self.engine.pause()
                            self.owner,self.heartbeat=token,self.monotonic()
                            self.audit.event('manual_exit_management',dict(entries_enabled=False,spy_managed=False))
                            self.wake.set()
                        elif kind == 'start':
                            if not all(c['ok'] for c in checks):
                                raise PaperError('Inicio bloqueado: '+ '; '.join(c['name']+': '+c['detail'] for c in checks if not c['ok']))
                            with contexto_datos(self.engine.book.path.parent):
                                self.engine.enable(self.engine.config.account_id)
                            self.owner, self.heartbeat = token, self.monotonic()
                            self.audit.event('manual_paper_activation', dict(profile=session_profile(self.engine.policy_status())['version'], owner=owner_hash,
                                policy=self.engine.policy_status(), strategy_validated=self.engine.policy_status().get('strategy_validated')))
                            self.wake.set()
                    elif kind == 'pause':
                        if self.engine and self.engine.session:
                            self.engine.pause()
                        self.audit.event('pause_entries', dict(management_retained=bool(self.engine and self.engine.management)))
                    else:
                        if self.engine and self.engine.session:
                            self.engine.close()
                        self.preflight_result=[]
                        self.owner = None
                        self.audit.event('stop', dict(positions_closed=False, orders_canceled=False,
                            native_protection_retained=True, management_stopped=True))
                    return dict(ok=True, action=kind, checks=copy.deepcopy(self.preflight_result),
                        management=bool(self.engine and self.engine.management),
                        entries_enabled=bool(self.engine and self.engine.entries))
                except PaperError as e:
                    self.audit.event('control_blocked', dict(action=kind, reason=str(e)))
                    return dict(ok=False, action=kind, error=str(e), checks=copy.deepcopy(self.preflight_result), entries_enabled=False)
                except Exception:
                    # Durable logging failure or unexpected exception always disarms.
                    if self.engine:
                        self.engine.entries = False
                    raise
            return self.audit.action(key, owner_hash, kind, perform)

    def lost_session(self, token):
        with self.lock:
            if token == self.owner and self.engine and self.engine.session:
                self.engine.pause()
                self.owner = None
                self.audit.event('browser_session_lost', dict(entries_enabled=False, management_retained=True))

    def tick(self):
        with self.lock:
            engine = self.engine
            if engine and engine.session:
                if self.owner and (not self.auth_valid(self.owner) or self.monotonic()-self.heartbeat > 90):
                    self.lost_session(self.owner)
                try:
                    signals = {}
                    if self.observer:
                        state = self.observer.state()['model_observation']
                        for row in state.get('rows', []):
                            p = row.get('prediction')
                            if p and not p.get('stale') and p.get('p_net') is not None:
                                signals[row['symbol']] = dict(observed_at=p['issued_at'],valid_until=p.get('valid_until'),
                                    deteriorated=p['p_net'] < .5,probability_net=p['p_net'],
                                    model_sha256=state.get('model_sha256'),quality_ok=True)
                        received = state['metadata'].get('last_received_at')
                        if engine.entries and (not received or state['metadata'].get('last_error')
                                or not 0 <= (self.clock()-instant(received)).total_seconds() <= 90):
                            engine.pause()
                            self.audit.event('stale_data_pause', dict(management_retained=True))
                    self.execution = engine.cycle(signals)
                    self.last_error = None
                except Exception as e:
                    engine.entries = False
                    self.last_error = str(e) if isinstance(e, PaperError) else 'Fallo de ejecución; entradas pausadas'
                    self.audit.event('execution_error', dict(reason=self.last_error))
                try:
                    self.finance = engine.status()
                except Exception:
                    self.last_error = 'Libro contable no disponible; entradas apagadas'
                    engine.entries = False
            self._neural_cache()
            self.last_cycle = self.clock().isoformat()

    def _neural_cache(self):
        if not self.observer or not self.inspector:
            return
        source = self.observer.source
        if not source.journal:
            return
        with source.fetch_lock:
            snap = source.snapshot(self.observer.enabled, self.observer.error is not None)
            samples = {}
            for row in snap['rows']:
                p = row.get('prediction')
                sample = dict(status='absent', reason='Sin vector registrado', prediction=None, outcome=None, trace=None, stale=True)
                if p and p.get('feature_values') is not None:
                    trace = self.inspector.trace(p['feature_values'])
                    for target, field in [('up_5m','p_up_5m'), ('net_positive','p_net')]:
                        if abs(trace['targets'][target]['calibrated']-p[field]) > 1e-12:
                            raise PaperError('Traza neuronal no coincide con pronóstico registrado')
                    sample.update(status=p.get('outcome', {}).get('status','pending'), prediction=p,
                        trace=trace, outcome=p.get('outcome'), original=p['feature_values'],
                        reason='Cálculo real de vector registrado; fecha y caducidad explícitas', stale=p.get('stale', True))
                samples[row['symbol']] = sample
            self.neural = dict(model=self.inspector.metadata(), samples=samples, alternatives={}, policy='NO OPERAR',
                capture=dict(available=True, cut=snap['metadata']['last_received_at'], no_live_updates=False,
                    journal_head=source.journal.previous, authentic=source.authenticity=='provider_market_data',
                    verified=True, exploratory=False))
            self.candidate_analysis = {}
            if self.registry:
                for symbol,s in samples.items():
                    if s.get('original') is None:continue
                    analysis=self.registry.infer(s['original'])
                    if analysis:
                        analysis.update(issued_at=self.clock().isoformat(),source_signal_time=s['prediction']['signal_time'],
                            retrospective_reanalysis=True,usable_for_trading=False,source_stale=s['stale'])
                        self.audit.record_analysis(analysis['version']+':'+symbol+':'+s['prediction']['signal_time'],analysis)
                        self.candidate_analysis[symbol]=analysis

    def state(self):
        with self.lock:
            observed = self.observer.state() if self.observer else None
            archived = self.consultation.state() if self.consultation else None
            policy=self.engine.policy_status() if self.engine else dict(version=VERSION,authorized=False,reason='Motor sin configurar')
            return dict(profile=session_profile(policy), operations=dict(
                running=bool(self.engine and self.engine.management), entries_enabled=bool(self.engine and self.engine.entries),
                owner_present=self.owner is not None, automatic_restart=False, last_error=self.last_error, locked=self.operations_locked,
                account_suffix=self.engine.config.account_id[-6:] if self.engine else None),
                policy=self.engine.policy_status() if self.engine else dict(version=VERSION,authorized=False,reason='Motor sin configurar'),
                can_start=bool(self.preflight_result and self.preflight_at is not None and self.monotonic()-self.preflight_at<=90 and all(c['ok'] for c in self.preflight_result)),
                preflight=copy.deepcopy(self.preflight_result), finance=copy.deepcopy(self.finance),
                environment='software_test_fixture' if self.engine and self.engine.provider.synthetic else 'alpaca_paper',
                candidate_analysis=copy.deepcopy(getattr(self,'candidate_analysis',{})),
                execution=copy.deepcopy(self.execution), observation=observed,
                archive=archived, neural_explorer=copy.deepcopy(self.neural) or (archived or {}).get('neural_explorer'),
                activity=self.audit.recent(), last_cycle=self.last_cycle,
                learning=dict(self.registry.state() if self.registry else dict(state='recopilando', active_model='congelado / NO OPERAR'),job=copy.deepcopy(self.learning_job)),
                notice='Detener conserva posiciones, órdenes pendientes y protecciones del proveedor; termina gestión local. '
                    'Pausar conserva salidas locales. Cerrar navegador pausa entradas tras 90 s. Reinicio exige activación manual.')

    def workspace_state(self):
        if self.workspace is None:
            return dict(available=False,reason='Inventario de informes no configurado en este servidor.')
        return dict(self.workspace.snapshot(),available=True)

    def learning_action(self, action, identity, token, key):
        """Explicit UI equivalent of existing offline commands; no automatic trading promotion."""
        if action not in {'train','promote','rollback'}:
            raise PaperError('Acción de aprendizaje desconocida')
        with self.lock:
            self._owner(token)
            if not self.registry or not self.workspace:
                raise PaperError('Registro de aprendizaje no configurado')
            if self.stop_event.is_set() or self.learning_job['state']=='running':
                raise PaperError('Trabajo ya activo o servidor en cierre')
            if self.engine and (self.engine.entries or self.engine.management):
                raise PaperError('Detén las operaciones antes de cambiar o entrenar el análisis; la observación puede continuar')
            try:
                manifest=self.workspace.manifest(identity) if action=='train' else None
            except (ValueError,OSError):
                raise PaperError('Selecciona un manifiesto histórico elegible del catálogo local') from None
            def perform():
                self.learning_job=dict(state='running',action=action,version=identity,started_at=self.clock().isoformat())
                self.audit.event('manual_learning_started',dict(action=action,version=identity,trading_policy_changed=False))
                def work():
                    try:
                        if action=='train':
                            self.registry.train(manifest)
                        else:
                            with self.lock:
                                self.registry.promote(identity) if action=='promote' else self.registry.rollback()
                        with self.lock:
                            self.learning_job.update(state='done',finished_at=self.clock().isoformat(),error=None)
                            self.audit.event('manual_learning_done',dict(action=action,version=identity,trading_policy_changed=False))
                    except Exception:
                        with self.lock:
                            self.learning_job.update(state='failed',finished_at=self.clock().isoformat(),error='Trabajo no completado; revisa manifiesto, datos elegibles e informe local. No se habilitan compras.')
                            self.audit.event('manual_learning_failed',dict(action=action,version=identity,trading_policy_changed=False))
                    finally:
                        self.workspace.invalidate()
                self.learning_thread=threading.Thread(target=work,daemon=False,name='manual-analysis-job')
                self.learning_thread.start()
                return dict(ok=True,action=action,job=copy.deepcopy(self.learning_job))
            return self.audit.action(key,hashlib.sha256(token.encode()).hexdigest(),'learning-'+action,perform)

    def history(self, symbol):
        if self.observer:
            return self.observer.history(symbol)
        if self.consultation:
            return self.consultation.history(symbol)
        raise KeyError(symbol)

    def _loop(self):
        next_cycle=0
        while not self.stop_event.is_set():
            try:
                with self.lock:
                    if self.owner and (not self.auth_valid(self.owner) or self.monotonic()-self.heartbeat>90):
                        self.lost_session(self.owner)
                if self.monotonic()>=next_cycle:
                    self.tick()
                    next_cycle=self.monotonic()+60
            except Exception:
                if self.engine:
                    self.engine.entries = False
                self.last_error = 'Registro o datos no disponibles; operaciones de entrada apagadas'
            if self.wake.wait(5):next_cycle=0
            self.wake.clear()

    def close(self):
        self.stop_event.set(); self.wake.set()
        if self.learning_thread:
            self.learning_thread.join(timeout=25)
            if self.learning_thread.is_alive():
                raise PaperError('Análisis manual aún activo; espera a que termine antes de cerrar el proceso')
        if self.thread:
            self.thread.join(timeout=25)
            if self.thread.is_alive():
                raise PaperError('Trabajador aún activo; mantener proceso hasta terminar GET acotado')
        if self.engine and self.engine.session:
            self.engine.close()
        if self.observer:
            self.observer.close()
        if self.consultation:
            self.consultation.close()


from contextlib import nullcontext as _null
