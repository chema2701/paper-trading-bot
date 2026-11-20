"""Own crypto neural model: data contract, cost-aware targets, temporal splits, baselines, registry.

This model NEVER decides orders in this version. The active decision policy stays the
experimental rule set mexc-rules-v1 until a candidate is (1) better than simple
references on validation, (2) evaluated ONCE on the sealed test part, and (3) promoted
explicitly by the owner. The frozen stock model is not used, imported or adapted.

Data: closed 1-minute bars from the live journal (<data>/<market>/bars) and, for futures,
the public backfill (<data>/futures/backfill); settled funding rates for futures.
Targets (horizon H=15 min, entry at the next bar open, exit H bars later):
  long_net   = exit/entry - 1 > COST
  short_net  = entry/exit - 1 > COST           (futures only)
  COST = 2 x 0.05% taker + 0.02% spread allowance = 0.12%
Splits: chronological on pooled timestamps, train 60% / validation 20% / test 20%,
with an embargo of H+1 minutes between parts. The test part is sealed (size and hash only).
"""
import argparse
import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

VERSION = 'mexc-nn-features-v1'
H = 15
WARMUP = 60
COST = 0.0012
MIN_TRAIN_ROWS = 20_000
MIN_DAYS = 7
BASE_FEATURES = ['r1', 'r5', 'r15', 'r60', 'vol15', 'vol60', 'range15', 'relvol15', 'relvol60', 'hour_sin', 'hour_cos']
FUTURES_FEATURES = BASE_FEATURES + ['funding_last']
TARGETS = dict(spot=['long_net'], futures=['long_net', 'short_net'])


def contract(market):
    obj = dict(version=VERSION, market=market, bar='1m closed', warmup=WARMUP, horizon_minutes=H, cost=COST,
               entry='open[t+1]', exit='open[t+1+H]', features=FUTURES_FEATURES if market == 'futures' else BASE_FEATURES,
               targets=TARGETS[market], funding='last settled rate at or before t; rows without it are dropped',
               stock_model_reused=False, probabilities='only from a trained and evaluated model; none are invented')
    obj['sha256'] = hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()
    return obj


def _read(folder):
    rows = []
    for path in sorted(Path(folder).glob('*.jsonl')) if Path(folder).exists() else []:
        rows.extend(json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line)
    return rows


def load(data_dir, market, symbol):
    data_dir = Path(data_dir)
    live = _read(data_dir / market / 'bars' / symbol)
    back = _read(data_dir / market / 'backfill' / symbol) if market == 'futures' else []
    merged = {}
    for source, rows in (('live', live), ('backfill', back)):
        for row in rows:
            merged.setdefault(row['open_time'], dict(row, source=source))
    bars = [merged[k] for k in sorted(merged)]
    funding = {}
    if market == 'futures':
        for row in _read_file(data_dir / 'futures' / 'funding' / f'{symbol}.jsonl'):
            funding[row['settle_ms']] = float(row['rate'])
    return bars, sorted(funding.items()), dict(live=len(live), backfill=len(back), merged=len(bars))


def _read_file(path):
    return [json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line] if path.exists() else []


def rows_for(bars, funding, market, symbol):
    out, run = [], []
    for bar in bars:
        if run and bar['open_time'] - run[-1]['open_time'] != 60_000:
            out.extend(_segment(run, funding, market, symbol))
            run = []
        run.append(bar)
    out.extend(_segment(run, funding, market, symbol))
    return out


def _arrays(seg):
    return ([float(b['open']) for b in seg], [float(b['close']) for b in seg], [float(b['high']) for b in seg],
            [float(b['low']) for b in seg], [float(b['volume']) for b in seg])


