"""Calibrated crypto neural candidate built from an already trained base (mexc.neural.train).

Reuses the base MLP weights (no retraining) after verifying their SHA256, rebuilds the exact
same dataset (bars limited to the base provenance window, identical cuts and sealed-test hash)
and then, strictly in temporal order:

  validation (base) = calibration half  |embargo|  selection half
  1. Platt calibration of every probability source on the CALIBRATION half only.
  2. Comparison with the references (train frequency, logistic, logistic+Platt, MLP raw) and the
     choice of the decision thresholds on the SELECTION half only, with a rule declared here:
       grid THRESHOLDS; non-overlapping trades per symbol (entry open[t+1], exit open[t+1+H], minus COST);
       eligible if n >= MIN_SIGNALS and mean net > 0; choose the largest t-statistic (mean/sd*sqrt n).
       No eligible threshold -> null: that side never opens positions.
  3. selection.json is written and hashed (frozen) BEFORE the sealed test is read.
  4. The sealed test is evaluated ONCE (sealed-test.json; a second evaluation is refused).
     Nothing is adjusted after it.

The package is an experiment with simulated money. It is never presented as validated.
"""
import argparse
import hashlib
import json
import math
import os
from datetime import datetime, timezone
from pathlib import Path

from . import neural

# Package family name. MEXC keeps 'mexc-mlpcal'; the OKX DEMO trainer process (okx.train) sets PAPER_MODEL_KIND so its
# packages are named and recognised as OKX models, never as MEXC ones.
KIND = os.environ.get('PAPER_MODEL_KIND', 'mexc-mlpcal')
THRESHOLDS = [round(0.30 + 0.025 * k, 3) for k in range(17)]       # 0.30 .. 0.70
MIN_SIGNALS = 50
BINS = 10


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _ms(iso):
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


def dataset(data_dir, market, base):
    """Rows of the base dataset, restricted to the base provenance window; verifies cuts and sealed hash."""
    rows = []
    for symbol in base['symbols']:
        bars, funding, _ = neural.load(data_dir, market, symbol)
        prov = base['provenance'][symbol]
        lo, hi = _ms(prov['first']), _ms(prov['last'])
        bars = [b for b in bars if lo <= b['open_time'] <= hi]
        if len(bars) != prov['merged']:
            raise SystemExit(f'{symbol}: {len(bars)} barras en la ventana; el candidato base usó {prov["merged"]}. '
                             'Los datos de origen cambiaron: no se reutiliza.')
        rows.extend(neural.rows_for(bars, funding, market, symbol))
    tr, va, te, cuts = neural.split(rows)
    sealed = hashlib.sha256(','.join(f'{r["symbol"]}:{r["open_time"]}' for r in te).encode()).hexdigest()
    checks = dict(rows=len(rows) == base['rows'], train=len(tr) == base['train'], validation=len(va) == base['validation'],
                  cuts=cuts == base['cuts'], sealed_rows=len(te) == base['test_sealed']['rows'],
                  sealed_sha256=sealed == base['test_sealed']['sha256'])
    if not all(checks.values()):
        raise SystemExit(f'El conjunto reconstruido no coincide con el candidato base: {checks}')
    return tr, va, te, checks


