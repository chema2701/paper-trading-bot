"""Candles, volume, simulated executions and open-position levels for one symbol (real stored bars only).

Bars come from the append-only journals (live bars and, for futures, the public backfill). Candles are
aggregated from closed 1-minute bars; nothing is interpolated: a gap stays a gap. Markers come from the
ledger fills; entry/stop/take levels from the open positions.
"""
import json
from datetime import datetime, timezone
from pathlib import Path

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
    return dict(market=market, symbol=symbol, range=rng, candle_minutes=step, candles=cs,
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
