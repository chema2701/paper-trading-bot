"""Fixed-origin market-data GET, immutable raw pages and strict data auditing."""
import gzip
import http.client
import json
import re
import ssl
import time
from pathlib import Path
from urllib.parse import urlencode

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from .common import ResearchError, load_json, save_json, sha, utc

HOST = 'data.alpaca.markets'
ENDPOINT = '/v2/stocks/bars'
COLUMNS = ['symbol', 'timestamp', 'open', 'high', 'low', 'close', 'volume', 'trade_count', 'vwap']


class MarketGET:
    """No trading host, arbitrary URL, redirects, POST method, or broker imports."""
    def __init__(self, credential_file):
        try:
            cfg = load_json(credential_file)
        except (OSError, ValueError):
            raise ResearchError('Cannot read existing paper credential file; no request made.') from None
        if cfg.get('mode') != 'alpaca_paper' or cfg.get('base_url') != 'https://paper-api.alpaca.markets':
            raise ResearchError('Only credentials explicitly configured for paper are accepted.')
        keys = [cfg.get('key_id'), cfg.get('secret')]
        if any(not isinstance(x, str) or not x.strip() or '<' in x or '\r' in x or '\n' in x for x in keys):
            raise ResearchError('Missing valid paper market-data credentials.')
        self._headers = {'APCA-API-KEY-ID': keys[0], 'APCA-API-SECRET-KEY': keys[1], 'Accept': 'application/json'}
        self._last = 0.

    def get_bars(self, params):
        allowed = {'symbols', 'timeframe', 'start', 'end', 'limit', 'adjustment', 'feed', 'sort', 'asof', 'currency', 'page_token'}
        if set(params) - allowed or params.get('timeframe') != '1Min' or params.get('feed') not in ('iex', 'sip'):
            raise ResearchError('Market-data request outside fixed bar contract.')
        for attempt in range(3):
            time.sleep(max(0., .51 - (time.monotonic() - self._last)))
            self._last = time.monotonic()
            conn = http.client.HTTPSConnection(HOST, timeout=45, context=ssl.create_default_context())
            try:
                conn.request('GET', ENDPOINT + '?' + urlencode(params), headers=self._headers)
                response = conn.getresponse()
                if response.status in (429, 500, 502, 503, 504) and attempt < 2:
                    time.sleep(2 ** attempt)
                    continue
                if response.status != 200:
                    raise ResearchError(f'Market-data GET HTTP {response.status}; response body hidden. No fallback or feed switch.')
                raw = response.read(32 * 1024 * 1024 + 1)
                if len(raw) > 32 * 1024 * 1024:
                    raise ResearchError('Market-data response exceeds size limit.')
                try:
                    obj = json.loads(raw)
                except (ValueError, UnicodeError):
                    raise ResearchError('Invalid market-data JSON; no fallback.') from None
                if not isinstance(obj, dict) or not isinstance(obj.get('bars'), dict):
                    raise ResearchError('Unexpected historical bars response schema.')
                return obj, raw
            except (OSError, http.client.HTTPException):
                if attempt == 2:
                    raise ResearchError('Market-data GET transport failed after three attempts; remote details hidden.') from None
            finally:
                conn.close()
        raise ResearchError('Market-data GET exhausted retries.')