def halves(valid):
    times = sorted({r['open_time'] for r in valid})
    mid = times[len(times) // 2]
    gap = (neural.H + 1) * 60_000
    return [r for r in valid if r['open_time'] < mid - gap], [r for r in valid if r['open_time'] >= mid], mid


def _logit(p):
    import numpy as np
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return np.log(p / (1 - p))


class Platt:
    """p_cal = sigmoid(a * logit(p) + b), fitted on calibration rows only."""

    def __init__(self, a, b):
        self.a, self.b = float(a), float(b)

    @classmethod
    def fit(cls, p, y):
        from sklearn.linear_model import LogisticRegression
        model = LogisticRegression(C=1e6, max_iter=1000).fit(_logit(p).reshape(-1, 1), y)
        return cls(model.coef_[0][0], model.intercept_[0])

    def __call__(self, p):
        import numpy as np
        return 1 / (1 + np.exp(-(self.a * _logit(p) + self.b)))

    def to_json(self):
        return dict(method='platt', a=self.a, b=self.b)


def _ece(y, p):
    import numpy as np
    total, out = 0.0, []
    edges = np.linspace(0, 1, BINS + 1)
    for k in range(BINS):
        mask = (p >= edges[k]) & (p < edges[k + 1] if k < BINS - 1 else p <= 1)
        if mask.sum():
            gap = abs(float(p[mask].mean()) - float(y[mask].mean()))
            total += gap * mask.sum() / len(y)
            out.append(dict(bin=[round(float(edges[k]), 2), round(float(edges[k + 1]), 2)], n=int(mask.sum()),
                            mean_p=float(p[mask].mean()), freq=float(y[mask].mean())))
    return total, out


def metrics(y, p):
    import numpy as np
    from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
    p = np.clip(np.asarray(p, dtype=float), 1e-6, 1 - 1e-6)
    ece, bins = _ece(np.asarray(y), p)
    return dict(n=int(len(y)), brier=float(brier_score_loss(y, p)), log_loss=float(log_loss(y, p, labels=[0, 1])),
                auc=float(roc_auc_score(y, p)) if 0 < sum(y) < len(y) else None, ece=float(ece),
                frequency=float(np.mean(y)), mean_probability=float(np.mean(p)), max_probability=float(np.max(p)), reliability=bins)


def net(move, side):
    return (move if side == 'long' else 1 / (1 + move) - 1) - neural.COST


def trades(rows, signal, side):
    """Non-overlapping trades per symbol (one position per symbol, H+1 minutes before the next one)."""
    out, free = [], {}
    for i in sorted(range(len(rows)), key=lambda k: (rows[k]['symbol'], rows[k]['open_time'])):
        r = rows[i]
        if signal[i] and r['open_time'] >= free.get(r['symbol'], 0):
            out.append(net(r['move'], side))
            free[r['symbol']] = r['open_time'] + (neural.H + 1) * 60_000
    return summary(out)


def summary(values):
    n = len(values)
    if not n:
        return dict(n=0, mean_net=None, total_net=0.0, hit_rate=None, t_stat=None)
    mean = sum(values) / n
    sd = math.sqrt(sum((x - mean) ** 2 for x in values) / (n - 1)) if n > 1 else 0.0
    return dict(n=n, mean_net=mean, total_net=sum(values), hit_rate=sum(1 for x in values if x > 0) / n,
                t_stat=mean / sd * math.sqrt(n) if sd > 0 else None)


def choose_threshold(rows, p, side):
    grid = []
    for th in THRESHOLDS:
        s = trades(rows, [x >= th for x in p], side)
        s['threshold'] = th
        s['eligible'] = s['n'] >= MIN_SIGNALS and s['mean_net'] is not None and s['mean_net'] > 0
        grid.append(s)
    eligible = [g for g in grid if g['eligible'] and g['t_stat'] is not None]
    best = max(eligible, key=lambda g: g['t_stat']) if eligible else None
    return (best and best['threshold']), grid


def combined(rows, probs, thresholds, allow_short=True):
    """Decision rule used live: long if p_long >= th_long, else short if allowed and p_short >= th_short."""
    out, free = [], {}
    order = sorted(range(len(rows)), key=lambda k: (rows[k]['symbol'], rows[k]['open_time']))
    for i in order:
        r = rows[i]
        if r['open_time'] < free.get(r['symbol'], 0):
            continue
        side = decide({t: probs[t][i] for t in probs}, thresholds, allow_short)
        if side:
            out.append(net(r['move'], side))
            free[r['symbol']] = r['open_time'] + (neural.H + 1) * 60_000
    return summary(out)


def decide(p, thresholds, allow_short):
    """Shared with live inference (mexc.forecast). Returns 'long', 'short' or None."""
    long_ok = thresholds.get('long_net') is not None and p.get('long_net') is not None and p['long_net'] >= thresholds['long_net']
    short_ok = (allow_short and thresholds.get('short_net') is not None and p.get('short_net') is not None
                and p['short_net'] >= thresholds['short_net'])
    if long_ok and short_ok:
        return 'long' if p['long_net'] - thresholds['long_net'] >= p['short_net'] - thresholds['short_net'] else 'short'
    return 'long' if long_ok else 'short' if short_ok else None


def _rules_summary(rows):
    return dict(long=trades(rows, [r['rules_long'] for r in rows], 'long'),
                short=trades(rows, [r['rules_short'] for r in rows], 'short'))


def build(data_dir, models_dir, market, base_version, now=None):
    """Calibrate, select and freeze; then evaluate the sealed test once. Returns the final manifest."""
    import joblib
    import numpy as np
    import sklearn
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    now = now or datetime.now(timezone.utc)
    base_dir = Path(models_dir) / market / base_version
    base = json.loads((base_dir / 'manifest.json').read_text(encoding='utf-8'))
    if base.get('status') != 'candidato_entrenado':
        raise SystemExit('El candidato base no está entrenado')
    for target, digest in base['artifacts'].items():
        if _sha(base_dir / f'{target}.joblib') != digest:
            raise SystemExit(f'Hash de pesos {target} distinto del manifiesto base: no se cargan')
    spec = neural.contract(market)
    if spec['sha256'] != base['contract']['sha256']:
        raise SystemExit('Contrato de variables distinto del candidato base')
    tr, va, te, checks = dataset(data_dir, market, base)
    cal, sel, mid = halves(va)
    feats = spec['features']
    X = lambda rows: np.array([[r[f] for f in feats] for r in rows], dtype=float)
    X_tr, X_cal, X_sel = X(tr), X(cal), X(sel)
    version = f'{KIND}-{market}-{now.strftime("%Y%m%dT%H%M%SZ")}'
    folder = Path(models_dir) / market / version
    folder.mkdir(parents=True, exist_ok=False)
    models, calibrators, references, results, thresholds, reproduced = {}, {}, {}, {}, {}, {}
    sel_probs = {}
    for target in spec['targets']:
        mlp = joblib.load(base_dir / f'{target}.joblib')
        y_tr = np.array([r[target] for r in tr])
        y_cal, y_sel = np.array([r[target] for r in cal]), np.array([r[target] for r in sel])
        y_va = np.array([r[target] for r in va])
        reproduced[target] = abs(float(np.mean((mlp.predict_proba(X(va))[:, 1].clip(1e-6, 1 - 1e-6) - y_va) ** 2))
                                 - base['results'][target]['validation']['mlp']['brier']) < 1e-9
        logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500)).fit(X_tr, y_tr)
        raw_cal, raw_sel = mlp.predict_proba(X_cal)[:, 1], mlp.predict_proba(X_sel)[:, 1]
        log_cal, log_sel = logistic.predict_proba(X_cal)[:, 1], logistic.predict_proba(X_sel)[:, 1]
        platt, platt_log = Platt.fit(raw_cal, y_cal), Platt.fit(log_cal, y_cal)
        p_sel = platt(raw_sel)
        prior = float(y_tr.mean())
        scores = dict(prior=metrics(y_sel, np.full(len(y_sel), prior)), logistic=metrics(y_sel, log_sel),
                      logistic_calibrated=metrics(y_sel, platt_log(log_sel)), mlp_raw=metrics(y_sel, raw_sel),
                      mlp_calibrated=metrics(y_sel, p_sel))
        best_ref = min(scores[k]['brier'] for k in ('prior', 'logistic', 'logistic_calibrated'))
        side = 'long' if target == 'long_net' else 'short'
        th, grid = choose_threshold(sel, list(p_sel), side)
        thresholds[target] = th
        sel_probs[target] = list(p_sel)
        results[target] = dict(selection=scores, calibration_rows=len(cal), selection_rows=len(sel),
                               mlp_calibrated_beats_references=scores['mlp_calibrated']['brier'] < best_ref,
                               brier_delta_vs_best_reference=scores['mlp_calibrated']['brier'] - best_ref,
                               threshold=th, threshold_grid=grid)
        models[target], calibrators[target], references[target] = mlp, platt, (logistic, platt_log, prior)
        (folder / f'{target}.joblib').write_bytes((base_dir / f'{target}.joblib').read_bytes())   # verified original bytes
    selection = dict(version=version, market=market, base_version=base_version, contract=spec, created_at=now.isoformat(),
                     calibration=dict(rows=len(cal), method='platt', fitted_on='primera mitad de validación (temporal)',
                                      **{t: calibrators[t].to_json() for t in calibrators}),
                     selection_split=dict(rows=len(sel), starts=mid, embargo_minutes=neural.H + 1),
                     rule=dict(grid=THRESHOLDS, min_signals=MIN_SIGNALS, criterion='n >= min y media neta > 0; mayor estadístico t',
                               trade='entrada open[t+1], salida open[t+1+H], una por símbolo, menos COST'),
                     thresholds=thresholds,
                     selection_combined=combined(sel, sel_probs, thresholds),
                     selection_rules_reference=_rules_summary(sel),
                     results=results, dataset_checks=checks, base_weights_reproduce_validation=reproduced,
                     artifacts={t: _sha(folder / f'{t}.joblib') for t in models})
    (folder / 'selection.json').write_text(json.dumps(selection, indent=1), encoding='utf-8')
    frozen = _sha(folder / 'selection.json')
    sealed = evaluate_sealed(folder, te, models, calibrators, references, thresholds, spec, frozen)
    manifest = dict(version=version, kind=KIND, market=market, symbols=base['symbols'], base_version=base_version,
                    created_at=now.isoformat(), contract=spec, status='evaluado_prueba_sellada',
                    validated=False, experimental=True, stock_model_reused=False,
                    selection_sha256=frozen, sealed_test_sha256=_sha(folder / 'sealed-test.json'),
                    thresholds=thresholds, calibration=selection['calibration'],
                    horizon_minutes=neural.H, cost=neural.COST, provenance=base['provenance'], cuts=base['cuts'],
                    test_sealed=base['test_sealed'], artifacts=selection['artifacts'],
                    summary=_brief(selection, sealed),
                    versions=dict(numpy=np.__version__, sklearn=sklearn.__version__, python=_python()),
                    code_sha256=dict(candidate=_sha(Path(__file__)), neural=_sha(Path(neural.__file__))),
                    limitations=limitations(market, selection, sealed))
    (folder / 'manifest.json').write_text(json.dumps(manifest, indent=1), encoding='utf-8')
    return manifest


