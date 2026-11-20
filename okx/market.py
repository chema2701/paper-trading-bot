"""OKX DEMO market data: universe discovery, 1-minute bars, backfill and funding, stored under observation-data/okx-demo.

Layout (same shape the batch trainer already reads; separate root so OKX data never mixes with MEXC):
  <data>/spot/bars/<instId>/<day>.jsonl            confirmed 1m candles received live (REST /market/candles)
  <data>/futures/bars/<instId>/<day>.jsonl         same for USDT perpetuals (SWAP)
  <data>/futures/backfill/<instId>/<day>.jsonl     history (/market/history-candles) for training
  <data>/futures/funding/<instId>.jsonl            settled funding (/public/funding-rate-history)
Quotes (bid/ask) come from the public WebSocket `tickers` channel; REST tickers are the fallback.
"""
import json
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

from .client import NetworkError, OkxError

D = Decimal
UNIVERSE_DEFAULT = dict(spot=15, swap=15, refresh_minutes=30, history_days=30, backfill_requests_per_cycle=20)


def _day(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat()


def _append(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as handle:
        for row in rows:
            handle.write(json.dumps(row, separators=(',', ':')) + '\n')


def _bar(row, received):
    return dict(open_time=int(row[0]), open=float(row[1]), high=float(row[2]), low=float(row[3]), close=float(row[4]),
                volume=float(row[5]), received_at=received)


def market_of(inst_id):
    return 'futures' if inst_id.endswith('-SWAP') else 'spot'


class MarketData:
    def __init__(self, client, directory, clock):
        self.client, self.directory, self.clock = client, Path(directory), clock
        self.quotes = {}                          # inst_id -> dict(bid, ask, last, ts_ms, received, source)
        self.recent = defaultdict(lambda: deque(maxlen=400))
        self.last_bar = {}
        self.errors = []
        self.universe = dict(spot=[], swap=[], refreshed_at=None, error=None)
        self.backfill_state = {}
        self.counts = defaultdict(int)

    # ---- universe -----------------------------------------------------------------------------------
    def refresh_universe(self, instruments, settings, pinned=()):
        picked = {}
        for kind, key in (('SPOT', 'spot'), ('SWAP', 'swap')):
            rows = self.client.get('/api/v5/market/tickers', dict(instType=kind))
            ranked = []
            for row in rows:
                inst = instruments.get(row.get('instId'))
                if inst is None or not inst.tradable:
                    continue
                try:
                    last = D(row.get('last') or '0')
                    vol = D(row.get('volCcy24h') or '0')
                except ArithmeticError:
                    continue
                usd = vol if kind == 'SPOT' else vol * last
                ranked.append((usd, inst.inst_id))
                self._quote_from_ticker(row, 'rest')
            ranked.sort(reverse=True)
            picked[key] = [i for _, i in ranked[:int(settings.get(key, UNIVERSE_DEFAULT[key]))]]
        for inst_id in pinned:
            key = 'swap' if inst_id.endswith('-SWAP') else 'spot'
            if inst_id in instruments and inst_id not in picked[key]:
                picked[key].append(inst_id)
        self.universe = dict(picked, refreshed_at=self.clock().isoformat(), error=None)
        return self.universe

    def observed(self):
        return list(self.universe['spot']) + list(self.universe['swap'])

    # ---- quotes -----------------------------------------------------------------------------------------
    def _quote_from_ticker(self, row, source):
        try:
            bid, ask = D(row['bidPx']), D(row['askPx'])
        except (KeyError, ArithmeticError, TypeError):
            return
        if bid <= 0 or ask <= 0 or ask < bid:
            return
        self.quotes[row['instId']] = dict(bid=bid, ask=ask, last=D(row.get('last') or ask), ts_ms=int(row.get('ts') or 0),
                                          received=self.clock(), source=source)

    def on_ws(self, name, msg):
        if msg.get('arg', {}).get('channel') == 'tickers':
            for row in msg.get('data') or []:
                self._quote_from_ticker(row, 'websocket')

    def quote_age(self, inst_id, now=None):
        q = self.quotes.get(inst_id)
        if q is None:
            return None
        return (now or self.clock()).timestamp() - q['received'].timestamp()

    # ---- live 1m bars -------------------------------------------------------------------------------------
    def _last(self, market, inst_id):
        key = (market, inst_id)
        if key not in self.last_bar:
            folder = self.directory / market / 'bars' / inst_id
            files = sorted(folder.glob('*.jsonl')) if folder.exists() else []
            last = None
            for path in reversed(files[-2:]):
                for line in path.read_text(encoding='utf-8').splitlines()[-400:]:
                    if line:
                        bar = json.loads(line)
                        self.recent[key].append(bar)
                        last = max(last or 0, bar['open_time'])
                if last:
                    break
            self.last_bar[key] = last
        return self.last_bar[key]

    def poll_bars(self, inst_ids):
        received = self.clock().isoformat()
        self.errors = []
        for inst_id in inst_ids:
            market = market_of(inst_id)
            try:
                rows = self.client.get('/api/v5/market/candles', dict(instId=inst_id, bar='1m', limit='120'))
            except (OkxError, NetworkError) as error:
                self.errors.append(f'Velas {inst_id}: {error}')
                continue
            last = self._last(market, inst_id)
            fresh = sorted((_bar(r, received) for r in rows if len(r) > 8 and r[8] == '1'), key=lambda b: b['open_time'])
            fresh = [b for b in fresh if last is None or b['open_time'] > last]
            by_day = defaultdict(list)
            for bar in fresh:
                by_day[_day(bar['open_time'])].append(bar)
            for day, items in by_day.items():
                _append(self.directory / market / 'bars' / inst_id / f'{day}.jsonl', items)
            if fresh:
                self.last_bar[(market, inst_id)] = fresh[-1]['open_time']
                self.recent[(market, inst_id)].extend(fresh)
                self.counts[f'{market}_bars'] += len(fresh)

    def bars(self, inst_id):
        market = market_of(inst_id)
        self._last(market, inst_id)
        return list(self.recent[(market, inst_id)])

    # ---- training material: backfill + funding (separate budget) ---------------------------------------------
    def backfill(self, inst_ids, days, budget):
        """Walk back through history-candles until `days` are covered; at most `budget` requests per call."""
        used = 0
        now_ms = int(self.clock().timestamp() * 1000)
        target = now_ms - days * 86_400_000
        for inst_id in inst_ids:
            if used >= budget:
                break
            market = market_of(inst_id)
            folder = self.directory / market / 'backfill' / inst_id
            manifest_path = folder / 'manifest.json'
            try:
                manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
            except (OSError, ValueError):
                manifest = dict(inst_id=inst_id, oldest=None, newest=None, endpoint='GET /api/v5/market/history-candles bar=1m',
                                platform='okx', environment='demo')
            while used < budget and (manifest['oldest'] is None or manifest['oldest'] > target):
                after = manifest['oldest'] or now_ms
                try:
                    rows = self.client.get('/api/v5/market/history-candles', dict(instId=inst_id, bar='1m', after=str(after), limit='100'))
                except (OkxError, NetworkError) as error:
                    self.backfill_state[inst_id] = dict(error=str(error), at=self.clock().isoformat())
                    break
                used += 1
                bars = sorted((_bar(r, 'backfill') for r in rows if len(r) > 8 and r[8] == '1'), key=lambda b: b['open_time'])
                if not bars:
                    manifest['oldest'] = target           # nothing older available
                    break
                by_day = defaultdict(list)
                for bar in bars:
                    by_day[_day(bar['open_time'])].append(bar)
                for day, items in by_day.items():
                    _append(folder / f'{day}.jsonl', items)
                manifest['oldest'] = bars[0]['open_time']
                manifest['newest'] = max(manifest['newest'] or 0, bars[-1]['open_time'])
            folder.mkdir(parents=True, exist_ok=True)
            manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
            self.backfill_state[inst_id] = dict(oldest=manifest['oldest'] and datetime.fromtimestamp(manifest['oldest'] / 1000, timezone.utc).isoformat(),
                                                complete=manifest['oldest'] is not None and manifest['oldest'] <= target, at=self.clock().isoformat())
        return used

    def funding(self, inst_ids):
        for inst_id in inst_ids:
            if not inst_id.endswith('-SWAP'):
                continue
            path = self.directory / 'futures' / 'funding' / f'{inst_id}.jsonl'
            known = set()
            if path.exists():
                known = {json.loads(line)['settle_ms'] for line in path.read_text(encoding='utf-8').splitlines() if line}
            try:
                rows = self.client.get('/api/v5/public/funding-rate-history', dict(instId=inst_id, limit='100'))
            except (OkxError, NetworkError) as error:
                self.errors.append(f'Funding {inst_id}: {error}')
                continue
            new = [dict(settle_ms=int(r['fundingTime']), rate=r.get('realizedRate') or r.get('fundingRate'), cycle_hours=8)
                   for r in rows if int(r['fundingTime']) not in known]
            if new:
                _append(path, sorted(new, key=lambda r: r['settle_ms']))

    def inventory(self):
        out = {}
        for market in ('spot', 'futures'):
            for source in ('bars', 'backfill'):
                folder = self.directory / market / source
                out[f'{market}_{source}_symbols'] = len([p for p in folder.iterdir() if p.is_dir()]) if folder.exists() else 0
        return out
