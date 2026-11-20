"""Batch training job of the learning loop (runs in its OWN low-priority process, never inside the trading process).

dataset -> temporal split with a FRESH sealed test -> train references and MLP -> Platt calibration ->
frozen thresholds -> sealed test evaluated once -> comparison with references AND the incumbent -> decision.

Evidence rules (all enforced here, recorded in the package):
  * Chronological split only. Train < validation (calibration half | selection half) < sealed test, with an
    embargo of H+1 minutes between parts.
  * A sealed test that was already examined is never evidence again: the ledger examined.json stores, per
    market, the latest timestamp that any sealed test has covered; the next test is made ONLY of rows newer
    than that. Older (already examined) rows may serve as training data, never as a test.
  * selection.json is written and hashed BEFORE the fresh sealed test is read; the test is evaluated once.
  * Publication is decided by explicit, numeric criteria (see decide_publication). Failing the criteria keeps
    the current model/policy untouched.
No result here promises improvement.
"""
import argparse
import hashlib
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from . import candidate, neural

MIN_TEST_ROWS = 3000
MIN_VALIDATION_ROWS = 2000
MIN_SEALED_TRADES = 30
SEALED_MIN_T = 1.0
MAX_ROWS = 300_000
MIN_SYMBOL_BARS = {'futures': 10_080, 'spot': 2_000}
MAX_SYMBOLS = 12


def _ms(iso):
    return int(datetime.fromisoformat(iso).timestamp() * 1000)


def _write(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(obj, indent=1, default=str), encoding='utf-8')
    tmp.replace(path)


# ---- examined-test ledger ---------------------------------------------------------------------------
def examined_until(learning_dir, models_dir, market):
    """Latest timestamp (ms) covered by ANY sealed test already examined for this market, or None."""
    path = Path(learning_dir) / 'examined.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
        if market in data:
            return int(data[market]['until_ms'])
    except (OSError, ValueError, KeyError):
        pass
    best = None
    for pkg in candidate.candidates(models_dir, market):
        for prov in (pkg.get('provenance') or {}).values():
            if prov.get('last'):
                best = max(best or 0, _ms(prov['last']))
    return best


def seed_examined(learning_dir, models_dir, market):
    """Registers in examined.json the sealed tests that were examined BEFORE the ledger existed (evaluated packages)."""
    path = Path(learning_dir) / 'examined.json'
    try:
        if market in json.loads(path.read_text(encoding='utf-8')):
            return False
    except (OSError, ValueError):
        pass
    best, version = None, None
    for pkg in candidate.candidates(models_dir, market):
        for prov in (pkg.get('provenance') or {}).values():
            if prov.get('last') and _ms(prov['last']) > (best or 0):
                best, version = _ms(prov['last']), pkg['version']
    if best is None:
        return False
    record_examined(learning_dir, market, best, 'legacy:' + version)
    return True


def recover_interrupted(learning_dir, models_dir):
    """A run killed after its sealed test was evaluated but before the package was finished still CONSUMED that test:
    register it in the ledger and mark the folder, so the same rows are never presented again as independent evidence."""
    found = []
    for market in ('futures', 'spot'):
        folder = Path(models_dir) / market
        for path in sorted(folder.glob(f'{candidate.KIND}-{market}-*')) if folder.exists() else []:
            if (path / 'manifest.json').exists() or (path / 'INTERRUPTED.json').exists():
                continue
            info = dict(version=path.name, market=market, sealed_test_evaluated=(path / 'sealed-test.json').exists())
            if info['sealed_test_evaluated']:
                try:
                    until = json.loads((path / 'selection.json').read_text(encoding='utf-8'))['dataset']['test_until_ms']
                    record_examined(learning_dir, market, max(until, examined_until(learning_dir, models_dir, market) or 0), path.name)
                    info['consumed_until_ms'] = until
                except (OSError, ValueError, KeyError):
                    info['consumed_until_ms'] = None
            (path / 'INTERRUPTED.json').write_text(json.dumps(info), encoding='utf-8')
            found.append(info)
    return found