def evaluate_sealed(folder, te, models, calibrators, references, thresholds, spec, frozen):
    import numpy as np
    path = Path(folder) / 'sealed-test.json'
    if path.exists():
        raise SystemExit('La prueba sellada ya fue evaluada para este candidato; no se repite')
    if _sha(Path(folder) / 'selection.json') != frozen:
        raise SystemExit('selection.json cambió después de congelarse')
    X_te = np.array([[r[f] for f in spec['features']] for r in te], dtype=float)
    out, probs = {}, {}
    for target, mlp in models.items():
        y = np.array([r[target] for r in te])
        raw = mlp.predict_proba(X_te)[:, 1]
        p = calibrators[target](raw)
        logistic, platt_log, prior = references[target]
        lp = logistic.predict_proba(X_te)[:, 1]
        probs[target] = list(p)
        side = 'long' if target == 'long_net' else 'short'
        th = thresholds[target]
        out[target] = dict(metrics=dict(prior=metrics(y, np.full(len(y), prior)), logistic=metrics(y, lp),
                                        logistic_calibrated=metrics(y, platt_log(lp)), mlp_raw=metrics(y, raw),
                                        mlp_calibrated=metrics(y, p)),
                           threshold=th, trades=trades(te, [x >= th for x in p], side) if th is not None else summary([]))
    report = dict(evaluated_once=True, selection_sha256=frozen, rows=len(te), results=out,
                  combined=combined(te, probs, thresholds), rules_reference=_rules_summary(te),
                  note='Evaluación única. Ningún parámetro se ajustó después de leer este resultado.')
    path.write_text(json.dumps(report, indent=1), encoding='utf-8')
    return report


