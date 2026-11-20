"""Persistent learning loop: collect -> known outcomes -> prepare -> batch training -> calibration -> comparison -> version selection.

Runs in its own daemon thread; the heavy training runs in a SEPARATE low-priority process (mexc.trainer) so observation
and the management of open positions are never blocked. Everything is recorded under runtime/mexc/learning:

  state.json      what the loop is doing now and what happened last (shown on the dashboard)
  runs.jsonl      one line per finished run (append-only)
  registry.json   every package: published / rejected / insufficient data, with reasons, and the current published version
  examined.json   latest timestamp covered by an already examined sealed test (those rows are never a test again)
  runs/<stamp>/   progress.json and result.json of each run

Resource budget (settings, all owner-editable): bars requested per cycle, minimum hours between runs, training timeout,
rows cap (memory), BLAS threads. Training happens only with enough NEW data and never promises improvement: when no
candidate meets the published criteria the current model/policy stays as it is and the reason is shown.
"""
import json
import os
import subprocess
import sys
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import backfill, candidate, neural, trainer
from .public import PublicClient

DEFAULTS = dict(enabled=True, cycle_seconds=60, backfill_requests_per_cycle=24, min_interval_hours=6, train_timeout_seconds=1800,
                max_rows=trainer.MAX_ROWS, threads=1, history_days=30)
ROOT = Path(__file__).resolve().parents[1]


def merge_settings(raw):
    out = dict(DEFAULTS)
    for key, value in (raw or {}).items():
        if key not in DEFAULTS:
            raise ValueError(f'Ajuste de aprendizaje desconocido: {key}')
        if key == 'enabled':
            if not isinstance(value, bool):
                raise ValueError('enabled debe ser verdadero o falso')
        else:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError(f'{key} debe ser un número positivo')
        out[key] = value
    limits = dict(cycle_seconds=(10, 3600), backfill_requests_per_cycle=(0, 200), min_interval_hours=(0.05, 168),
                  train_timeout_seconds=(60, 14400), max_rows=(20_000, 1_000_000), threads=(1, 8), history_days=(7, 30))
    for key, (low, high) in limits.items():
        if not low <= out[key] <= high:
            raise ValueError(f'{key} debe estar entre {low} y {high}')
    return out


def _now():
    return datetime.now(timezone.utc)