def download(cfg, destination, credential_file):
    root = Path(destination)
    root.mkdir(parents=True, exist_ok=False)
    (root / 'raw').mkdir()
    start, end = utc(cfg['start']), utc(cfg['end'])
    if end <= start or end > pd.Timestamp.now(tz='UTC').floor('min') - pd.Timedelta(minutes=20):
        raise ResearchError('Require an entirely historical start/end interval, at least 20 minutes old.')
    manifest = dict(schema=1, source='Alpaca historical stock bars', authenticity='provider_market_data',
                    host=HOST, endpoint=ENDPOINT, feed=cfg['feed'], adjustment='raw', currency='USD',
                    timeframe='1Min', start=str(start), end_exclusive=str(end), universe=cfg['universe'],
                    bar_timestamp='interval_start_UTC', downloaded_at=str(pd.Timestamp.now(tz='UTC')),
                    pages=[], complete=False, no_synthetic_fallback=True)
    save_json(root / 'manifest.json', manifest)
    client = MarketGET(credential_file)
    rows, token, seen = [], None, set()
    try:
        for page_no in range(10000):
            params = dict(symbols=','.join(cfg['universe']), timeframe='1Min', start=start.isoformat(),
                          end=end.isoformat(), limit=10000, adjustment='raw', feed=cfg['feed'],
                          sort='asc', asof='-', currency='USD')
            if token:
                params['page_token'] = token
            obj, raw = client.get_bars(params)
            page = root / 'raw' / f'{page_no:05d}.json.gz'
            with gzip.open(page, 'wb') as f:
                f.write(raw)
            count = 0
            for symbol, bars in obj['bars'].items():
                if symbol not in cfg['universe'] or not isinstance(bars, list):
                    raise ResearchError('Unexpected symbol or bar list from provider.')
                for b in bars:
                    try:
                        rows.append([symbol, b['t'], b['o'], b['h'], b['l'], b['c'], b['v'], b['n'], b['vw']])
                    except (KeyError, TypeError):
                        raise ResearchError('Incomplete provider OHLCV bar.') from None
                    count += 1
            manifest['pages'].append(dict(path=page.relative_to(root).as_posix(), sha256=sha(page), rows=count))
            save_json(root / 'manifest.json', manifest)
            if page_no % 10 == 0:
                print(f'Downloaded {page_no + 1} pages, {len(rows)} authentic bars', flush=True)
            token = obj.get('next_page_token')
            if not token:
                break
            if not isinstance(token, str) or token in seen:
                raise ResearchError('Repeated/invalid pagination token; incomplete dataset.')
            seen.add(token)
        else:
            raise ResearchError('Pagination limit reached; incomplete dataset.')
        if not rows:
            raise ResearchError('Provider returned zero bars for the requested interval.')
        bars = pd.DataFrame(rows, columns=COLUMNS)
        bars['timestamp'] = pd.to_datetime(bars['timestamp'], utc=True, format='mixed')
        bars = bars[(bars.timestamp >= start) & (bars.timestamp < end)].sort_values(['symbol', 'timestamp'])
        if bars.empty:
            raise ResearchError('Zero bars inside requested interval.')
        bars.to_csv(root / 'bars.csv.gz', index=False, compression={'method': 'gzip', 'mtime': 0})
        manifest.update(complete=True, rows=len(bars), bars_sha256=sha(root / 'bars.csv.gz'))
        save_json(root / 'manifest.json', manifest)
    except ResearchError as e:
        manifest['failure'] = str(e)
        save_json(root / 'manifest.json', manifest)
        raise
    return root


def minute_calendar(start, end):
    start, end = utc(start), utc(end)
    cal = xcals.get_calendar('XNYS', start=start.date(), end=end.date())
    schedule = cal.schedule.loc[str(start.date()):str(end.date())]
    frames = []
    for day, row in schedule.iterrows():
        idx = pd.date_range(row['open'], row['close'], freq='min', inclusive='left')
        idx = idx[(idx >= start) & (idx < end)]
        if len(idx):
            frames.append(pd.DataFrame({'timestamp': idx, 'session': str(day.date()),
                                        'minute': np.arange(len(idx)), 'session_minutes': len(idx)}))
    if not frames:
        raise ResearchError('No regular market sessions in requested interval.')
    return pd.concat(frames, ignore_index=True)