def _features(seg, arrays, t, market, funding, settles):
    """Feature row for closed bar t (needs t >= WARMUP). Only data at or before bar t is used.

    Returns None when an input is unusable or, in futures, no settled funding is known (never invented).
    Shared by training (rows_for) and live inference (mexc.forecast) so both use the same contract.
    """
    import bisect
    o, c, hi, lo, v = arrays
    if min(c[t - WARMUP:t + 1]) <= 0:
        return None
    logs15 = [math.log(c[i] / c[i - 1]) for i in range(t - 14, t + 1)]
    logs60 = [math.log(c[i] / c[i - 1]) for i in range(t - 59, t + 1)]
    mean15, mean60 = sum(v[t - 14:t + 1]) / 15, sum(v[t - 59:t + 1]) / 60
    hour = (seg[t]['open_time'] // 60_000 % 1440) / 60
    row = dict(open_time=seg[t]['open_time'],
               r1=math.log(c[t] / c[t - 1]), r5=math.log(c[t] / c[t - 5]), r15=math.log(c[t] / c[t - 15]),
               r60=math.log(c[t] / c[t - 60]), vol15=_std(logs15), vol60=_std(logs60),
               range15=sum((hi[i] - lo[i]) / c[i] for i in range(t - 14, t + 1)) / 15,
               relvol15=v[t] / mean15 if mean15 > 0 else 0.0, relvol60=v[t] / mean60 if mean60 > 0 else 0.0,
               hour_sin=math.sin(2 * math.pi * hour / 24), hour_cos=math.cos(2 * math.pi * hour / 24))
    if market == 'futures':
        k = bisect.bisect_right(settles, seg[t]['open_time']) - 1
        if k < 0:
            return None                                     # funding unknown: dropped, never invented
        row['funding_last'] = funding[k][1]
    return row


def _rules_signal(arrays, t):
    """Reference only: mexc-rules-v1 trend conditions on bar t (float EMA; no spread or cooldown filter)."""
    o, c, hi, lo, v = arrays
    window = c[max(0, t - 99):t + 1]
    fast = slow = window[0]
    kf, ks = 2 / 21, 2 / 51
    for x in window[1:]:
        fast, slow = x * kf + fast * (1 - kf), x * ks + slow * (1 - ks)
    ret = c[t] / c[t - 15] - 1
    rng = (max(hi[t - 29:t + 1]) - min(lo[t - 29:t + 1])) / c[t]
    calm = rng <= 0.03
    return int(calm and c[t] > fast > slow and ret > 0), int(calm and c[t] < fast < slow and ret < 0)


def _segment(seg, funding, market, symbol):
    out = []
    arrays = _arrays(seg)
    o = arrays[0]
    settles = [s for s, _ in funding]
    for t in range(WARMUP, len(seg) - H - 1):
        if o[t + 1] <= 0 or o[t + 1 + H] <= 0:
            continue
        feats = _features(seg, arrays, t, market, funding, settles)
        if feats is None:
            continue
        row = dict(symbol=symbol, **feats)
        move = o[t + 1 + H] / o[t + 1] - 1
        row['move'] = move                                  # realized outcome (not a feature)
        row['rules_long'], row['rules_short'] = _rules_signal(arrays, t)
        row['long_net'] = int(move > COST)
        if market == 'futures':
            row['short_net'] = int(o[t + 1] / o[t + 1 + H] - 1 > COST)
        out.append(row)
    return out


def _std(xs):
    m = sum(xs) / len(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / (len(xs) - 1))


def split(rows):
    times = sorted({r['open_time'] for r in rows})
    if len(times) < 10:
        return [], [], [], {}
    a, b = times[int(len(times) * .6)], times[int(len(times) * .8)]
    gap = (H + 1) * 60_000
    train = [r for r in rows if r['open_time'] < a - gap]
    valid = [r for r in rows if a <= r['open_time'] < b - gap]
    test = [r for r in rows if r['open_time'] >= b]
    return train, valid, test, dict(train_end=a - gap, validation_start=a, validation_end=b - gap, test_start=b)


def _metrics(y, p):
    from sklearn.metrics import brier_score_loss, log_loss, roc_auc_score
    out = dict(brier=float(brier_score_loss(y, p)), log_loss=float(log_loss(y, p, labels=[0, 1])), frequency=float(sum(y) / len(y)),
               mean_probability=float(sum(p) / len(p)))
    out['auc'] = float(roc_auc_score(y, p)) if 0 < sum(y) < len(y) else None
    return out


def train(data_dir, models_dir, market, symbols, now=None, min_train=MIN_TRAIN_ROWS, min_days=MIN_DAYS):
    """Builds the dataset, fits references and the MLP on train, scores on validation, seals test."""
    now = now or datetime.now(timezone.utc)
    spec = contract(market)
    rows, provenance = [], {}
    for symbol in symbols:
        bars, funding, counts = load(data_dir, market, symbol)
        provenance[symbol] = dict(counts, funding_points=len(funding),
                                  first=bars and datetime.fromtimestamp(bars[0]['open_time'] / 1000, timezone.utc).isoformat(),
                                  last=bars and datetime.fromtimestamp(bars[-1]['open_time'] / 1000, timezone.utc).isoformat())
        rows.extend(rows_for(bars, funding, market, symbol))
    tr, va, te, cuts = split(rows)
    days = len({r['open_time'] // 86_400_000 for r in rows})
    report = dict(contract=spec, market=market, symbols=symbols, created_at=now.isoformat(), provenance=provenance,
                  rows=len(rows), days=days, train=len(tr), validation=len(va),
                  test_sealed=dict(rows=len(te), sha256=hashlib.sha256(','.join(f'{r["symbol"]}:{r["open_time"]}' for r in te).encode()).hexdigest()),
                  cuts=cuts, status='datos_insuficientes', decides=False, active_policy='mexc-rules-v1')
    missing = []
    if len(tr) < min_train:
        missing.append(f'Filas de entrenamiento {len(tr)} de {min_train} necesarias')
    if days < min_days:
        missing.append(f'Días con datos {days} de {min_days} necesarios')
    report['missing'] = missing
    if missing:
        return _register(models_dir, market, report, None)
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    from sklearn.neural_network import MLPClassifier
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    import sklearn
    features = spec['features']
    X_tr = np.array([[r[f] for f in features] for r in tr], dtype=float)
    X_va = np.array([[r[f] for f in features] for r in va], dtype=float)
    results, models = {}, {}
    for target in spec['targets']:
        y_tr = np.array([r[target] for r in tr])
        y_va = np.array([r[target] for r in va])
        prior = float(y_tr.mean())
        clip = lambda p: np.clip(p, 1e-6, 1 - 1e-6)
        logistic = make_pipeline(StandardScaler(), LogisticRegression(max_iter=500)).fit(X_tr, y_tr)
        mlp = make_pipeline(StandardScaler(), MLPClassifier(hidden_layer_sizes=(16, 8), alpha=1e-3, max_iter=200,
                                                             random_state=7)).fit(X_tr, y_tr)
        scores = dict(prior=_metrics(y_va, clip(np.full(len(y_va), prior))),
                      logistic=_metrics(y_va, clip(logistic.predict_proba(X_va)[:, 1])),
                      mlp=_metrics(y_va, clip(mlp.predict_proba(X_va)[:, 1])))
        best_reference = min(scores['prior']['brier'], scores['logistic']['brier'])
        results[target] = dict(train_frequency=prior, validation=scores,
                               mlp_beats_references=scores['mlp']['brier'] < best_reference,
                               brier_delta_vs_best_reference=scores['mlp']['brier'] - best_reference)
        models[target] = mlp
    report.update(status='candidato_entrenado', results=results,
                  versions=dict(numpy=np.__version__, sklearn=sklearn.__version__),
                  promotion='Pendiente: requiere evaluación única en la prueba sellada y decisión explícita del propietario. '
                            'Este candidato no decide órdenes.')
    return _register(models_dir, market, report, models)


def _register(models_dir, market, report, models):
    stamp = datetime.fromisoformat(report['created_at']).strftime('%Y%m%dT%H%M%SZ')
    version = f'mexc-mlp-{market}-{stamp}'
    folder = Path(models_dir) / market / version
    folder.mkdir(parents=True, exist_ok=False)
    report['version'] = version
    report['code_sha256'] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    if models:
        import joblib
        for target, model in models.items():
            path = folder / f'{target}.joblib'
            joblib.dump(model, path)
            report.setdefault('artifacts', {})[target] = hashlib.sha256(path.read_bytes()).hexdigest()
    (folder / 'manifest.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    return report


def latest(models_dir, market):
    folder = Path(models_dir) / market
    manifests = sorted(folder.glob('*/manifest.json')) if folder.exists() else []
    return json.loads(manifests[-1].read_text(encoding='utf-8')) if manifests else None


def data_summary(data_dir, market, symbols):
    """Cheap inventory (line counts) for the dashboard."""
    out = {}
    for symbol in symbols:
        counts = {}
        for source in ('bars', 'backfill'):
            folder = Path(data_dir) / market / source / symbol
            files = sorted(folder.glob('*.jsonl')) if folder.exists() else []
            counts[source] = dict(files=len(files), bars=sum(sum(1 for _ in open(f, 'rb')) for f in files))
        out[symbol] = counts
    return out


def status(data_dir, models_dir, market, symbols):
    summary = data_summary(data_dir, market, symbols)
    bars = sum(v['bars']['bars'] + v['backfill']['bars'] for v in summary.values())
    candidate = latest(models_dir, market)
    needs = []
    if not symbols:
        needs.append('Configura símbolos de este mercado')
    approx_rows = int(bars * .6)
    if approx_rows < MIN_TRAIN_ROWS:
        needs.append(f'Barras disponibles {bars}: se necesitan unas {int(MIN_TRAIN_ROWS / .6)} para {MIN_TRAIN_ROWS} filas de entrenamiento')
    if market == 'spot':
        needs.append('Spot: la API pública no ofrece historia de 1m más allá de 500 barras; solo la observación en vivo acumula datos')
    return dict(active_policy='mexc-rules-v1', model_decides=False, contract=contract(market)['version'], data=summary,
                bars=bars, needs=needs, candidate=candidate and {k: candidate.get(k) for k in
                ('version', 'status', 'created_at', 'rows', 'days', 'train', 'validation', 'test_sealed', 'results', 'missing', 'promotion')})


def main(argv=None):
    parser = argparse.ArgumentParser(description='Entrenar candidato neuronal MEXC (no decide órdenes)')
    parser.add_argument('command', choices=('train', 'status'))
    parser.add_argument('--market', choices=('spot', 'futures'), required=True)
    parser.add_argument('--symbols', required=True)
    parser.add_argument('--data', default='observation-data/mexc')
    parser.add_argument('--models', default='runtime/mexc/models')
    args = parser.parse_args(argv)
    symbols = [s.strip().upper() for s in args.symbols.split(',') if s.strip()]
    if args.command == 'status':
        print(json.dumps(status(args.data, args.models, args.market, symbols), indent=1))
        return
    report = train(args.data, args.models, args.market, symbols)
    brief = {k: report.get(k) for k in ('version', 'status', 'rows', 'days', 'train', 'validation', 'missing')}
    brief['test_sealed'] = report['test_sealed']['rows']
    for target, res in (report.get('results') or {}).items():
        brief[target] = {name: round(m['brier'], 6) for name, m in res['validation'].items()} | dict(mlp_beats=res['mlp_beats_references'])
    print(json.dumps(brief, indent=1))


if __name__ == '__main__':
    main()
