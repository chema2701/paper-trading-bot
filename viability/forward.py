"""Prospective PAPER tracker of the frozen viabilidad-v1 strategies (no orders, no credentials, own ledger).

Each frozen strategy keeps an append-only SQLite ledger in runtime/viability/<id>/ledger.sqlite3:
  decisions  one row per (UTC day, asset): close used, target weight, sha256 of the inputs, mode en_vivo|reconstruido
  executions weight changes executed at the next daily open (+ cost = |Δw| x (fee + slippage))
  equity     paper equity at each daily open, with gross, cost and funding of the day
Decisions depend only on CLOSED daily candles, so a missed day can be replayed exactly; such rows are marked
'reconstruido' (recorded more than LIVE_GRACE after the close) and reported separately from 'en_vivo'.
It never touches the MEXC books, the OKX journal or any account. Public GET requests only.
"""
import hashlib
import json
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from . import strategies

DAY = 86_400_000
LIVE_GRACE_MS = 2 * 3_600_000
PERPETUALS = ('mexc_futures', 'okx_swap')
HERE = Path(__file__).resolve().parent
FROZEN_PATH = HERE / 'frozen.json'
ALLOWED = ('https://api.mexc.com/api/v3/klines', 'https://contract.mexc.com/api/v1/contract/kline/',
           'https://contract.mexc.com/api/v1/contract/funding_rate/history', 'https://www.okx.com/api/v5/market/candles',
           'https://www.okx.com/api/v5/public/funding-rate-history')
SCHEMA = '''
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS decisions(day INTEGER NOT NULL, asset TEXT NOT NULL, close REAL, target REAL NOT NULL,
  rebalance INTEGER NOT NULL, inputs_sha256 TEXT NOT NULL, spec_sha256 TEXT NOT NULL, recorded_at TEXT NOT NULL,
  mode TEXT NOT NULL, PRIMARY KEY(day, asset));
CREATE TABLE IF NOT EXISTS inputs(day INTEGER PRIMARY KEY, sha256 TEXT NOT NULL, closes TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS executions(day INTEGER NOT NULL, asset TEXT NOT NULL, from_w REAL NOT NULL, to_w REAL NOT NULL,
  price REAL NOT NULL, cost REAL NOT NULL, PRIMARY KEY(day, asset));
CREATE TABLE IF NOT EXISTS equity(day INTEGER PRIMARY KEY, equity REAL NOT NULL, gross REAL NOT NULL, cost REAL NOT NULL,
  funding REAL NOT NULL, reference REAL NOT NULL, recorded_at TEXT NOT NULL);
'''


class SourceError(RuntimeError):
    """Public data unavailable or incomplete: the day is NOT decided (it is retried on the next step)."""


def http_get(url, params, timeout=20):
    full = url + '?' + urllib.parse.urlencode(params)
    if not full.startswith(ALLOWED):
        raise SourceError(f'Ruta no permitida: {url}')
    req = urllib.request.Request(full, headers={'User-Agent': 'paper-viability/1.0', 'Accept': 'application/json'})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read(4_000_000))
    except Exception as error:  # noqa: BLE001
        raise SourceError(f'Sin datos públicos ({type(error).__name__})') from None


def load_frozen(path=FROZEN_PATH):
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    for s in data['strategies']:
        body = {k: s[k] for k in ('id', 'family', 'params', 'market', 'assets', 'shorts', 'fee_per_side', 'slippage_per_side', 'frozen_at')}
        if s.get('legs'):
            body['legs'] = s['legs']
        s['spec_sha256'] = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    return data


