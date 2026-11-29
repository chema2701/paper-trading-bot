"""Download public 1 h candles and funding history for viabilidad-v1 (research only, GET only, no credentials).

usage: python backtests/viabilidad_v1/fetch.py <out dir> <source: okx_spot|okx_swap|mexc_futures|mexc_funding|binance_funding|okx_funding|manifest>
Each source is resumable: an asset whose CSV already covers the range is skipped. Writes only into <out dir>.
"""
import csv
import hashlib
import json
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
PROTOCOL = json.loads((HERE / 'protocol.json').read_text(encoding='utf-8'))
ASSETS = PROTOCOL['universe']['assets']
START = int(datetime(2022, 1, 1, tzinfo=timezone.utc).timestamp() * 1000)
END = int(datetime(2026, 11, 28, tzinfo=timezone.utc).timestamp() * 1000)
HOUR = 3_600_000
UA = 'research-client/1.0'
ALLOWED = ('https://www.okx.com/api/v5/market/history-candles', 'https://www.okx.com/api/v5/public/funding-rate-history',
           'https://contract.mexc.com/api/v1/contract/kline/', 'https://contract.mexc.com/api/v1/contract/funding_rate/history',
           'https://fapi.binance.com/fapi/v1/fundingRate')


def get(url, params, pace=0.15, tries=5):
    full = url + '?' + urllib.parse.urlencode(params)
    if not full.startswith(ALLOWED):
        raise ValueError(full)
    for attempt in range(tries):
        time.sleep(pace * (1 + 4 * attempt))
        try:
            req = urllib.request.Request(full, headers={'User-Agent': UA, 'Accept': 'application/json'})
            with urllib.request.urlopen(req, timeout=20) as r:
                return json.loads(r.read())
        except Exception as error:  # noqa: BLE001  (network: retried with backoff, then raised)
            last = error
            time.sleep(2 * (attempt + 1))
    raise RuntimeError(f'{full}: {last}')


def write(path, header, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix('.tmp')
    with tmp.open('w', newline='', encoding='utf-8') as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)
    tmp.replace(path)


def okx_candles(out, kind):
    from concurrent.futures import ThreadPoolExecutor     # 4 workers: ~6 req/s, below OKX's 10 req/s for history-candles
    with ThreadPoolExecutor(4) as pool:
        list(pool.map(lambda a: okx_asset(out, kind, a), ASSETS))


def okx_asset(out, kind, a):
    if True:
        inst = f'{a}-USDT' + ('-SWAP' if kind == 'swap' else '')
        path = out / f'okx_{kind}' / f'{a}.csv'
        if path.exists():
            return
        rows, after = {}, END
        while True:
            data = get('https://www.okx.com/api/v5/market/history-candles', dict(instId=inst, bar='1H', after=after, limit=100))
            if data.get('code') != '0':
                raise RuntimeError(f'{inst}: {data}')
            batch = data['data']
            if not batch:
                break
            for b in batch:
                ts = int(b[0])
                if START <= ts < END and b[8] == '1':
                    rows[ts] = (ts, b[1], b[2], b[3], b[4], b[7])     # quote volume
            oldest = min(int(b[0]) for b in batch)
            if oldest <= START:
                break
            after = oldest
        write(path, ('open_time', 'open', 'high', 'low', 'close', 'quote_volume'), [rows[k] for k in sorted(rows)])
        print(inst, len(rows), flush=True)


def mexc_futures(out):
    step = 30 * 24 * HOUR
    for a in ASSETS:
        path = out / 'mexc_futures' / f'{a}.csv'
        if path.exists():
            continue
        rows = {}
        for s in range(START, END, step):
            e = min(s + step, END) - HOUR
            data = get(f'https://contract.mexc.com/api/v1/contract/kline/{a}_USDT', dict(interval='Min60', start=s // 1000, end=e // 1000), pace=0.25)
            if not data.get('success'):
                raise RuntimeError(f'{a}: {data}')
            d = data['data']
            for i, t in enumerate(d.get('time', [])):
                ts = int(t) * 1000
                if START <= ts < END:
                    rows[ts] = (ts, d['open'][i], d['high'][i], d['low'][i], d['close'][i], d['amount'][i])
        write(path, ('open_time', 'open', 'high', 'low', 'close', 'quote_volume'), [rows[k] for k in sorted(rows)])
        print('mexc', a, len(rows), flush=True)


def mexc_funding(out):
    for a in ASSETS:
        path = out / 'mexc_funding' / f'{a}.csv'
        if path.exists():
            continue
        rows, page = {}, 1
        while True:
            data = get('https://contract.mexc.com/api/v1/contract/funding_rate/history', dict(symbol=f'{a}_USDT', page_num=page, page_size=100), pace=0.3)
            if not data.get('success'):
                raise RuntimeError(f'{a}: {data}')
            for r in data['data']['resultList']:
                rows[int(r['settleTime'])] = (int(r['settleTime']), r['fundingRate'])
            if page >= data['data']['totalPage']:
                break
            page += 1
        write(path, ('settle_ms', 'rate'), [rows[k] for k in sorted(rows)])
        print('funding', a, len(rows), flush=True)


def okx_funding(out):
    for a in ASSETS:
        path = out / 'okx_funding' / f'{a}.csv'
        if path.exists():
            continue
        rows, after = {}, END
        while True:
            data = get('https://www.okx.com/api/v5/public/funding-rate-history', dict(instId=f'{a}-USDT-SWAP', after=after, limit=100), pace=0.25)
            batch = data.get('data') or []
            if not batch:
                break
            for r in batch:
                rows[int(r['fundingTime'])] = (int(r['fundingTime']), r['realizedRate'] or r['fundingRate'])
            after = min(int(r['fundingTime']) for r in batch)
        write(path, ('settle_ms', 'rate'), [rows[k] for k in sorted(rows)])
        print('okx funding', a, len(rows), flush=True)


def binance_funding(out):
    """Amendment A1: public Binance USD-M funding history, proxy where MEXC has no record. Times rounded to the hour."""
    for a in ASSETS:
        path = out / 'binance_funding' / f'{a}.csv'
        if path.exists():
            continue
        rows, start = {}, START
        while start < END:
            batch = get('https://fapi.binance.com/fapi/v1/fundingRate', dict(symbol=f'{a}USDT', startTime=start, endTime=END, limit=1000), pace=0.3)
            if not batch:
                break
            for r in batch:
                t = int(round(int(r['fundingTime']) / HOUR)) * HOUR
                rows[t] = (t, r['fundingRate'])
            start = int(batch[-1]['fundingTime']) + 1
            if len(batch) < 1000:
                break
        write(path, ('settle_ms', 'rate'), [rows[k] for k in sorted(rows)])
        print('binance funding', a, len(rows), flush=True)


def manifest(out):
    files = sorted(p for p in out.rglob('*.csv'))
    m = {str(p.relative_to(out)).replace('\\', '/'): hashlib.sha256(p.read_bytes()).hexdigest() for p in files}
    (out / 'manifest.json').write_text(json.dumps(dict(created=datetime.now(timezone.utc).isoformat(), files=m), indent=1), encoding='utf-8')
    print(len(m), 'files')


if __name__ == '__main__':
    out, source = Path(sys.argv[1]), sys.argv[2]
    dict(okx_spot=lambda: okx_candles(out, 'spot'), okx_swap=lambda: okx_candles(out, 'swap'), mexc_futures=lambda: mexc_futures(out),
         mexc_funding=lambda: mexc_funding(out), binance_funding=lambda: binance_funding(out), okx_funding=lambda: okx_funding(out), manifest=lambda: manifest(out))[source]()
