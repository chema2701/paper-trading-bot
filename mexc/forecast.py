"""Live inference of a calibrated crypto candidate and its forecast journal (SIMULATED trading only).

Loading: the package manifest must be 'evaluado_prueba_sellada', its contract must equal the
current feature contract, and every artifact (weights, selection.json, sealed-test.json) must
match its recorded SHA256 before anything is unpickled. A failed load never falls back silently.

Forecast journal (append-only, fsync before any decision uses the forecast):
  <runtime>/forecasts/<market>/forecasts-<YYYY-MM-DD>.jsonl   one line per (model, symbol, closed bar)
  <runtime>/forecasts/<market>/outcomes-<YYYY-MM-DD>.jsonl    appended later, once the exit bar exists
A forecast line is never rewritten; its outcome is a separate line written after the horizon.
"""
import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import candidate, neural
from .policy import _contiguous

EXPIRY_SECONDS = 120          # a forecast may be acted on until bar close + 120 s (entry assumed at open[t+1])
MAX_SPREAD = 0.0002           # live spread must fit the 0.02 % spread allowance included in COST


class ModelLoadError(RuntimeError):
    pass


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class NeuralDecider:
    def __init__(self, models_dir, market, version):
        folder = Path(models_dir) / market / version
        try:
            manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
        except (OSError, ValueError) as error:
            raise ModelLoadError(f'Manifiesto ilegible de {version}: {error}') from None
        if manifest.get('kind') != candidate.KIND or manifest.get('market') != market:
            raise ModelLoadError(f'{version} no es un candidato calibrado de {market}')
        if manifest.get('status') != 'evaluado_prueba_sellada':
            raise ModelLoadError(f'{version} no completó la evaluación única de la prueba sellada')
        spec = neural.contract(market)
        if manifest['contract']['sha256'] != spec['sha256']:
            raise ModelLoadError('El contrato de variables del modelo no coincide con el código cargado')
        checks = dict(manifest['artifacts'])
        checks.update({'selection.json': manifest['selection_sha256'], 'sealed-test.json': manifest['sealed_test_sha256']})
        for name, digest in checks.items():
            path = folder / (name if name.endswith('.json') else f'{name}.joblib')
            if not path.is_file() or _sha(path) != digest:
                raise ModelLoadError(f'Hash de {path.name} distinto del manifiesto: modelo no cargado')
        import joblib
        self.models = {t: joblib.load(folder / f'{t}.joblib') for t in spec['targets']}
        self.calibrators = {t: candidate.Platt(manifest['calibration'][t]['a'], manifest['calibration'][t]['b'])
                            for t in spec['targets']}
        self.manifest, self.spec, self.market, self.version = manifest, spec, market, version
        self.thresholds = manifest['thresholds']
        self.symbols = set(manifest['symbols'])
        self.policy_id = f'neural:{version}'
        self.loaded_at = datetime.now(timezone.utc).isoformat()

    def describe(self):
        m = self.manifest
        return dict(policy=self.policy_id, version=self.version, kind='candidato neuronal cripto calibrado (experimental)',
                    status=m['status'], validated=False, experimental=True, thresholds=self.thresholds,
                    horizon_minutes=m['horizon_minutes'], cost=m['cost'], expiry_seconds=EXPIRY_SECONDS,
                    symbols=sorted(self.symbols), contract=self.spec['version'], base_version=m['base_version'],
                    artifacts=m['artifacts'], loaded_at=self.loaded_at, summary=m['summary'], limitations=m['limitations'])

    def inspect(self, forecast):
        """Real forward pass of the stored forecast inputs through the loaded networks (no training, no randomness).

        Returns, per target, the standardized inputs, the activations of every layer, the raw and calibrated
        probability, the frozen threshold and the connection weights, so the dashboard can draw the REAL network."""
        import numpy as np
        names = self.spec['features']
        x = np.array([[forecast['inputs']['features'][f] for f in names]], dtype=float)
        out = {}
        for target, pipe in self.models.items():
            steps = getattr(pipe, 'steps', None)
            if not steps:
                continue
            scaler, mlp = steps[0][1], steps[-1][1]
            z = scaler.transform(x)[0]
            layers, a = [], z
            for i, (w, b) in enumerate(zip(mlp.coefs_, mlp.intercepts_)):
                a = a @ w + b
                a = np.maximum(a, 0) if i < len(mlp.coefs_) - 1 else 1 / (1 + np.exp(-a))
                layers.append([round(float(v), 6) for v in a])
            out[target] = dict(inputs=[dict(name=n, value=float(x[0][k]), standardized=round(float(z[k]), 6)) for k, n in enumerate(names)],
                               hidden=layers[:-1], raw_probability=layers[-1][0], calibrated_probability=forecast['probabilities'][target],
                               threshold=self.thresholds.get(target),
                               weights=[[[round(float(v), 4) for v in row] for row in w] for w in mlp.coefs_],
                               architecture=[len(names)] + [len(layer) for layer in layers[:-1]] + [1])
        return out

    def predict(self, symbol, bars, funding, now):
        """Returns (forecast dict, None) or (None, reason). Uses only closed bars at or before the last one."""
        if symbol not in self.symbols:
            return None, f'{symbol} no estaba en el entrenamiento del modelo ({", ".join(sorted(self.symbols))})'
        run = _contiguous(bars)
        if len(run) < neural.WARMUP + 1:
            return None, f'Calentamiento: {len(run)}/{neural.WARMUP + 1} barras consecutivas'
        t = len(run) - 1
        bar = run[t]['open_time']
        close_ms = bar + 60_000
        expires = datetime.fromtimestamp((close_ms + EXPIRY_SECONDS * 1000) / 1000, timezone.utc)
        if now > expires:
            return None, 'Última barra cerrada demasiado antigua para pronosticar'
        feats = neural._features(run, neural._arrays(run), t, self.market, funding, [s for s, _ in funding])
        if feats is None:
            return None, 'Financiación liquidada desconocida o datos no válidos: no se pronostica'
        import numpy as np
        x = np.array([[feats[f] for f in self.spec['features']]], dtype=float)
        raw = {k: float(m.predict_proba(x)[0, 1]) for k, m in self.models.items()}
        cal = {k: float(self.calibrators[k](np.array([raw[k]]))[0]) for k in raw}
        window = run[-(neural.WARMUP + 1):]
        digest = hashlib.sha256(json.dumps([[b['open_time'], str(b['open']), str(b['high']), str(b['low']), str(b['close']),
                                             str(b['volume'])] for b in window], separators=(',', ':')).encode()).hexdigest()
        settled = max((s for s, _ in funding if s <= bar), default=None)
        fid = hashlib.sha256(f'{self.version}|{self.market}|{symbol}|{bar}'.encode()).hexdigest()[:24]
        return dict(id=fid, at=now.isoformat(), market=self.market, symbol=symbol, model=self.version, policy=self.policy_id,
                    contract=self.spec['version'], contract_sha256=self.spec['sha256'], bar_open_time=bar,
                    bar_close=datetime.fromtimestamp(close_ms / 1000, timezone.utc).isoformat(),
                    expires_at=expires.isoformat(), horizon_minutes=neural.H,
                    outcome_due=datetime.fromtimestamp((close_ms + neural.H * 60_000) / 1000, timezone.utc).isoformat(),
                    inputs=dict(features={f: feats[f] for f in self.spec['features']}, bars=len(window), bars_sha256=digest,
                                first_bar=window[0]['open_time'], last_bar=bar, funding_settle_ms=settled),
                    probabilities=cal, raw_probabilities=raw, thresholds=self.thresholds), None