# ---- daily candles per market (UTC days) ------------------------------------------------------------------------------
def daily_candles(market, asset, fetch, days=400):
    """[(day_start_ms, open, close, closed_bool)] oldest first."""
    if market == 'mexc_spot':
        rows = fetch('https://api.mexc.com/api/v3/klines', dict(symbol=f'{asset}USDT', interval='1d', limit=min(days, 1000)))
        return [(int(r[0]), float(r[1]), float(r[4]), int(r[6]) <= int(time.time() * 1000)) for r in rows]
    if market == 'mexc_futures':
        end = int(time.time())
        d = fetch(f'https://contract.mexc.com/api/v1/contract/kline/{asset}_USDT', dict(interval='Day1', start=end - days * 86400, end=end))
        if not d.get('success'):
            raise SourceError(f'{asset}: kline sin éxito')
        k = d['data']
        return [(int(t) * 1000, float(o), float(c), int(t) * 1000 + DAY <= end * 1000) for t, o, c in zip(k['time'], k['open'], k['close'])]
    if market in ('okx_spot', 'okx_swap'):
        inst = f'{asset}-USDT' + ('-SWAP' if market == 'okx_swap' else '')
        d = fetch('https://www.okx.com/api/v5/market/candles', dict(instId=inst, bar='1Dutc', limit=300))
        if d.get('code') != '0':
            raise SourceError(f'{inst}: {d.get("msg")}')
        return sorted((int(r[0]), float(r[1]), float(r[4]), r[8] == '1') for r in d['data'])
    raise SourceError(market)