def record_examined(learning_dir, market, until_ms, version):
    path = Path(learning_dir) / 'examined.json'
    try:
        data = json.loads(path.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        data = {}
    data[market] = dict(until_ms=int(until_ms), version=version, at=datetime.now(timezone.utc).isoformat())
    _write(path, data)


# ---- dataset ------------------------------------------------------------------------------------------
def candidate_symbols(data_dir, market, limit, min_bars):
    root = Path(data_dir) / market
    names = set()
    for source in ('bars', 'backfill'):
        base = root / source
        if base.exists():
            names.update(p.name for p in base.iterdir() if p.is_dir())
    sized = []
    for name in names:
        bars, funding, counts = neural.load(data_dir, market, name)
        if counts['merged'] >= min_bars and (market == 'spot' or funding):
            sized.append((counts['merged'], name))
    return [name for _, name in sorted(sized, reverse=True)[:limit]]


def build_rows(data_dir, market, symbols, max_rows=MAX_ROWS):
    """Rows of all symbols with a uniform per-minute stride so that the total stays within max_rows (memory budget)."""
    loaded, est = {}, 0
    for symbol in symbols:
        bars, funding, counts = neural.load(data_dir, market, symbol)
        loaded[symbol] = (bars, funding, counts)
        est += max(0, len(bars) - neural.WARMUP - neural.H - 1)
    stride = max(1, math.ceil(est / max_rows))
    rows, provenance = [], {}
    for symbol, (bars, funding, counts) in loaded.items():
        got = [r for r in neural.rows_for(bars, funding, market, symbol) if (r['open_time'] // 60_000) % stride == 0]
        rows.extend(got)
        provenance[symbol] = dict(counts, funding_points=len(funding), stride=stride, rows=len(got),
                                  first=bars and datetime.fromtimestamp(bars[0]['open_time'] / 1000, timezone.utc).isoformat(),
                                  last=bars and datetime.fromtimestamp(bars[-1]['open_time'] / 1000, timezone.utc).isoformat())
    return rows, provenance, stride


def split_fresh(rows, until_ms):
    """(train, validation, test, cuts). Test = rows strictly newer than every already-examined test."""
    gap = (neural.H + 1) * 60_000
    if until_ms is None:
        tr, va, te, cuts = neural.split(rows)
        return tr, va, te, dict(cuts, fresh=False)
    te = [r for r in rows if r['open_time'] > until_ms]
    pre = [r for r in rows if r['open_time'] <= until_ms - gap]
    times = sorted({r['open_time'] for r in pre})
    if len(times) < 10:
        return [], [], te, dict(fresh=True, test_start=until_ms)
    a = times[int(len(times) * .7)]
    tr = [r for r in pre if r['open_time'] < a - gap]
    va = [r for r in pre if r['open_time'] >= a]
    return tr, va, te, dict(train_end=a - gap, validation_start=a, validation_end=until_ms - gap, test_start=until_ms + 1,
                            fresh=True, examined_until_ms=until_ms)


# ---- comparison and decision ----------------------------------------------------------------------------
def _probs(models, calibrators, rows, spec):
    import numpy as np
    X = np.array([[r[f] for f in spec['features']] for r in rows], dtype=float)
    return {t: list(calibrators[t](models[t].predict_proba(X)[:, 1])) for t in models}


def incumbent_comparison(models_dir, market, incumbent, cand_models, cand_cals, cand_thresholds, te, spec):
    """Candidate vs the current model on the same fresh rows, restricted to symbols the incumbent was trained on."""
    if not incumbent:
        return dict(incumbent=None, note='No hay modelo vigente: se compara solo con las referencias')
    import joblib
    folder = Path(models_dir) / market / incumbent
    manifest = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))
    covered = set(manifest['symbols'])
    sub = [r for r in te if r['symbol'] in covered]
    if not sub:
        return dict(incumbent=incumbent, rows=0, note='La prueba nueva no contiene símbolos del modelo vigente')
    models = {t: joblib.load(folder / f'{t}.joblib') for t in spec['targets']}
    cals = {t: candidate.Platt(manifest['calibration'][t]['a'], manifest['calibration'][t]['b']) for t in spec['targets']}
    inc = _probs(models, cals, sub, spec)
    cand = _probs(cand_models, cand_cals, sub, spec)
    ys = {t: [r[t] for r in sub] for t in spec['targets']}
    brier = lambda p, y: sum((a - b) ** 2 for a, b in zip(p, y)) / len(y)
    return dict(incumbent=incumbent, rows=len(sub), symbols=sorted(covered),
                incumbent_brier={t: brier(inc[t], ys[t]) for t in inc}, candidate_brier={t: brier(cand[t], ys[t]) for t in cand},
                incumbent_combined=candidate.combined(sub, inc, manifest['thresholds']),
                candidate_combined=candidate.combined(sub, cand, cand_thresholds))


def decide_publication(selection, sealed, comparison):
    """Numeric criteria. Returns dict(status, per_target, reasons, thresholds_published)."""
    per_target, reasons, published = {}, [], {}
    for target, sel in selection['results'].items():
        sealed_metrics, trades = sealed['results'][target]['metrics'], sealed['results'][target]['trades']
        refs_sel = min(sel['selection'][k]['brier'] for k in ('prior', 'logistic', 'logistic_calibrated'))
        refs_sealed = min(sealed_metrics[k]['brier'] for k in ('prior', 'logistic', 'logistic_calibrated'))
        checks = {
            'brier_seleccion_mejor_que_referencias': sel['selection']['mlp_calibrated']['brier'] < refs_sel,
            'brier_prueba_nueva_no_peor_que_referencias': sealed_metrics['mlp_calibrated']['brier'] <= refs_sealed,
            'umbral_congelado_existe': sel['threshold'] is not None,
            'operaciones_prueba_suficientes': trades['n'] >= MIN_SEALED_TRADES,
            'media_neta_prueba_positiva': trades['mean_net'] is not None and trades['mean_net'] > 0,
            'estadistico_t_prueba': trades['t_stat'] is not None and trades['t_stat'] >= SEALED_MIN_T}
        ok = all(checks.values())
        per_target[target] = dict(ok=ok, checks=checks)
        published[target] = sel['threshold'] if ok else None
        if not ok:
            failed = [k.replace('_', ' ') for k, v in checks.items() if not v]
            reasons.append(f'{target}: no cumple ' + '; '.join(failed))
    any_ok = any(v['ok'] for v in per_target.values())
    beats_incumbent = True
    if any_ok and comparison.get('incumbent') and comparison.get('rows'):
        mean = lambda c: -1.0 if c['mean_net'] is None else c['mean_net']
        beats_incumbent = mean(comparison['candidate_combined']) >= mean(comparison['incumbent_combined'])
        if not beats_incumbent:
            reasons.append('No mejora al modelo vigente en la misma prueba nueva (media neta por operación menor)')
    status = 'publicado' if any_ok and beats_incumbent else 'rechazado'
    if status == 'publicado':
        reasons.append('Cumple los criterios definidos en al menos un sentido; los sentidos que no los cumplen quedan sin umbral (no operan).')
    elif not any_ok:
        reasons.append('Ningún sentido cumple los criterios: se conserva el modelo y la política vigentes.')
    return dict(status=status, per_target=per_target, reasons=reasons, thresholds_published=published,
                criteria=dict(min_sealed_trades=MIN_SEALED_TRADES, sealed_min_t=SEALED_MIN_T, grid=candidate.THRESHOLDS,
                              min_signals_selection=candidate.MIN_SIGNALS))


# ---- orchestration ---------------------------------------------------------------------------------------
def run(data_dir, models_dir, learning_dir, market, run_dir, incumbent=None, symbols=None, max_rows=MAX_ROWS, now=None):
    import joblib
    import numpy as np
    import sklearn
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    now = now or datetime.now(timezone.utc)
    run_dir = Path(run_dir)
    progress = lambda stage, **kw: _write(run_dir / 'progress.json', dict(stage=stage, at=datetime.now(timezone.utc).isoformat(), **kw))
    started = time.time()
    progress('preparar_datos')
    spec = neural.contract(market)
    symbols = symbols or candidate_symbols(data_dir, market, MAX_SYMBOLS, MIN_SYMBOL_BARS[market])
    result = dict(market=market, started_at=now.isoformat(), symbols=symbols, status='datos_insuficientes', incumbent=incumbent)
    if not symbols:
        result['missing'] = [f'Ningún símbolo tiene al menos {MIN_SYMBOL_BARS[market]} barras de 1 min' + ('' if market == 'spot' else ' y financiación')]
        return _finish(run_dir, result, started)
    rows, provenance, stride = build_rows(data_dir, market, symbols, max_rows)
    until = examined_until(learning_dir, models_dir, market)
    tr, va, te, cuts = split_fresh(rows, until)
    days = len({r['open_time'] // 86_400_000 for r in rows})
    result.update(rows=len(rows), stride=stride, days=days, train=len(tr), validation=len(va), test_rows=len(te), cuts=cuts,
                  examined_until_ms=until, provenance=provenance)
    missing = []
    if len(tr) < neural.MIN_TRAIN_ROWS:
        missing.append(f'Filas de entrenamiento {len(tr)} de {neural.MIN_TRAIN_ROWS} necesarias')
    if days < neural.MIN_DAYS:
        missing.append(f'Días con datos {days} de {neural.MIN_DAYS} necesarios')
    if len(te) < MIN_TEST_ROWS:
        missing.append(f'Filas nuevas para una prueba sellada independiente {len(te)} de {MIN_TEST_ROWS} necesarias '
                       '(las pruebas ya examinadas no se reutilizan como evidencia)')
    if len(va) < MIN_VALIDATION_ROWS:
        missing.append(f'Filas de validación {len(va)} de {MIN_VALIDATION_ROWS} necesarias')
    if missing:
        result['missing'] = missing
        return _finish(run_dir, result, started)
    cal, sel, mid = candidate.halves(va)
    feats = spec['features']
    X = lambda rs: np.array([[r[f] for f in feats] for r in rs], dtype=float)
    version = f'{candidate.KIND}-{market}-{now.strftime("%Y%m%dT%H%M%SZ")}'
    folder = Path(models_dir) / market / version
    folder.mkdir(parents=True, exist_ok=False)
    progress('entrenar', version=version, train=len(tr))
    X_tr, X_cal, X_sel = X(tr), X(cal), X(sel)
    models, cals, refs, results, thresholds, sel_probs = {}, {}, {}, {}, {}, {}
    for target in spec['targets']:
        y_tr = np.array([r[target] for r in tr])
        y_cal, y_sel = np.array([r[target] for r in cal]), np.array([r[target] for r in sel])
        if len(set(y_tr)) < 2 or len(set(y_cal)) < 2 or len(set(y_sel)) < 2:
            result['missing'] = [f'{target}: una de las particiones no contiene ambas clases']
            return _finish(run_dir, result, started)
        logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500)).fit(X_tr, y_tr)
        mlp = make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(16, 8), alpha=1e-3, max_iter=200, random_state=7)).fit(X_tr, y_tr)
        progress('calibrar', version=version, target=target)
        raw_cal, raw_sel = mlp.predict_proba(X_cal)[:, 1], mlp.predict_proba(X_sel)[:, 1]
        log_cal, log_sel = logistic.predict_proba(X_cal)[:, 1], logistic.predict_proba(X_sel)[:, 1]
        platt, platt_log = candidate.Platt.fit(raw_cal, y_cal), candidate.Platt.fit(log_cal, y_cal)
        p_sel, prior = platt(raw_sel), float(y_tr.mean())
        scores = dict(prior=candidate.metrics(y_sel, np.full(len(y_sel), prior)), logistic=candidate.metrics(y_sel, log_sel),
                      logistic_calibrated=candidate.metrics(y_sel, platt_log(log_sel)), mlp_raw=candidate.metrics(y_sel, raw_sel),
                      mlp_calibrated=candidate.metrics(y_sel, p_sel))
        best_ref = min(scores[k]['brier'] for k in ('prior', 'logistic', 'logistic_calibrated'))
        th, grid = candidate.choose_threshold(sel, list(p_sel), 'long' if target == 'long_net' else 'short')
        thresholds[target], sel_probs[target] = th, list(p_sel)
        results[target] = dict(selection=scores, calibration_rows=len(cal), selection_rows=len(sel),
                               mlp_calibrated_beats_references=scores['mlp_calibrated']['brier'] < best_ref,
                               brier_delta_vs_best_reference=scores['mlp_calibrated']['brier'] - best_ref, threshold=th, threshold_grid=grid)
        models[target], cals[target], refs[target] = mlp, platt, (logistic, platt_log, prior)
        joblib.dump(mlp, folder / f'{target}.joblib')
    selection = dict(version=version, market=market, base_version='auto-train', contract=spec, created_at=now.isoformat(),
                     calibration=dict(rows=len(cal), method='platt', fitted_on='primera mitad de validación (temporal)',
                                      **{t: cals[t].to_json() for t in cals}),
                     selection_split=dict(rows=len(sel), starts=mid, embargo_minutes=neural.H + 1),
                     rule=dict(grid=candidate.THRESHOLDS, min_signals=candidate.MIN_SIGNALS,
                               criterion='n >= min y media neta > 0; mayor estadístico t',
                               trade='entrada open[t+1], salida open[t+1+H], una por símbolo, menos COST'),
                     thresholds=thresholds, selection_combined=candidate.combined(sel, sel_probs, thresholds),
                     selection_rules_reference=candidate._rules_summary(sel), results=results,
                     dataset=dict(train=len(tr), validation=len(va), test_rows=len(te), test_until_ms=max(r['open_time'] for r in te), cuts=cuts, stride=stride,
                                  symbols=symbols),
                     artifacts={t: candidate._sha(folder / f'{t}.joblib') for t in models})
    (folder / 'selection.json').write_text(json.dumps(selection, indent=1), encoding='utf-8')
    frozen = candidate._sha(folder / 'selection.json')
    progress('prueba_sellada_nueva', version=version)
    sealed = candidate.evaluate_sealed(folder, te, models, cals, refs, thresholds, spec, frozen)
    until_new = max(r['open_time'] for r in te)
    record_examined(learning_dir, market, until_new, version)       # consumed as evidence, whatever the outcome
    progress('comparar', version=version)
    comparison = incumbent_comparison(models_dir, market, incumbent, models, cals, thresholds, te, spec)
    decision = decide_publication(selection, sealed, comparison)
    published = decision['thresholds_published']
    test_hash = hashlib.sha256(','.join(f'{r["symbol"]}:{r["open_time"]}' for r in te).encode()).hexdigest()
    manifest = dict(version=version, kind=candidate.KIND, market=market, symbols=symbols, base_version='auto-train', origin='aprendizaje_automatico',
                    created_at=now.isoformat(), contract=spec, status='evaluado_prueba_sellada', validated=False, experimental=True,
                    stock_model_reused=False, selection_sha256=frozen, sealed_test_sha256=candidate._sha(folder / 'sealed-test.json'),
                    thresholds=published, thresholds_frozen=thresholds, calibration=selection['calibration'],
                    horizon_minutes=neural.H, cost=neural.COST, provenance=provenance, cuts=cuts,
                    test_sealed=dict(rows=len(te), sha256=test_hash, fresh=cuts.get('fresh', False), examined_until_before_ms=until),
                    artifacts=selection['artifacts'], summary=candidate._brief(selection, sealed),
                    versions=dict(numpy=np.__version__, sklearn=sklearn.__version__, python=candidate._python()),
                    code_sha256=dict(trainer=candidate._sha(Path(__file__)), candidate=candidate._sha(Path(candidate.__file__)),
                                     neural=candidate._sha(Path(neural.__file__))),
                    limitations=candidate.limitations(market, selection, sealed), comparison=comparison, decision=decision)
    (folder / 'manifest.json').write_text(json.dumps(manifest, indent=1), encoding='utf-8')
    result.update(status=decision['status'], version=version, decision=decision, comparison=comparison,
                  thresholds=published, brief=manifest['summary'])
    return _finish(run_dir, result, started)


def _finish(run_dir, result, started):
    result['finished_at'] = datetime.now(timezone.utc).isoformat()
    result['seconds'] = round(time.time() - started, 1)
    _write(Path(run_dir) / 'result.json', result)
    _write(Path(run_dir) / 'progress.json', dict(stage='terminado', at=result['finished_at'], status=result['status']))
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description='Entrenamiento por lotes del candidato neuronal (proceso aparte, prioridad baja)')
    parser.add_argument('--market', choices=('spot', 'futures'), required=True)
    parser.add_argument('--data', required=True)
    parser.add_argument('--models', required=True)
    parser.add_argument('--learning', required=True)
    parser.add_argument('--run-dir', required=True)
    parser.add_argument('--incumbent')
    parser.add_argument('--max-rows', type=int, default=MAX_ROWS)
    args = parser.parse_args(argv)
    result = run(args.data, args.models, args.learning, args.market, args.run_dir, args.incumbent, max_rows=args.max_rows)
    print(json.dumps({k: result.get(k) for k in ('status', 'version', 'missing', 'seconds')}, default=str))
    return 0


if __name__ == '__main__':
    sys.exit(main())