def _append(path, row):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as handle:
        handle.write(json.dumps(row, separators=(',', ':'), sort_keys=True) + '\n')
        handle.flush()
        os.fsync(handle.fileno())


def _day(iso):
    return iso[:10]


class ForecastLog:
    def __init__(self, directory, market):
        self.folder = Path(directory) / market
        self.market = market
        self.items, self.outcomes, self.pending = {}, {}, set()
        for path in sorted(self.folder.glob('forecasts-*.jsonl')) if self.folder.exists() else []:
            for line in path.read_text(encoding='utf-8').splitlines():
                if line:
                    row = json.loads(line)
                    self.items[row['id']] = row
        for path in sorted(self.folder.glob('outcomes-*.jsonl')) if self.folder.exists() else []:
            for line in path.read_text(encoding='utf-8').splitlines():
                if line:
                    row = json.loads(line)
                    self.outcomes[row['id']] = row
        self.pending = set(self.items) - set(self.outcomes)

    def record(self, forecast):
        """Writes the forecast durably unless the same (model, symbol, bar) is already journaled. Returns the stored one."""
        known = self.items.get(forecast['id'])
        if known:
            return known
        _append(self.folder / f'forecasts-{_day(forecast["at"])}.jsonl', forecast)
        self.items[forecast['id']] = forecast
        self.pending.add(forecast['id'])
        return forecast

    def resolve(self, bars_of, now):
        """Appends outcomes for forecasts whose exit bar (open[t+1+H]) is stored. bars_of(symbol) -> closed bars."""
        cache = {}
        for fid in sorted(self.pending):
            f = self.items[fid]
            entry_t, exit_t = f['bar_open_time'] + 60_000, f['bar_open_time'] + (1 + f['horizon_minutes']) * 60_000
            if now.timestamp() * 1000 < exit_t + 60_000:
                continue
            if f['symbol'] not in cache:
                cache[f['symbol']] = {b['open_time']: b for b in bars_of(f['symbol'])}
            bars = cache[f['symbol']]
            if entry_t not in bars or exit_t not in bars:
                if now.timestamp() * 1000 > exit_t + 6 * 3600_000:
                    self._outcome(dict(id=fid, at=now.isoformat(), symbol=f['symbol'], status='sin_datos',
                                       note='Barras de entrada/salida no observadas; resultado desconocido'))
                continue
            entry, exit_ = float(bars[entry_t]['open']), float(bars[exit_t]['open'])
            move = exit_ / entry - 1
            self._outcome(dict(id=fid, at=now.isoformat(), symbol=f['symbol'], status='resuelto', entry_open=entry, exit_open=exit_,
                               move=move, long_net=int(move > neural.COST), short_net=int(entry / exit_ - 1 > neural.COST)))

    def _outcome(self, row):
        _append(self.folder / f'outcomes-{_day(row["at"])}.jsonl', row)
        self.outcomes[row['id']] = row
        self.pending.discard(row['id'])

    def summary(self, model=None):
        items = [f for f in self.items.values() if model is None or f['model'] == model]
        resolved = [(f, self.outcomes[f['id']]) for f in items if self.outcomes.get(f['id'], {}).get('status') == 'resuelto']
        out = dict(forecasts=len(items), resolved=len(resolved), pending=sum(1 for f in items if f['id'] not in self.outcomes))
        for target in ('long_net', 'short_net'):
            pairs = [(f['probabilities'][target], o[target]) for f, o in resolved if target in f['probabilities']]
            if pairs:
                out[target] = dict(n=len(pairs), brier=sum((p - y) ** 2 for p, y in pairs) / len(pairs),
                                   mean_probability=sum(p for p, _ in pairs) / len(pairs), frequency=sum(y for _, y in pairs) / len(pairs))
        return out

    def recent(self, limit=30):
        rows = sorted(self.items.values(), key=lambda f: (f['bar_open_time'], f['symbol']), reverse=True)[:limit]
        return [dict(f, outcome=self.outcomes.get(f['id'])) for f in rows]


def gates(forecast, quote, now, last_exit):
    """Live preconditions besides the model's own threshold. Returns a list of reasons to wait."""
    out = []
    if now > datetime.fromisoformat(forecast['expires_at']):
        out.append('Pronóstico caducado')
    bid, ask = float(quote['bid']), float(quote['ask'])
    spread = (ask - bid) / ((ask + bid) / 2)
    if spread > MAX_SPREAD:
        out.append(f'Spread {spread * 10_000:.2f} bps > {MAX_SPREAD * 10_000:.0f} bps incluidos en el costo del modelo')
    if last_exit and now - last_exit < timedelta(minutes=neural.H + 1):
        out.append(f'Enfriamiento de {neural.H + 1} min tras la última salida (sin solapamiento, como en la selección)')
    return out
