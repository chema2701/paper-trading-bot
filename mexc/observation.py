"""Real public MEXC market data collection into journals separate from Alpaca.

Layout under the data directory (default observation-data/mexc):
  spot/bars/<SYMBOL>/<YYYY-MM-DD>.jsonl      closed 1m bars, append-only
  futures/bars/<SYMBOL>/<YYYY-MM-DD>.jsonl   closed Min1 bars, append-only
  futures/funding/<SYMBOL>.jsonl             settled funding rates (history endpoint)
  rules-<market>.json                         last rules snapshot with fetch time
Only closed bars are written; a bar already stored is never rewritten.
"""
import json
import os
from collections import deque
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from .rules import D, FuturesRules, SpotRules

KLINE_EVERY = 55      # seconds between kline fetches per symbol
RULES_EVERY = 3600
RECENT = 2000          # bars kept in memory per symbol (policy warm-up and gap replay)


def _append(path, rows):
    if not rows:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, 'a', encoding='utf-8') as handle:
        for row in rows:
            handle.write(json.dumps(row, separators=(',', ':')) + '\n')
        handle.flush()
        os.fsync(handle.fileno())


def _day(ms):
    return datetime.fromtimestamp(ms / 1000, timezone.utc).date().isoformat()


class Collector:
    def __init__(self, client, directory, clock):
        self.client, self.directory, self.clock = client, Path(directory), clock
        self.last_bar = {}            # (market, symbol) -> last stored open time ms
        self.recent = {}              # (market, symbol) -> deque of stored bars
        self.last_kline_fetch = {}
        self.funding_seen = {}
        self.funding_fetched = {}
        self.funding_live = {}
        self.rules = dict(spot={}, futures={})
        self.rules_at = dict(spot=None, futures=None)
        self.errors = []
        self.counts = dict(spot_bars=0, futures_bars=0, funding=0)

    def _last(self, market, symbol):
        key = (market, symbol)
        if key not in self.last_bar:
            folder = self.directory / market / 'bars' / symbol
            files = sorted(folder.glob('*.jsonl')) if folder.exists() else []
            last = None
            cache = deque(maxlen=RECENT)
            for path in files[-2:]:
                cache.extend(json.loads(line) for line in path.read_text(encoding='utf-8').splitlines() if line)
            if cache:
                last = cache[-1]['open_time']
            self.recent[key] = cache
            self.last_bar[key] = last
        return self.last_bar[key]

    def _store_bars(self, market, symbol, bars):
        last = self._last(market, symbol)
        fresh = [b for b in bars if last is None or b['open_time'] > last]
        by_day = {}
        for bar in fresh:
            by_day.setdefault(_day(bar['open_time']), []).append(bar)
        for day, rows in by_day.items():
            _append(self.directory / market / 'bars' / symbol / f'{day}.jsonl', rows)
        if fresh:
            self.last_bar[(market, symbol)] = fresh[-1]['open_time']
            self.recent[(market, symbol)].extend(fresh)
            self.counts[f'{market}_bars'] += len(fresh)
        return len(fresh)

    def refresh_rules(self, spot_symbols, futures_symbols, force=False):
        now = self.clock()
        if spot_symbols and (force or not self.rules_at['spot'] or (now - self.rules_at['spot']).total_seconds() > RULES_EVERY):
            items = self.client.spot_exchange_info(spot_symbols)
            self.rules['spot'] = {i['symbol']: SpotRules.parse(i) for i in items}
            self.rules_at['spot'] = now
            self._snapshot('spot', items, now)
        if futures_symbols and (force or not self.rules_at['futures'] or (now - self.rules_at['futures']).total_seconds() > RULES_EVERY):
            details = [self.client.contract_detail(s) for s in futures_symbols]
            self.rules['futures'] = {d['symbol']: FuturesRules.parse(d) for d in details}
            self.rules_at['futures'] = now
            self._snapshot('futures', details, now)

    def _snapshot(self, market, items, now):
        path = self.directory / f'rules-{market}.json'
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(dict(fetched_at=now.isoformat(), items=items)), encoding='utf-8')
        os.replace(tmp, path)

    def poll(self, spot_symbols, futures_symbols):
        """Returns (spot_quotes, futures_quotes, received_at). Errors are kept, not hidden."""
        now = self.clock()
        self.errors = []
        spot, futures = {}, {}
        try:
            self.refresh_rules(spot_symbols, futures_symbols)
        except Exception as error:          # noqa: BLE001 - reported on the dashboard
            self.errors.append(f'Reglas: {error}')
        for symbol in spot_symbols:
            try:
                book = self.client.spot_book(symbol)
                spot[symbol] = dict(bid=D(book['bidPrice']), ask=D(book['askPrice']), bid_qty=D(book['bidQty']),
                                    ask_qty=D(book['askQty']), received_at=now.isoformat())
                if self._due(('spot', symbol), now):
                    self._fetch_spot_bars(symbol, now)
            except Exception as error:      # noqa: BLE001
                self.errors.append(f'{symbol}: {error}')
        for symbol in futures_symbols:
            try:
                ticker = self.client.contract_ticker(symbol)
                funding = self.client.funding_rate(symbol)
                futures[symbol] = dict(bid=D(ticker['bid1']), ask=D(ticker['ask1']), last=D(ticker['lastPrice']),
                                       fair=D(ticker['fairPrice']), index=D(ticker['indexPrice']),
                                       funding_rate=D(funding['fundingRate']), next_settle_ms=int(funding['nextSettleTime']),
                                       received_at=now.isoformat())
                if self._due(('futures', symbol), now):
                    self._fetch_futures_bars(symbol, now)
                    self._store_funding(symbol)
            except Exception as error:      # noqa: BLE001
                self.errors.append(f'{symbol}: {error}')
        return spot, futures, now

    def _fetch_spot_bars(self, symbol, now):
        last = self._last('spot', symbol)
        rows = self.client.spot_klines(symbol, '1m', start_ms=last + 60_000 if last else None)
        now_ms = now.timestamp() * 1000
        bars = [dict(open_time=int(r[0]), open=r[1], high=r[2], low=r[3], close=r[4], volume=r[5],
                     quote_volume=r[7], received_at=now.isoformat()) for r in rows if int(r[6]) <= now_ms]
        self._store_bars('spot', symbol, bars)

    def _fetch_futures_bars(self, symbol, now):
        last = self._last('futures', symbol)
        data = self.client.contract_kline(symbol, 'Min1', start_s=(last // 1000 + 60) if last else None)
        now_s = now.timestamp()
        bars = [dict(open_time=int(t) * 1000, open=o, high=h, low=lo, close=c, volume=v, received_at=now.isoformat())
                for t, o, h, lo, c, v in zip(data['time'], data['open'], data['high'], data['low'], data['close'], data['vol'])
                if int(t) + 60 <= now_s]
        self._store_bars('futures', symbol, bars)

    def set_rules(self, market, rules, keep=()):
        """Rules of the discovered universe. Symbols in keep (open positions) retain their previous rules if they vanish."""
        merged = {s: r for s, r in self.rules[market].items() if s in keep}
        merged.update(rules)
        self.rules[market] = merged
        self.rules_at[market] = self.clock()

    def poll_bulk(self, spot_symbols, futures_symbols, funding_live=(), max_klines=8, funding_every=1800):
        """Same contract as poll(), for a discovered universe: ONE bulk book/ticker request per market, bars fetched
        incrementally and staggered (at most max_klines symbols per cycle, oldest fetch first), funding history cached.
        Symbols in funding_live (open futures positions) get their own funding/settlement request every cycle."""
        now = self.clock()
        self.errors = []
        spot, futures = {}, {}
        if spot_symbols:
            try:
                books = {b['symbol']: b for b in self.client.spot_book_all()}
                for symbol in spot_symbols:
                    b = books.get(symbol)
                    if b and b.get('bidPrice') and b.get('askPrice') and D(b['askPrice']) > 0 and D(b['bidPrice']) > 0:
                        spot[symbol] = dict(bid=D(b['bidPrice']), ask=D(b['askPrice']), bid_qty=D(b['bidQty']), ask_qty=D(b['askQty']),
                                            received_at=now.isoformat())
            except Exception as error:      # noqa: BLE001
                self.errors.append(f'Libros spot: {error}')
        if futures_symbols:
            try:
                tickers = {t['symbol']: t for t in self.client.contract_ticker_all()}
                for symbol in futures_symbols:
                    t = tickers.get(symbol)
                    if t and t.get('bid1') and t.get('ask1') and t.get('fairPrice'):
                        futures[symbol] = dict(bid=D(t['bid1']), ask=D(t['ask1']), last=D(t['lastPrice']), fair=D(t['fairPrice']),
                                               index=D(t['indexPrice']), funding_rate=D(t.get('fundingRate') or 0), next_settle_ms=None,
                                               received_at=now.isoformat())
            except Exception as error:      # noqa: BLE001
                self.errors.append(f'Tickers futuros: {error}')
            for symbol in funding_live:
                if symbol in futures:
                    cached = self.funding_live.get(symbol)
                    if cached and (now - cached['at']).total_seconds() < 60 and now.timestamp() * 1000 < cached['settle']:
                        futures[symbol].update(funding_rate=cached['rate'], next_settle_ms=cached['settle'])     # same announced settlement
                        continue
                    try:
                        funding = self.client.funding_rate(symbol)
                        futures[symbol].update(funding_rate=D(funding['fundingRate']), next_settle_ms=int(funding['nextSettleTime']))
                        self.funding_live[symbol] = dict(at=now, rate=futures[symbol]['funding_rate'], settle=futures[symbol]['next_settle_ms'])
                    except Exception as error:      # noqa: BLE001
                        self.errors.append(f'{symbol}: financiación: {error}')
        due = [(market, symbol) for market, symbols in (('spot', spot_symbols), ('futures', futures_symbols)) for symbol in symbols]
        due.sort(key=lambda key: self.last_kline_fetch.get(key) or datetime.fromtimestamp(0, timezone.utc))
        fetched = 0
        for market, symbol in due:
            if fetched >= max_klines:
                break
            if not self._due((market, symbol), now):
                continue
            fetched += 1
            try:
                if market == 'spot':
                    self._fetch_spot_bars(symbol, now)
                else:
                    self._fetch_futures_bars(symbol, now)
                    seen = self.funding_fetched.get(symbol)
                    if seen is None or (now - seen).total_seconds() >= funding_every:
                        self._store_funding(symbol)
                        self.funding_fetched[symbol] = now
            except Exception as error:      # noqa: BLE001
                self.errors.append(f'{symbol}: {error}')
        return spot, futures, now

    def _due(self, key, now):
        last = self.last_kline_fetch.get(key)
        if last is None or (now - last).total_seconds() >= KLINE_EVERY:
            self.last_kline_fetch[key] = now
            return True
        return False

    def _store_funding(self, symbol):
        path = self.directory / 'futures' / 'funding' / f'{symbol}.jsonl'
        if symbol not in self.funding_seen:
            seen = set()
            if path.exists():
                seen = {json.loads(line)['settle_ms'] for line in path.read_text(encoding='utf-8').splitlines() if line}
            self.funding_seen[symbol] = seen
        history = self.client.funding_history(symbol)
        rows = [dict(settle_ms=int(r['settleTime']), rate=str(Decimal(str(r['fundingRate']))), cycle_hours=r.get('collectCycle'))
                for r in sorted(history.get('resultList', []), key=lambda r: r['settleTime'])
                if int(r['settleTime']) not in self.funding_seen[symbol]]
        _append(path, rows)
        self.funding_seen[symbol].update(r['settle_ms'] for r in rows)
        self.counts['funding'] += len(rows)

    def bars(self, market, symbol, since_ms=None):
        self._last(market, symbol)
        bars = list(self.recent.get((market, symbol), ()))
        return bars if since_ms is None else [b for b in bars if b['open_time'] >= since_ms]

    def inventory(self):
        out = {}
        for market in ('spot', 'futures'):
            base = self.directory / market / 'bars'
            for folder in sorted(base.iterdir()) if base.exists() else []:
                files = sorted(folder.glob('*.jsonl'))
                rows = sum(1 for f in files for line in f.read_text(encoding='utf-8').splitlines() if line)
                last = self._last(market, folder.name)
                out[f'{market}:{folder.name}'] = dict(market=market, symbol=folder.name, days=len(files), bars=rows,
                    last_bar=datetime.fromtimestamp(last / 1000, timezone.utc).isoformat() if last else None)
        return out