def _brief(selection, sealed):
    out = {}
    for target in selection['results']:
        s, t = selection['results'][target], sealed['results'][target]
        out[target] = dict(threshold=s['threshold'],
                           selection=dict(mlp_calibrated=_m(s['selection']['mlp_calibrated']), logistic=_m(s['selection']['logistic']),
                                          prior=_m(s['selection']['prior'])),
                           sealed=dict(mlp_calibrated=_m(t['metrics']['mlp_calibrated']), logistic=_m(t['metrics']['logistic']),
                                       prior=_m(t['metrics']['prior'])),
                           beats_references_in_selection=s['mlp_calibrated_beats_references'],
                           sealed_trades=t['trades'])
    out['combined'] = dict(selection=selection['selection_combined'], sealed=sealed['combined'])
    out['rules_reference'] = dict(selection=selection['selection_rules_reference'], sealed=sealed['rules_reference'])
    return out


def _m(m):
    return {k: m[k] for k in ('brier', 'log_loss', 'auc', 'ece', 'frequency', 'mean_probability', 'max_probability')}


def limitations(market, selection, sealed):
    out = ['Experimento con dinero simulado: no está validado y no demuestra rentabilidad.',
           'Datos: ~30 días públicos de barras Min1 (último precio), un único régimen de mercado.',
           'La simulación de umbrales usa apertura a apertura a 15 min con costo fijo 0,12 %; no modela stop, take-profit, '
           'financiación, liquidación, profundidad del libro ni límites globales.',
           'Pesos MLP reutilizados del candidato base (entrenados en la partición de entrenamiento); calibración Platt en la '
           'primera mitad de validación.']
    for target, res in selection['results'].items():
        if not res['mlp_calibrated_beats_references']:
            out.append(f'{target}: el MLP calibrado NO supera a las referencias (Brier) en la mitad de selección.')
        if res['threshold'] is None:
            out.append(f'{target}: ningún umbral tuvo expectativa neta positiva con {MIN_SIGNALS}+ señales; '
                       'ese sentido nunca abre posiciones.')
    for target, res in sealed['results'].items():
        tr = res['trades']
        if res['threshold'] is not None and (tr['mean_net'] is None or tr['mean_net'] <= 0):
            out.append(f'{target}: en la prueba sellada la media neta por operación no fue positiva.')
    if market == 'futures':
        out.append('Solo futuros. No se usa para spot.')
    return out