class LearningManager:
    def __init__(self, directory, data_dir, models_dir, clock=_now, settings=None, spawn=True, client=None):
        self.dir, self.data_dir, self.models_dir, self.clock = Path(directory), Path(data_dir), Path(models_dir), clock
        self.settings = merge_settings(settings)
        self.spawn, self.client = spawn, client
        self.lock = threading.RLock()
        self.job = None                   # dict(market, proc|thread, run_dir, started)
        self.on_published = None          # callback(market, version)
        self.stop_event = threading.Event()
        self.wake = threading.Event()      # set when the owner starts observation: the loop reacts at once, not after a full cycle
        self.thread = None
        self.gate = None                  # callable -> bool: the loop works only while the owner's observation is on
        self.command = [sys.executable, '-B', '-X', 'utf8', '-m', 'mexc.trainer']
        self.platform = 'MEXC'              # shown in the waiting phase; OKX DEMO sets its own label
        self.state = self._read('state.json', dict(runs=0, last_run=None, stages=[], backfill={}, next_attempt_at={}))
        self._recover()

    def _recover(self):
        """Start-up recovery: an interrupted run is recorded as such; a test it already consumed is registered; legacy tests are seeded."""
        previous = self.state.get('running')
        self.state['running'] = None
        self.dir.mkdir(parents=True, exist_ok=True)
        for market in ('futures', 'spot'):
            trainer.seed_examined(self.dir, self.models_dir, market)
        found = trainer.recover_interrupted(self.dir, self.models_dir)
        if previous or found:
            brief = dict(market=(previous or {}).get('market') or (found[0]['market'] if found else None), status='interrumpido',
                         finished_at=self.clock().isoformat(), started_at=(previous or {}).get('started_at'), version=found[0]['version'] if found else None,
                         reason='El servidor se cerró o el proceso terminó antes de completar el entrenamiento. '
                                + ('Su prueba sellada ya se había evaluado: queda registrada como examinada y no se reutiliza.'
                                   if any(f['sealed_test_evaluated'] for f in found) else 'No llegó a evaluar ninguna prueba sellada: no se consumió evidencia.'),
                         recovered=found)
            self.state['last_run'] = brief
            self.state['runs'] = self.state.get('runs', 0) + 1
            with open(self.dir / 'runs.jsonl', 'a', encoding='utf-8') as handle:
                handle.write(json.dumps(brief, default=str) + '\n')
            self._save()

    # ---- persistence ---------------------------------------------------------------------------------------
    def _read(self, name, default):
        try:
            return json.loads((self.dir / name).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return default

    def _save(self):
        trainer._write(self.dir / 'state.json', self.state)

    def registry(self):
        return self._read('registry.json', dict(futures=dict(versions=[], published=None), spot=dict(versions=[], published=None)))

    def _registry_add(self, market, entry, publish):
        reg = self.registry()
        reg.setdefault(market, dict(versions=[], published=None))
        reg[market]['versions'] = [v for v in reg[market]['versions'] if v['version'] != entry['version']] + [entry]
        if publish:
            reg[market]['published'] = entry['version']
        trainer._write(self.dir / 'registry.json', reg)

    def published(self, market):
        return self.registry().get(market, {}).get('published')

    # ---- lifecycle -----------------------------------------------------------------------------------------
    def start(self, observed_getter):
        if self.thread is None:
            self.observed_getter = observed_getter
            self.thread = threading.Thread(target=self._loop, name='mexc-learning', daemon=True)
            self.thread.start()

    def close(self):
        self.stop_event.set()
        self.wake.set()
        if self.thread:
            self.thread.join(10)
        with self.lock:
            job = self.job
            if job and job.get('proc') and job['proc'].poll() is None:
                job['proc'].terminate()       # normal termination request; the run is recorded as interrupted on next start
                try:
                    job['proc'].wait(15)
                except subprocess.TimeoutExpired:
                    pass

    def _loop(self):
        while True:                      # first cycle immediately, so the dashboard has a real status from the start
            try:
                self.step()
            except Exception as error:      # noqa: BLE001 - shown on the dashboard, never raised into trading
                self.state['error'] = f'{type(error).__name__}: {error}'
                self._save()
            self.wake.wait(self.settings['cycle_seconds'])
            self.wake.clear()
            if self.stop_event.is_set():
                break

    def kick(self):
        self.wake.set()

    # ---- one cycle -----------------------------------------------------------------------------------------
    def step(self, now=None, observed=None):
        now = now or self.clock()
        observed = observed or self.observed_getter()
        with self.lock:
            self.state['error'] = None
            self.state['last_cycle_at'] = now.isoformat()
            self.state['next_cycle_at'] = (now + timedelta(seconds=float(self.settings['cycle_seconds']))).isoformat()
            self.state['enabled'] = self.settings['enabled']
            if not self.settings['enabled']:
                self.state['phase'] = 'desactivado'
                self.state['wait_reason'] = 'Aprendizaje automático desactivado en el presupuesto de recursos'
                self._save()
                return
            self._poll_job(now)
            if self.gate is not None and not self.gate() and self.job is None:
                self.state['phase'] = f'en espera: la observación {self.platform} no está iniciada'
                self.state['wait_reason'] = 'El ciclo se conecta al pulsar «Iniciar observación»: no se descargan datos ni se entrena antes'
                self._save()
                return
            self.state['wait_reason'] = None
            if self.job is None:
                self._collect(now, observed)
                launched = False
                for market in ('futures', 'spot'):
                    if self._should_train(market, observed.get(market, []), now) and not launched:
                        self._launch(market, now)
                        launched = True
            else:
                self.state.setdefault('markets', {}).setdefault(self.job['market'], {}).update(state='entrenando', reason='Entrenamiento en curso en un proceso aparte')
            self.state['phase'] = self._phase()
            self.state['budget'] = dict(self.settings)
            self._save()

    def _phase(self):
        if self.job:
            return f'entrenando {self.job["market"]}: {self._progress().get("stage", "preparar_datos")}'
        return 'recopilando datos y esperando datos nuevos suficientes'

    def _progress(self):
        try:
            return json.loads((Path(self.job['run_dir']) / 'progress.json').read_text(encoding='utf-8'))
        except (OSError, ValueError, TypeError, KeyError):
            return {}

    # ---- 1. collect ----------------------------------------------------------------------------------------
    def _collect(self, now, observed):
        budget = int(self.settings['backfill_requests_per_cycle'])
        if budget <= 0 or self.client is None:
            return
        done = {}
        for symbol in observed.get('futures', []):
            if budget <= 0:
                break
            try:
                got = backfill.incremental(self.client, self.data_dir, symbol, now, days=int(self.settings['history_days']),
                                           max_requests=budget, pause=0.25)
            except Exception as error:      # noqa: BLE001 - public API hiccup: retry next cycle
                self.state['backfill'][symbol] = dict(error=str(error), at=now.isoformat())
                continue
            budget -= got['requests']
            done[symbol] = dict(added=got['added'], complete=got['complete'], at=now.isoformat(),
                                last=got['last'] and datetime.fromtimestamp(got['last'], timezone.utc).isoformat())
        self.state['backfill'].update(done)

    # ---- 2/3. trigger --------------------------------------------------------------------------------------
    def fresh_bars(self, market, symbols, until_ms):
        """Cheap count of stored bars newer than the last examined test (the material of the next sealed test)."""
        total = 0
        for symbol in symbols:
            seen = set()
            for source in ('bars', 'backfill') if market == 'futures' else ('bars',):
                folder = self.data_dir / market / source / symbol
                if not folder.exists():
                    continue
                day = datetime.fromtimestamp((until_ms or 0) / 1000, timezone.utc).date().isoformat()
                for path in sorted(folder.glob('*.jsonl')):
                    if path.stem < day:
                        continue
                    for line in path.read_text(encoding='utf-8').splitlines():
                        if line:
                            t = json.loads(line)['open_time']
                            if until_ms is None or t > until_ms:
                                seen.add(t)
            total += len(seen)
        return total

    def _should_train(self, market, symbols, now):
        st = self.state.setdefault('markets', {}).setdefault(market, {})
        st.update(symbols=len(symbols), checked_at=now.isoformat())
        if not symbols:
            st.update(state='sin_simbolos', reason='No hay símbolos observados en este mercado', next_attempt_at=None)
            return False
        until = trainer.examined_until(self.dir, self.models_dir, market)
        fresh = self.fresh_bars(market, symbols, until)
        needed = trainer.MIN_TEST_ROWS + 30 * len(symbols)
        self.state.setdefault('fresh_bars', {})[market] = dict(bars=fresh, needed=needed, since_ms=until, at=now.isoformat())
        due = self.state['next_attempt_at'].get(market)
        if due and now < datetime.fromisoformat(due):
            st.update(state='espera_intervalo', next_attempt_at=due,
                      reason=f'Intervalo mínimo entre entrenamientos: el próximo intento se permite a partir de {due}')
            return False
        if fresh < needed:
            st.update(state='datos_insuficientes', next_attempt_at=self.state['next_cycle_at'],
                      reason=f'Datos nuevos {fresh} de {needed} barras posteriores a la última prueba sellada examinada: se vuelve a comprobar cada ciclo')
            return False
        st.update(state='listo', next_attempt_at=self.state['next_cycle_at'], reason='Datos nuevos suficientes: el entrenamiento se lanza ahora')
        return True

    # ---- 4. batch training in a separate process ------------------------------------------------------------
    def _incumbent(self, market):
        return self.incumbent_getter(market) if getattr(self, 'incumbent_getter', None) else self.published(market)

    def _launch(self, market, now):
        stamp = now.strftime('%Y%m%dT%H%M%SZ')
        run_dir = self.dir / 'runs' / f'{market}-{stamp}'
        run_dir.mkdir(parents=True, exist_ok=True)
        incumbent = self._incumbent(market)
        args = ['--market', market, '--data', str(self.data_dir), '--models', str(self.models_dir), '--learning', str(self.dir),
                '--run-dir', str(run_dir), '--max-rows', str(int(self.settings['max_rows']))] + (['--incumbent', incumbent] if incumbent else [])
        job = dict(market=market, run_dir=str(run_dir), started=now, incumbent=incumbent)
        if self.spawn:
            env = dict(os.environ, OMP_NUM_THREADS=str(int(self.settings['threads'])), OPENBLAS_NUM_THREADS=str(int(self.settings['threads'])),
                       MKL_NUM_THREADS=str(int(self.settings['threads'])), PYTHONDONTWRITEBYTECODE='1')
            flags = (getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0) | getattr(subprocess, 'CREATE_NO_WINDOW', 0)) if os.name == 'nt' else 0
            log = open(run_dir / 'trainer.log', 'wb')
            job['proc'] = subprocess.Popen(list(self.command) + args, cwd=str(ROOT), env=env,
                                           stdout=log, stderr=subprocess.STDOUT, creationflags=flags)
        else:
            def work():
                trainer.run(self.data_dir, self.models_dir, self.dir, market, run_dir, incumbent, max_rows=int(self.settings['max_rows']))
            job['thread'] = threading.Thread(target=work, daemon=True)
            job['thread'].start()
        self.job = job
        self.state['running'] = dict(market=market, started_at=now.isoformat(), incumbent=incumbent, run_dir=str(run_dir))
        self.state['next_attempt_at'][market] = (now + timedelta(hours=float(self.settings['min_interval_hours']))).isoformat()

    def _poll_job(self, now):
        job = self.job
        if job is None:
            return
        proc, thread = job.get('proc'), job.get('thread')
        finished = (proc is not None and proc.poll() is not None) or (thread is not None and not thread.is_alive())
        if not finished and (now - job['started']).total_seconds() > float(self.settings['train_timeout_seconds']):
            if proc is not None:
                proc.terminate()
            self._finish(job, now, dict(status='tiempo_agotado', market=job['market'], missing=['El entrenamiento superó el presupuesto de tiempo y se detuvo']))
            return
        if finished:
            try:
                result = json.loads((Path(job['run_dir']) / 'result.json').read_text(encoding='utf-8'))
            except (OSError, ValueError):
                result = dict(status='error', market=job['market'], missing=['El proceso terminó sin resultado; ver trainer.log'])
            self._finish(job, now, result)

    def _finish(self, job, now, result):
        market = job['market']
        self.job = None
        self.state['running'] = None
        brief = dict(market=market, status=result.get('status'), finished_at=now.isoformat(), version=result.get('version'),
                     started_at=job['started'].isoformat(), seconds=result.get('seconds'), missing=result.get('missing'),
                     rows=result.get('rows'), days=result.get('days'), train=result.get('train'), validation=result.get('validation'),
                     test_rows=result.get('test_rows'), symbols=result.get('symbols'), stride=result.get('stride'),
                     decision=result.get('decision') and dict(status=result['decision']['status'], reasons=result['decision']['reasons'],
                                                              per_target=result['decision']['per_target']),
                     comparison=result.get('comparison'), thresholds=result.get('thresholds'), incumbent=job.get('incumbent'),
                     reason=self._reason(result))
        self.state['runs'] = self.state.get('runs', 0) + 1
        self.state['last_run'] = brief
        self.state['stages'] = ['recopilación', 'resultados conocidos', 'preparación', 'entrenamiento', 'calibración', 'comparación', 'selección']
        with open(self.dir / 'runs.jsonl', 'a', encoding='utf-8') as handle:
            handle.write(json.dumps(brief, default=str) + '\n')
        if result.get('version'):
            published = result.get('status') == 'publicado'
            self._registry_add(market, dict(version=result['version'], status=result['status'], at=now.isoformat(), reason=brief['reason'],
                                            thresholds=result.get('thresholds')), published)
            if published and self.on_published:
                self.on_published(market, result['version'])
        self._save()

    @staticmethod
    def _reason(result):
        if result.get('status') == 'datos_insuficientes':
            return 'Datos insuficientes: ' + '; '.join(result.get('missing') or ['sin detalle'])
        if result.get('decision'):
            return ' | '.join(result['decision']['reasons'])
        return '; '.join(result.get('missing') or [str(result.get('status'))])

    # ---- views ------------------------------------------------------------------------------------------
    def view(self):
        with self.lock:
            reg = self.registry()
            idle = None
            if not self.state.get('phase'):          # before the first cycle ran
                idle = (f'en espera: la observación {self.platform} no está iniciada' if self.gate is not None and not self.gate()
                        else 'iniciando: el primer ciclo se ejecuta al arrancar')
            return dict(self.state, **(dict(phase=idle, enabled=self.settings['enabled'],
                                           wait_reason='El ciclo se conecta al pulsar «Iniciar observación»' if self.gate is not None and not self.gate() else None)
                                      if idle else {}), settings=self.settings, registry=reg, running=self.state.get('running') and dict(
                self.state['running'], progress=self._progress() if self.job else None),
                examined={m: trainer.examined_until(self.dir, self.models_dir, m) for m in ('futures', 'spot')},
                criteria=dict(min_sealed_trades=trainer.MIN_SEALED_TRADES, sealed_min_t=trainer.SEALED_MIN_T, min_test_rows=trainer.MIN_TEST_ROWS,
                              min_signals_selection=candidate.MIN_SIGNALS, rule='Se publica solo si, en una prueba sellada NUEVA, el MLP calibrado '
                              'no es peor que las referencias en Brier, existe un umbral congelado con media neta positiva y estadístico t suficiente, '
                              'y no empeora al modelo vigente. Si no, se conserva el vigente.'))
