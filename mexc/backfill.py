"""Historical public data for research, kept apart from the live journal.

Futures: GET /api/v1/contract/kline/{s} with start/end (max 2000 bars per request) reaches
about 30 days of Min1 bars; GET /api/v1/contract/funding_rate/history gives settled rates.
Spot: GET /api/v3/klines ignores startTime/endTime for 1m/5m beyond the latest 500 bars
(checked 2026-11-19), so spot history can only be accumulated by the live collector.

Layout: <data>/futures/backfill/<SYMBOL>/<YYYY-MM-DD>.jsonl plus manifest.json with the
request window, counts, gaps and SHA256 of every file. Existing bars are never rewritten.
"""
import argparse
import hashlib
import json
import time
from datetime import datetime, timezone
from pathlib import Path

from .observation import _append, _day
from .public import MarketDataError, PublicClient

WINDOW = 2000          # bars per request (documented maximum)


def _existing(folder):
    seen = set()
    for path in sorted(folder.glob('*.jsonl')):
        seen.update(json.loads(line)['open_time'] for line in path.read_text(encoding='utf-8').splitlines() if line)
    return seen


def futures(client, data_dir, symbol, days, now=None, pause=0.2):
    now = now or datetime.now(timezone.utc)
    folder = Path(data_dir) / 'futures' / 'backfill' / symbol
    folder.mkdir(parents=True, exist_ok=True)
    seen = _existing(folder)
    end_s = int(now.timestamp()) // 60 * 60 - 60          # last fully closed minute start
    start_s = end_s - days * 86400
    added = requests = 0
    cursor = start_s
    while cursor <= end_s:
        stop = min(cursor + (WINDOW - 1) * 60, end_s)
        for attempt in range(3):              # resumable research download: bounded retries, then stop
            try:
                data = client.contract_kline(symbol, 'Min1', start_s=cursor, end_s=stop)
                break
            except MarketDataError:
                if attempt == 2:
                    raise
                time.sleep(5 * (attempt + 1))
        requests += 1
        rows = [dict(open_time=int(t) * 1000, open=o, high=h, low=lo, close=c, volume=v, source='backfill',
                     received_at=now.isoformat())
                for t, o, h, lo, c, v in zip(data['time'], data['open'], data['high'], data['low'], data['close'], data['vol'])
                if int(t) * 1000 not in seen and int(t) + 60 <= now.timestamp()]
        by_day = {}
        for row in rows:
            by_day.setdefault(_day(row['open_time']), []).append(row)
            seen.add(row['open_time'])
        for day, items in by_day.items():
            _append(folder / f'{day}.jsonl', sorted(items, key=lambda r: r['open_time']))
        added += len(rows)
        cursor = stop + 60
        time.sleep(pause)
    funding = funding_history(client, data_dir, symbol)
    times = sorted(seen)
    gaps = sum(1 for a, b in zip(times, times[1:]) if b - a != 60_000)
    manifest = dict(symbol=symbol, market='futures', endpoint='GET /api/v1/contract/kline/{symbol} interval=Min1',
                    requested=dict(start=datetime.fromtimestamp(start_s, timezone.utc).isoformat(),
                                   end=datetime.fromtimestamp(end_s, timezone.utc).isoformat()),
                    fetched_at=now.isoformat(), requests=requests, added=added, total_bars=len(times), gaps=gaps,
                    first=times and datetime.fromtimestamp(times[0] / 1000, timezone.utc).isoformat(),
                    last=times and datetime.fromtimestamp(times[-1] / 1000, timezone.utc).isoformat(),
                    funding_added=funding,
                    files={p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(folder.glob('*.jsonl'))})
    runs = []
    manifest_path = folder / 'manifest.json'
    if manifest_path.exists():
        runs = json.loads(manifest_path.read_text(encoding='utf-8')).get('runs', [])
    runs.append({k: v for k, v in manifest.items() if k != 'files'})
    manifest_path.write_text(json.dumps(dict(manifest, runs=runs), indent=1), encoding='utf-8')
    return manifest


