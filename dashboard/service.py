"""One paused-by-default worker and one cache for every connected screen."""
import copy
import threading
import time
from collections import Counter, deque
from datetime import timezone

from broker.alpaca_paper import PaperError
from dashboard.sources import empty_finance, utcnow
from multiasset.provider import instant


class AnalysisService:
    def __init__(self, source, settings, initial=None, clock=utcnow, interval=None):
        self.source, self.settings, self.clock = source, settings, clock
        self.interval = settings.interval if interval is None else interval
        if self.interval < 60:
            raise PaperError('El intervalo de consulta debe ser al menos 60 s')
        if settings.reviewed or len(settings.pending) != 7:
            raise PaperError('Este panel exige los siete límites pendientes y reviewed=false')
        self.lock = threading.RLock()
        self.wake, self.stopping = threading.Event(), threading.Event()
        self.enabled, self.refreshing = False, False
        self.data, self.error = initial, None
        self.last_checked = None
        self.events = deque(maxlen=60)
        self.refresh_count, self.generation = 0, 0
        self.thread = None
        self.event('info', 'Panel de consulta listo. Compras apagadas.')

    def event(self, kind, message):
        with self.lock:
            self.events.appendleft(dict(at=self.clock().isoformat(), kind=kind, message=message))

    def start_worker(self):
        with self.lock:
            if self.thread is None:
                self.thread = threading.Thread(target=self._loop, name='dashboard-analysis', daemon=True)
                self.thread.start()

    def start(self):
        with self.lock:
            if not self.enabled:
                self.enabled = True
                self.generation += 1
                self.event('info', 'Actualización del análisis iniciada. No habilita compras.')
                self.wake.set()

    def pause(self):
        with self.lock:
            self.enabled = False
            self.generation += 1
            self.event('info', 'Actualización pausada. No cancela órdenes ni modifica posiciones o protecciones.')
            self.wake.set()

    def refresh_once(self):
        with self.lock:
            if not self.enabled or self.refreshing or self.stopping.is_set():
                return False
            self.refreshing = True
            generation = self.generation
        def cancelled():
            with self.lock:
                return not self.enabled or self.generation != generation or self.stopping.is_set()
        try:
            data = self.source.fetch(cancelled)
            with self.lock:
                if cancelled():
                    return False
                self.data, self.error = data, None
                self.last_checked = self.clock().isoformat()
                self.refresh_count += 1
                self.event('info', 'Observación recibida. Fuente: '+data['source'])
            return True
        except Exception:
            with self.lock:
                if not cancelled():
                    # No third-party text, config paths or secret-bearing traceback.
                    self.error = 'No se pudo actualizar. Se conserva la última observación, marcada como no actual.'
                    self.event('error', self.error)
            return False
        finally:
            with self.lock:
                self.refreshing = False

    def _loop(self):
        while not self.stopping.is_set():
            if self.enabled:
                self.refresh_once()
            self.wake.wait(self.interval if self.enabled else None)
            self.wake.clear()

    def close(self):
        self.stopping.set()
        self.pause()
        self.wake.set()
        if self.thread:
            self.thread.join(timeout=2)

    def state(self):
        with self.lock:
            now = self.clock()
            data = self.data
            analysis = {} if data is None else data['analysis']
            origin = self.source.origin if data is None else data['origin']
            age = None if not analysis else (now-instant(analysis['observed_at'])).total_seconds()
            stale = origin != 'live' or age is None or age < -5 or age > self.settings.quote_max_age or self.error is not None
            ranking = analysis.get('ranking', [])
            counts = Counter(r['decision'] for r in ranking)
            finance = empty_finance() if data is None else copy.deepcopy(data['finance'])
            finance['stale'] = (not finance['verified'] or stale or
                (now-instant(finance['observed_at'])).total_seconds() > self.settings.quote_max_age)
            return copy.deepcopy(dict(server_time=now.isoformat(), origin=origin,
                source=None if data is None else data['source'], note=None if data is None else data['note'],
                observed_at=analysis.get('observed_at'), checked_at=self.last_checked, age_seconds=age,
                stale=stale, error=self.error, ranking=ranking, universe=list(self.settings.universe),
                counts={k:counts[k] for k in ['candidato','esperar','descartar']},
                market=analysis.get('market'), finance=finance, events=list(self.events),
                refresh=dict(enabled=self.enabled, in_progress=self.refreshing, interval_seconds=self.interval,
                             source_origin=self.source.origin, count=self.refresh_count),
                risk=dict(entries_enabled=False, pending_limits=list(self.settings.pending),
                    protection='SPY: protección pendiente. Este panel no modifica el bloqueo ni sus protecciones.',
                    orders_supported=False)))

    def history(self, symbol):
        if symbol not in self.settings.universe:
            raise KeyError(symbol)
        with self.lock:
            rows = [] if self.data is None else self.data['histories'].get(symbol, [])
            state = self.state()
            return dict(symbol=symbol, available=bool(rows), bars=copy.deepcopy(rows),
                        source=state['source'], origin=state['origin'], observed_at=state['observed_at'],
                        stale=state['stale'], adjustment='all',
                        reason=None if rows else 'La captura no incluye la serie histórica. No se reconstruye a partir de promedios o cotizaciones.')