def _python():
    import sys
    return sys.version.split()[0]


def package(models_dir, market, version):
    folder = Path(models_dir) / market / version
    return json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))


def candidates(models_dir, market):
    folder = Path(models_dir) / market
    out = []
    for path in sorted(folder.glob(f'{KIND}-{market}-*/manifest.json')) if folder.exists() else []:
        try:
            out.append(json.loads(path.read_text(encoding='utf-8')))
        except (OSError, ValueError):
            continue
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description='Calibrar, fijar umbrales y evaluar UNA vez la prueba sellada (no decide órdenes)')
    parser.add_argument('--market', choices=('futures',), required=True,
                        help='Solo futuros: spot no tiene historia suficiente y no se le aplica un modelo de futuros')
    parser.add_argument('--base', required=True, help='Versión del candidato base entrenado (mexc-mlp-...)')
    parser.add_argument('--data', default='observation-data/mexc')
    parser.add_argument('--models', default='runtime/mexc/models')
    args = parser.parse_args(argv)
    manifest = build(args.data, args.models, args.market, args.base)
    print(json.dumps(dict(version=manifest['version'], status=manifest['status'], thresholds=manifest['thresholds'],
                          summary=manifest['summary'], limitations=manifest['limitations']), indent=1))


if __name__ == '__main__':
    main()