def funding_history(client, data_dir, symbol):
    path = Path(data_dir) / 'futures' / 'funding' / f'{symbol}.jsonl'
    seen = set()
    if path.exists():
        seen = {json.loads(line)['settle_ms'] for line in path.read_text(encoding='utf-8').splitlines() if line}
    history = client.funding_history(symbol, page_size=1000)
    rows = [dict(settle_ms=int(r['settleTime']), rate=str(r['fundingRate']), cycle_hours=r.get('collectCycle'))
            for r in sorted(history.get('resultList', []), key=lambda r: r['settleTime']) if int(r['settleTime']) not in seen]
    _append(path, rows)
    return len(rows)


def main(argv=None):
    parser = argparse.ArgumentParser(description='Histórico público MEXC para investigación (solo GET)')
    parser.add_argument('--market', choices=('futures', 'spot'), required=True)
    parser.add_argument('--symbols', required=True, help='Separados por coma, p. ej. BTC_USDT,SOL_USDT')
    parser.add_argument('--days', type=int, default=30)
    parser.add_argument('--data', default='observation-data/mexc')
    args = parser.parse_args(argv)
    if args.market == 'spot':
        raise SystemExit('Spot: la API pública solo devuelve las últimas 500 barras de 1m; la historia se acumula con la '
                         'observación en vivo. No hay descarga histórica que hacer.')
    if not 1 <= args.days <= 30:
        raise SystemExit('Futuros: la API pública ofrece unos 30 días de barras Min1')
    client = PublicClient(timeout=30)
    for symbol in [s.strip().upper() for s in args.symbols.split(',') if s.strip()]:
        m = futures(client, args.data, symbol, args.days)
        print(json.dumps({k: m[k] for k in ('symbol', 'requests', 'added', 'total_bars', 'gaps', 'first', 'last', 'funding_added')}))


if __name__ == '__main__':
    main()


def incremental(client, data_dir, symbol, now=None, days=30, max_requests=20, pause=0.2):
    """Resumable, budgeted download of the public Min1 history: only what is missing since the last stored bar
    (or the last `days` days for a new symbol), at most max_requests requests per call. Existing bars are never rewritten."""
    now = now or datetime.now(timezone.utc)
    folder = Path(data_dir) / 'futures' / 'backfill' / symbol
    folder.mkdir(parents=True, exist_ok=True)
    end_s = int(now.timestamp()) // 60 * 60 - 60
    files = sorted(folder.glob('*.jsonl'))
    last_s = None
    for path in reversed(files):
        lines = [x for x in path.read_text(encoding='utf-8').splitlines() if x]
        if lines:
            last_s = json.loads(lines[-1])['open_time'] // 1000
            break
    start_s = end_s - days * 86400 if last_s is None else max(last_s + 60, end_s - days * 86400)
    added = requests = 0
    cursor = start_s
    while cursor <= end_s and requests < max_requests:
        stop = min(cursor + (WINDOW - 1) * 60, end_s)
        data = client.contract_kline(symbol, 'Min1', start_s=cursor, end_s=stop)
        requests += 1
        rows = [dict(open_time=int(t) * 1000, open=o, high=h, low=lo, close=c, volume=v, source='backfill', received_at=now.isoformat())
                for t, o, h, lo, c, v in zip(data['time'], data['open'], data['high'], data['low'], data['close'], data['vol'])
                if int(t) * 1000 > (last_s or 0) * 1000 and int(t) + 60 <= now.timestamp()]
        by_day = {}
        for row in sorted(rows, key=lambda r: r['open_time']):
            by_day.setdefault(_day(row['open_time']), []).append(row)
            last_s = max(last_s or 0, row['open_time'] // 1000)
        for day, items in by_day.items():
            _append(folder / f'{day}.jsonl', items)
        added += len(rows)
        cursor = stop + 60
        time.sleep(pause)
    return dict(symbol=symbol, added=added, requests=requests, complete=cursor > end_s, last=last_s)
