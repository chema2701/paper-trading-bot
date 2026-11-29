"""Candles, volume, simulated executions and open-position levels for one symbol (real stored bars only).

Bars come from the append-only journals (live bars and, for futures, the public backfill). Candles are
aggregated from closed 1-minute bars; nothing is interpolated: a gap stays a gap. Markers come from the
ledger fills; entry/stop/take levels from the open positions.
"""
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from . import policy

RANGES = {'1h': (60, 1), '6h': (360, 5), '24h': (1440, 15), '7d': (10080, 60)}      # minutes, candle minutes


def _read(folder, since_ms):
    rows = []
    folder = Path(folder)
    if not folder.exists():
        return rows
    day = datetime.fromtimestamp(since_ms / 1000, timezone.utc).date().isoformat()
    for path in sorted(folder.glob('*.jsonl')):
        if path.stem < day:
            continue
        for line in path.read_text(encoding='utf-8').splitlines():
            if line:
                row = json.loads(line)
                if row['open_time'] >= since_ms:
                    rows.append(row)
    return rows


def minute_bars(data_dir, market, symbol, since_ms):
    merged = {}
    sources = [Path(data_dir) / market / 'bars' / symbol]
    if market == 'futures':
        sources.insert(0, Path(data_dir) / 'futures' / 'backfill' / symbol)
    for folder in sources:
        for row in _read(folder, since_ms):
            merged[row['open_time']] = row
    return [merged[k] for k in sorted(merged)]


def candles(bars, minutes):
    step, out = minutes * 60_000, []
    for bar in bars:
        slot = bar['open_time'] // step * step
        o, h, lo, c, v = float(bar['open']), float(bar['high']), float(bar['low']), float(bar['close']), float(bar['volume'])
        if out and out[-1][0] == slot:
            k = out[-1]
            k[2], k[3], k[4], k[5] = max(k[2], h), min(k[3], lo), c, k[5] + v
        else:
            out.append([slot, o, h, lo, c, v])
    return out


def bot_ema(bars, ends):
    """EMA_FAST / EMA_SLOW exactly as the rule policy computes them (policy.features) at each open time in `ends`.

    `bars` are the 1-minute bars the policy reads (live journal, sorted). At bar i the policy uses the most recent run of
    consecutive bars, needs WARMUP of them and takes the EMA of its last EMA_SLOW*2 closes seeded with the first. A value is
    returned only when it can be reproduced from `bars` (enough history before i, or a gap inside the window); otherwise None.
    Read-only presentation: nothing here decides or trades.
    """
    window = policy.EMA_SLOW * 2
    index = {b['open_time']: i for i, b in enumerate(bars)}
    out = []
    for t in ends:
        i = index.get(t)
        if i is None:
            out.append(None)
            continue
        part = bars[max(0, i - window + 1):i + 1]
        run = policy._contiguous(part)
        known = len(run) == window or len(run) < len(part)       # full window, or the run demonstrably starts inside it
        if not known or len(run) < policy.WARMUP:
            out.append(None)
            continue
        closes = [Decimal(str(b['close'])) for b in run][-window:]
        out.append([float(policy._ema(closes, policy.EMA_FAST)), float(policy._ema(closes, policy.EMA_SLOW))])
    return out


def bot_ema_payload(points, candle_minutes):
    return dict(policy=policy.VERSION, fast=policy.EMA_FAST, slow=policy.EMA_SLOW, warmup=policy.WARMUP, window=policy.EMA_SLOW * 2,
                candle_minutes=candle_minutes, points=points,
                basis='valor que calcula la política al cierre de la última barra de 1 min de cada vela (barras en vivo, las mismas que lee la política)')


def markers(engine, symbol, since_ms):
    """Executions of this symbol from the ledger: time, action, price, quantity, fee and realized result."""
    out = []
    if engine is None:
        return out
    rows = engine.book.db.execute('SELECT f.at,f.direction,f.price,f.qty,f.fee,f.realized,i.payload,i.origin FROM fills f '
                                  'LEFT JOIN intents i ON i.client_id=f.client_id WHERE f.symbol=? ORDER BY f.venue_seq', (symbol,)).fetchall()
    for at, direction, price, qty, fee, realized, payload, origin in rows:
        ms = int(datetime.fromisoformat(at).timestamp() * 1000)
        if ms < since_ms:
            continue
        side = json.loads(payload).get('side') if payload else None
        if engine.market == 'spot':
            action = 'entrada' if direction == 'buy' else 'salida'
            way = 'long'
        else:
            action = 'entrada' if side in (1, 3) else 'salida'
            way = 'long' if side in (1, 4) else 'short'
        out.append(dict(t=ms, at=at, action=action, direction=way, price=float(price), qty=qty, fee=float(fee), realized=float(realized), origin=origin))
    return out


def levels(engine, symbol):
    out = []
    if engine is None:
        return out
    for p in engine.open_positions():
        if p['symbol'] != symbol:
            continue
        entry = None
        if engine.market == 'futures':
            entry = float(engine._position(symbol, p['direction'])['entry'])
        else:
            row = engine.book.db.execute('SELECT cost,qty FROM lots WHERE symbol=?', (symbol,)).fetchone()
            entry = float(row[0]) / float(row[1]) if row else None
        out.append(dict(direction=p['direction'], entry=entry, stop=float(p['stop']) if p['stop'] else None,
                        take=float(p['take']) if p['take'] else None,
                        liquidation=float(p['liquidation']) if p.get('liquidation') else None,
                        opened_at=p['opened_at'].isoformat() if p['opened_at'] else None))
    return out


def build(data_dir, market, symbol, rng, engine, quote, now):
    if rng not in RANGES:
        raise ValueError('Rango no disponible')
    minutes, step = RANGES[rng]
    since = int(now.timestamp() * 1000) - minutes * 60_000
    bars = minute_bars(data_dir, market, symbol, since)
    cs = candles(bars, step)
    last_bar = bars[-1]['open_time'] + 60_000 if bars else None
    # The policy reads only the live journal (never the futures backfill); read EMA_SLOW*2 extra minutes so every candle is reproducible.
    live = {r['open_time']: r for r in _read(Path(data_dir) / market / 'bars' / symbol, since - policy.EMA_SLOW * 2 * 60_000)}
    live = [live[k] for k in sorted(live)]
    ends, slot_end = [], {}
    for b in live:
        slot_end[b['open_time'] // (step * 60_000) * (step * 60_000)] = b['open_time']
    ends = [slot_end.get(c[0]) for c in cs]
    ema = bot_ema(live, [e for e in ends if e is not None])
    values = iter(ema)
    points = [next(values) if e is not None else None for e in ends]
    return dict(market=market, symbol=symbol, range=rng, candle_minutes=step, candles=cs, bot_ema=bot_ema_payload(points, step),
                markers=markers(engine, symbol, since), levels=levels(engine, symbol),
                last_bar_close_at=datetime.fromtimestamp(last_bar / 1000, timezone.utc).isoformat() if last_bar else None,
                prices=dict(
                    last=float(quote['last']) if quote and quote.get('last') is not None else (cs[-1][4] if cs else None),
                    last_basis='último precio negociado (ticker)' if quote and quote.get('last') is not None else 'cierre de la última barra de 1 min',
                    fair=float(quote['fair']) if quote and quote.get('fair') is not None else None,
                    bid=float(quote['bid']) if quote else None, ask=float(quote['ask']) if quote else None,
                    quote_at=quote and quote.get('received_at')),
                source='api.mexc.com (público, solo GET) · barras cerradas de 1 min guardadas en el diario local',
                generated_at=now.isoformat())
