"""Independent crypto dataset preparation and baseline evaluation.

Does NOT import, reuse or adapt the frozen stock MLP, its scaler, thresholds or the
prospective protocol. Crypto trades 24/7 with different microstructure, so the
contract below is defined from scratch and versioned separately.

Splits are chronological (train 60% / validation 20% / test 20%) with an embargo
of HORIZON bars between parts. The test part is SEALED: only its size and a hash
of its timestamps are recorded; nothing is fitted or scored on it here.
"""
import argparse
import hashlib
import json
import math
from pathlib import Path

VERSION = 'mexc-crypto-features-v1'
WARMUP, HORIZON = 15, 5
FEATURES = ['return_1', 'return_5', 'return_15', 'volatility_15', 'range_15', 'relative_volume_15', 'hour_sin', 'hour_cos']
CONTRACT = dict(version=VERSION, bar='1m closed', warmup=f'{WARMUP} consecutive bars; reset at gaps', horizon_minutes=HORIZON,
                target='up_5m: close[t+5] > close[t]; zero return is class 0', features=FEATURES,
                clock='UTC hour of day (24/7 market)', stock_model_reused=False)
CONTRACT_SHA = hashlib.sha256(json.dumps(CONTRACT, sort_keys=True).encode()).hexdigest()


def load_bars(data_dir, market, symbol):
    folder = Path(data_dir) / market / 'bars' / symbol
    bars = []
    for path in sorted(folder.glob('*.jsonl')):
        bars.extend(json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line)
    return sorted({b['open_time']: b for b in bars}.values(), key=lambda b: b['open_time'])


def dataset(bars):
    rows, segment = [], []
    for bar in bars:
        if segment and bar['open_time'] - segment[-1]['open_time'] != 60_000:
            rows.extend(_segment_rows(segment))
            segment = []
        segment.append(bar)
    rows.extend(_segment_rows(segment))
    return rows


def _segment_rows(seg):
    out = []
    close = [float(b['close']) for b in seg]
    for t in range(WARMUP, len(seg) - HORIZON):
        if min(close[t - WARMUP:t + HORIZON + 1]) <= 0:
            continue
        logs = [math.log(close[i] / close[i - 1]) for i in range(t - WARMUP + 1, t + 1)]
        mean = sum(logs) / len(logs)
        volumes = [float(b['volume']) for b in seg[t - WARMUP + 1:t + 1]]
        avg_volume = sum(volumes) / len(volumes)
        hour = (seg[t]['open_time'] // 60_000 % 1440) / 60
        out.append(dict(open_time=seg[t]['open_time'],
            return_1=math.log(close[t] / close[t - 1]), return_5=math.log(close[t] / close[t - 5]),
            return_15=math.log(close[t] / close[t - 15]),
            volatility_15=math.sqrt(sum((x - mean) ** 2 for x in logs) / (len(logs) - 1)),
            range_15=sum((float(b['high']) - float(b['low'])) / float(b['close']) for b in seg[t - WARMUP + 1:t + 1]) / WARMUP,
            relative_volume_15=(float(seg[t]['volume']) / avg_volume) if avg_volume > 0 else 0.0,
            hour_sin=math.sin(2 * math.pi * hour / 24), hour_cos=math.cos(2 * math.pi * hour / 24),
            up_5m=1 if close[t + HORIZON] > close[t] else 0))
    return out


def split(rows):
    n = len(rows)
    a, b = int(n * .6), int(n * .8)
    train = rows[:max(0, a - HORIZON)]
    valid = rows[a:max(a, b - HORIZON)]
    test = rows[b:]
    return train, valid, test


def evaluate(rows, minimum=500):
    train, valid, test = split(rows)
    report = dict(contract=CONTRACT, contract_sha256=CONTRACT_SHA, rows=len(rows), train=len(train), validation=len(valid),
                  test_sealed=dict(rows=len(test), timestamps_sha256=hashlib.sha256(
                      ','.join(str(r['open_time']) for r in test).encode()).hexdigest()),
                  model='none: baseline only', conclusion=None)
    if len(train) < minimum or len(valid) < minimum // 4:
        report['conclusion'] = f'Datos insuficientes (mínimo {minimum} filas de entrenamiento); seguir observando'
        return report
    prior = sum(r['up_5m'] for r in train) / len(train)
    brier = lambda p: sum((p - r['up_5m']) ** 2 for r in valid) / len(valid)
    report['baselines'] = dict(train_prior=prior, validation_brier_prior=brier(prior), validation_brier_half=brier(.5),
                               validation_frequency=sum(r['up_5m'] for r in valid) / len(valid))
    report['conclusion'] = 'Referencia calculada; ningún modelo evaluado ni autorizado para operar'
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description='Dataset y referencia independientes para cripto MEXC')
    parser.add_argument('--data', default='observation-data/mexc')
    parser.add_argument('--market', choices=('spot', 'futures'), required=True)
    parser.add_argument('--symbol', required=True)
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    output = Path(args.output)
    if output.exists():
        raise SystemExit('La salida debe ser un directorio nuevo')
    report = evaluate(dataset(load_bars(args.data, args.market, args.symbol)))
    report.update(market=args.market, symbol=args.symbol)
    output.mkdir(parents=True)
    (output / 'report.json').write_text(json.dumps(report, indent=1), encoding='utf-8')
    print(json.dumps(dict(rows=report['rows'], conclusion=report['conclusion'])))


if __name__ == '__main__':
    main()