def audit_frame(bars, manifest, asof=None):
    if bars.empty or not set(COLUMNS).issubset(bars.columns):
        raise ResearchError('Empty bars or missing required OHLCV columns.')
    bars = bars[COLUMNS].copy()
    try:
        bars['timestamp'] = pd.to_datetime(bars['timestamp'], utc=True, format='mixed', errors='raise')
        numeric = COLUMNS[2:]
        bars[numeric] = bars[numeric].apply(pd.to_numeric, errors='raise')
    except (ValueError, TypeError):
        raise ResearchError('Invalid timestamps/numeric bars.') from None
    if bars.duplicated(['symbol', 'timestamp']).any():
        raise ResearchError('Duplicate symbol/timestamp; dataset rejected rather than silently deduplicated.')
    if not bars.symbol.isin(manifest['universe']).all():
        raise ResearchError('Unknown symbol in dataset.')
    if not np.isfinite(bars[numeric].to_numpy()).all():
        raise ResearchError('Non-finite OHLCV values.')
    p = bars[['open', 'high', 'low', 'close', 'vwap']]
    if ((p <= 0).any().any() or (bars.high < p[['open', 'low', 'close']].max(axis=1)).any()
            or (bars.low > p[['open', 'high', 'close']].min(axis=1)).any()
            or (bars.volume < 0).any() or (bars.trade_count < 0).any()):
        raise ResearchError('Invalid prices, OHLC bounds, volume or trade counts.')
    if not (bars.timestamp == bars.timestamp.dt.floor('min')).all():
        raise ResearchError('Timestamps must identify exact one-minute interval starts.')
    start, end = utc(manifest['start']), utc(manifest['end_exclusive'])
    if not ((bars.timestamp >= start) & (bars.timestamp < end)).all():
        raise ResearchError('Bars outside manifest interval.')
    asof = utc(asof) if asof is not None else pd.Timestamp.now(tz='UTC')
    if (bars.timestamp + pd.Timedelta(minutes=1) > asof).any():
        raise ResearchError('Open/future bar found; closed bars only.')
    cal = minute_calendar(start, end)
    regular = bars.merge(cal, on='timestamp', how='inner', validate='many_to_one')
    positive = (regular.volume > 0) & (regular.trade_count > 0)
    zero_count = int((~positive).sum())
    regular = regular[positive].sort_values(['symbol', 'timestamp']).reset_index(drop=True)
    coverage = []
    for symbol in manifest['universe']:
        b = regular[regular.symbol == symbol]
        coverage.append(dict(symbol=symbol, bars=len(b), expected_minutes=len(cal),
                             coverage=float(len(b) / len(cal)), sessions=int(b.session.nunique()),
                             missing_minutes=int(len(cal) - len(b))))
    daily = (regular.groupby(['symbol', 'session']).size().rename('bars').reset_index()
             .merge(cal.groupby('session').size().rename('expected_minutes'), on='session'))
    daily['coverage'] = daily.bars / daily.expected_minutes
    report = dict(source=manifest['source'], feed=manifest['feed'], adjustment=manifest['adjustment'],
                  currency=manifest['currency'], input_rows=len(bars), regular_positive_rows=len(regular),
                  outside_regular_session=int(len(bars) - len(regular) - zero_count),
                  zero_volume_or_trades_excluded=zero_count, expected_sessions=int(cal.session.nunique()),
                  first_session=cal.session.min(), last_session=cal.session.max(), coverage=coverage,
                  gaps_filled=0, vwap_outside_bar=int(((bars.vwap < bars.low) | (bars.vwap > bars.high)).sum()),
                  notes=['Raw bars; no corporate-action adjustment. Features and trades stay inside each session.',
                         'Calendar XNYS includes holidays, DST and early closes. No forward/backward filling.',
                         'IEX is a single venue when selected. Sparse bars are not consolidated market coverage.',
                         'Current fixed universe is subject to survivorship/selection bias; not point-in-time membership.'])
    return regular, cal, report, daily


def load_dataset(root):
    root = Path(root)
    m = load_json(root / 'manifest.json')
    if not m.get('complete') or m.get('authenticity') != 'provider_market_data':
        raise ResearchError('Incomplete or non-provider dataset; financial training/evaluation refused.')
    if m.get('host') != HOST or m.get('endpoint') != ENDPOINT or m.get('timeframe') != '1Min' or m.get('adjustment') != 'raw':
        raise ResearchError('Dataset source contract mismatch.')
    for page in m['pages']:
        path = (root / page['path']).resolve()
        if not path.is_relative_to(root.resolve()) or sha(path) != page['sha256']:
            raise ResearchError('Raw page path/hash mismatch.')
    if sha(root / 'bars.csv.gz') != m['bars_sha256']:
        raise ResearchError('Normalized bar file hash mismatch.')
    return pd.read_csv(root / 'bars.csv.gz'), m


def audit_dataset(root):
    bars, manifest = load_dataset(root)
    regular, cal, report, daily = audit_frame(bars, manifest)
    save_json(Path(root) / 'audit.json', report)
    daily.to_csv(Path(root) / 'coverage_by_session.csv', index=False)
    return regular, cal, report, manifest