def funding_rates(market, asset, fetch):
    """{settle_ms: rate} recent history (charged against longs, paid to shorts)."""
    if market == 'mexc_futures':
        d = fetch('https://contract.mexc.com/api/v1/contract/funding_rate/history', dict(symbol=f'{asset}_USDT', page_num=1, page_size=100))
        return {int(r['settleTime']) // 3_600_000 * 3_600_000: float(r['fundingRate']) for r in d['data']['resultList']}
    if market == 'okx_swap':
        d = fetch('https://www.okx.com/api/v5/public/funding-rate-history', dict(instId=f'{asset}-USDT-SWAP', limit=100))
        return {int(r['fundingTime']) // 3_600_000 * 3_600_000: float(r['realizedRate'] or r['fundingRate']) for r in d['data']}
    return {}


# ---- tracker ------------------------------------------------------------------------------------------------------------
class Tracker:
    def __init__(self, spec, runtime_dir, fetch=http_get, clock=None):
        self.spec, self.fetch = spec, fetch
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.dir = Path(runtime_dir) / spec['id']
        self.dir.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(self.dir / 'ledger.sqlite3', isolation_level=None, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        self.lock = threading.Lock()
        known = self.meta('spec_sha256')
        if known is None:
            self._set_meta('spec_sha256', spec['spec_sha256'])
            self._set_meta('created_at', self.clock().isoformat())
        elif known != spec['spec_sha256']:
            raise ValueError(f'{spec["id"]}: los parámetros congelados cambiaron (sha distinto); un libro nuevo requiere un id nuevo')
        self.last_error = None

    def close(self):
        self.db.close()

    def meta(self, k):
        row = self.db.execute('SELECT v FROM meta WHERE k=?', (k,)).fetchone()
        return row[0] if row else None

    def _set_meta(self, k, v):
        self.db.execute('INSERT OR REPLACE INTO meta VALUES(?,?)', (k, str(v)))

    def start_day(self):
        return int(datetime.fromisoformat(self.spec['frozen_at']).timestamp() * 1000) // DAY * DAY

    # one step: decide every closed day not decided yet, execute at the next open, mark to market
    def step(self):
        with self.lock:
            try:
                self._step()
                self.last_error = None
            except SourceError as error:
                self.last_error = str(error)
            return self.status()

    def legs(self):
        """Directional strategies trade one market; the carry is long spot + short perpetual of the same asset."""
        return self.spec.get('legs') or [dict(market=self.spec['market'], sign=1)]

    def _step(self):
        now_ms = int(self.clock().timestamp() * 1000)
        s, legs = self.spec, self.legs()
        opens, closes = [], {}
        for i, leg in enumerate(legs):
            candles = {a: daily_candles(leg['market'], a, self.fetch) for a in s['assets']}
            opens.append({a: {d: o for d, o, c, closed in rows} for a, rows in candles.items()})
            if i == 0:
                closes = {a: [(d, c) for d, o, c, closed in rows if closed and d + DAY <= now_ms] for a, rows in candles.items()}
        fund = {}
        for i, leg in enumerate(legs):
            if leg['market'] in PERPETUALS:
                fund[i] = {a: funding_rates(leg['market'], a, self.fetch) for a in s['assets']}
        last = self.db.execute('SELECT max(day) FROM decisions').fetchone()[0]
        day = max(self.start_day() - DAY, (last + DAY) if last is not None else self.start_day() - DAY)
        # the decision of day d is taken at its close (d + DAY) and executed at the open of d + DAY
        while day + DAY <= now_ms:
            if any(not c or c[-1][0] < day for c in closes.values()):
                raise SourceError(f'Vela diaria de {datetime.fromtimestamp(day / 1000, timezone.utc):%Y-%m-%d} aún no disponible en todos los activos')
            if any(day + DAY not in o[a] for o in opens for a in s['assets']):
                raise SourceError('Apertura del día siguiente aún no publicada')
            if s['family'] == 'F5_carry':
                perp = next(i for i, leg in enumerate(legs) if leg['market'] in PERPETUALS)
                known = {a: {t: r for t, r in fund[perp][a].items() if t <= day + DAY} for a in s['assets']}
                if any(not v or max(v) < day + DAY - 8 * 3_600_000 for v in known.values()):
                    raise SourceError('Financiación de la última liquidación aún no publicada')
                self._decide_carry(day, known, now_ms)
            else:
                self._decide(day, {a: [(d, c) for d, c in closes[a] if d <= day] for a in s['assets']}, now_ms)
            self._execute_and_mark(day + DAY, opens, fund)
            day += DAY

    def _mode(self, day, now_ms):
        return 'en_vivo' if now_ms - (day + DAY) <= LIVE_GRACE_MS else 'reconstruido'

    def _write_decision(self, day, target, closes_last, rebalance, inputs, now_ms):
        s = self.spec
        sha = hashlib.sha256(inputs.encode()).hexdigest()
        at, mode = self.clock().isoformat(), self._mode(day, now_ms)
        self.db.execute('BEGIN IMMEDIATE')
        try:
            for a in s['assets']:
                self.db.execute('INSERT INTO decisions VALUES(?,?,?,?,?,?,?,?,?)', (day, a, closes_last.get(a), float(target.get(a, 0.0)),
                                int(rebalance), sha, s['spec_sha256'], at, mode))
            if rebalance:
                self.db.execute('INSERT INTO inputs VALUES(?,?,?)', (day, sha, inputs))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    def _decide(self, day, closes_upto, now_ms):
        s = self.spec
        first = self.db.execute('SELECT count(*) FROM decisions').fetchone()[0] == 0
        rebalance = strategies.is_rebalance_day(s['family'], day)
        if first and not rebalance:            # start with the weights in force: those of the most recent rebalance day
            anchor = day
            while not strategies.is_rebalance_day(s['family'], anchor):
                anchor -= DAY
            closes_upto = {a: [c for c in v if c[0] <= anchor] for a, v in closes_upto.items()}
            rebalance = True
        if rebalance:
            target = strategies.targets(s['family'], s['params'], {a: [c for _, c in v] for a, v in closes_upto.items()}, s['shorts'])
        else:
            prev = self.db.execute('SELECT max(day) FROM decisions').fetchone()[0]
            target = dict(self.db.execute('SELECT asset, target FROM decisions WHERE day=?', (prev,)).fetchall())
        inputs = json.dumps({a: closes_upto[a] for a in sorted(closes_upto)}, sort_keys=True)
        self._write_decision(day, target, {a: (v[-1][1] if v else None) for a, v in closes_upto.items()}, rebalance, inputs, now_ms)

    def _decide_carry(self, day, known, now_ms):
        s = self.spec
        prev = self.db.execute('SELECT max(day) FROM decisions').fetchone()[0]
        previous = {a: w > 0 for a, w in self.db.execute('SELECT asset, target FROM decisions WHERE day=?', (prev,)).fetchall()} if prev is not None else {}
        window = {a: {str(t): r for t, r in v.items() if day + DAY - 7 * DAY < t} for a, v in known.items()}
        target, _ = strategies.carry({a: {int(t): r for t, r in v.items()} for a, v in window.items()}, day + DAY,
                                     s['params']['threshold_annual'], previous)
        inputs = json.dumps(dict(day_end=day + DAY, previous=previous, funding=window), sort_keys=True)
        self._write_decision(day, target, {}, True, inputs, now_ms)

    def _execute_and_mark(self, open_day, opens, fund):
        """At the open of open_day: mark the day that just ended with the weights in force, then trade to the new targets."""
        s, legs = self.spec, self.legs()
        rate = s['fee_per_side'] + s['slippage_per_side']           # per unit of weight change, all legs together
        prev_eq = self.db.execute('SELECT equity, reference FROM equity ORDER BY day DESC LIMIT 1').fetchone()
        held = dict(self.db.execute('SELECT asset, to_w FROM executions WHERE day=(SELECT max(day) FROM executions)').fetchall())
        eq, ref = prev_eq if prev_eq else (1.0, 1.0)
        gross = funding = 0.0
        if prev_eq:
            prev_day = open_day - DAY
            n = len(s['assets'])
            ref_ret = 0.0
            for i, leg in enumerate(legs):
                for a in s['assets']:
                    o0, o1 = opens[i][a].get(prev_day), opens[i][a].get(open_day)
                    r = (o1 / o0 - 1) if o0 and o1 else 0.0
                    x = leg['sign'] * held.get(a, 0.0)                 # signed exposure of this leg
                    gross += x * r
                    if i == 0:
                        ref_ret += r / n
                    for t in range(prev_day + 8 * 3_600_000, open_day + 1, 8 * 3_600_000):
                        if t in fund.get(i, {}).get(a, {}):
                            funding += x * fund[i][a][t]               # a long pays a positive rate; a short receives it
            ref *= 1 + ref_ret
        target = dict(self.db.execute('SELECT asset, target FROM decisions WHERE day=?', (open_day - DAY,)).fetchall())
        cost = 0.0
        self.db.execute('BEGIN IMMEDIATE')
        try:
            for a in s['assets']:
                w0, w1 = held.get(a, 0.0), target.get(a, 0.0)
                c = abs(w1 - w0) * rate
                cost += c
                if w0 != w1 or not held:
                    self.db.execute('INSERT INTO executions VALUES(?,?,?,?,?,?)', (open_day, a, w0, w1, opens[0][a][open_day], c))
            eq = eq * (1 + gross - funding) - eq * cost
            self.db.execute('INSERT INTO equity VALUES(?,?,?,?,?,?,?)', (open_day, eq, gross, cost, funding, ref, self.clock().isoformat()))
            self.db.execute('COMMIT')
        except BaseException:
            self.db.execute('ROLLBACK')
            raise

    # ---- reporting ----------------------------------------------------------------------------------------------------
    def replay_check(self):
        """Every rebalance decision equals the frozen rule recomputed from its own stored closes, and the stored
        inputs still match their sha256 (determinism / auditability). Returns mismatches (empty = OK)."""
        s, bad, n = self.spec, [], 0
        for day, sha, raw in self.db.execute('SELECT day, sha256, closes FROM inputs ORDER BY day').fetchall():
            n += 1
            if hashlib.sha256(raw.encode()).hexdigest() != sha:
                bad.append(dict(day=day, problem='entradas alteradas'))
                continue
            data = json.loads(raw)
            if s['family'] == 'F5_carry':
                want, _ = strategies.carry({a: {int(t): r for t, r in v.items()} for a, v in data['funding'].items()}, data['day_end'],
                                           s['params']['threshold_annual'], data['previous'])
            else:
                want = strategies.targets(s['family'], s['params'], {a: [c for _, c in v] for a, v in data.items()}, s['shorts'])
            stored = dict(self.db.execute('SELECT asset, target FROM decisions WHERE day=? AND inputs_sha256=?', (day, sha)).fetchall())
            for a in s['assets']:
                if abs(stored.get(a, 0.0) - want.get(a, 0.0)) > 1e-12:
                    bad.append(dict(day=day, asset=a, stored=stored.get(a), recomputed=want.get(a)))
        return dict(rebalance_days=n, mismatches=bad)

    def status(self):
        s = self.spec
        eq = self.db.execute('SELECT day, equity, gross, cost, funding, reference FROM equity ORDER BY day').fetchall()
        modes = dict(self.db.execute('SELECT mode, count(DISTINCT day) FROM decisions GROUP BY mode').fetchall())
        trades = self.db.execute('SELECT count(*) FROM executions WHERE from_w = 0 AND to_w != 0 OR (from_w * to_w < 0)').fetchone()[0]
        peak, dd = 1.0, 0.0
        for _, e, *_ in eq:
            peak = max(peak, e)
            dd = max(dd, 1 - e / peak)
        last_dec = self.db.execute('SELECT max(day) FROM decisions').fetchone()[0]
        weights = dict(self.db.execute('SELECT asset, target FROM decisions WHERE day=?', (last_dec,)).fetchall()) if last_dec is not None else {}
        days = len(eq)
        frozen_ms = int(datetime.fromisoformat(s['frozen_at']).timestamp() * 1000)
        # origin of each decided day: its candle closed BEFORE the freeze (not prospective evidence), decided live,
        # or reconstructed later from closed candles (server off / power cut). Only post-freeze days count as evidence.
        origin = {}
        for day, mode in self.db.execute('SELECT DISTINCT day, mode FROM decisions').fetchall():
            key = 'previa_congelacion' if day + DAY < frozen_ms else mode
            origin[key] = origin.get(key, 0) + 1
        prospective_days = sum(1 for d, *_ in eq if d - DAY >= frozen_ms)      # marked periods that start after the freeze
        acc = s.get('prospective_acceptance', {})
        return dict(id=s['id'], label=s.get('label'), market=s['market'], family=s['family'], params=s['params'], role=s.get('role'),
                    spec_sha256=s['spec_sha256'], frozen_at=s['frozen_at'], mode='paper (sin órdenes)',
                    days_marked=days, decisions_days=modes, decisions_by_origin=origin, prospective_days=prospective_days, trades=trades,
                    equity=round(eq[-1][1], 6) if eq else 1.0, reference_buy_and_hold=round(eq[-1][5], 6) if eq else 1.0,
                    return_pct=round((eq[-1][1] - 1) * 100, 3) if eq else 0.0, max_drawdown_pct=round(dd * 100, 3),
                    costs_paid_pct=round(sum(r[3] for r in eq) * 100, 4), funding_paid_pct=round(sum(r[4] for r in eq) * 100, 4),
                    last_decision_day=datetime.fromtimestamp(last_dec / 1000, timezone.utc).strftime('%Y-%m-%d') if last_dec is not None else None,
                    current_weights={a: round(w, 4) for a, w in weights.items() if w},
                    curve=[[datetime.fromtimestamp(d / 1000, timezone.utc).strftime('%Y-%m-%d'), round(e, 6), round(r, 6)] for d, e, _, _, _, r in eq],
                    progress=dict(days=prospective_days, days_required=acc.get('min_days', 90), trades=trades, trades_required=acc.get('min_trades', 20),
                                  complete=prospective_days >= acc.get('min_days', 90) and trades >= acc.get('min_trades', 20)),
                    acceptance=acc, replay=self.replay_check(), last_error=self.last_error)


class ViabilityService:
    """Owns one Tracker per frozen strategy; optional daily worker thread (started by the integrated server)."""

    def __init__(self, root, fetch=http_get, clock=None, frozen_path=FROZEN_PATH):
        self.frozen = load_frozen(frozen_path)
        self.trackers = [Tracker(s, Path(root) / 'runtime' / 'viability', fetch, clock) for s in self.frozen['strategies']]
        self._stop = threading.Event()
        self.thread = None

    def step_all(self):
        return [t.step() for t in self.trackers]

    def state(self):
        return dict(protocol=self.frozen.get('protocol'), summary=self.frozen.get('summary'), recommendation=self.frozen.get('recommendation'),
                    strategies=[t.status() for t in self.trackers], real_money=False)

    def start_worker(self, every_seconds=900):
        def loop():
            while not self._stop.is_set():
                try:
                    self.step_all()
                except Exception:   # noqa: BLE001  (a failure never stops the other services; reported via last_error)
                    pass
                self._stop.wait(every_seconds)
        self.thread = threading.Thread(target=loop, name='viability-forward', daemon=True)
        self.thread.start()

    def close(self):
        self._stop.set()
        if self.thread:
            self.thread.join(timeout=5)
        for t in self.trackers:
            t.close()
