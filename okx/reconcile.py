"""Read-only contrast of the bot's OKX DEMO journal with OKX's own records (GET requests only; nothing is sent or changed).

Compares, by clOrdId / ordId / tradeId:
  orders      state, filled quantity, average price, fee and fee currency against GET /trade/orders-history (last 7 days)
  rejected    orders OKX answered with an error code (sCode != 0) must NOT exist at OKX (OKX never accepted them)
  fills       price, quantity, fee and fee currency against GET /trade/fills-history (last 3 months)
  positions   open bot positions against GET /account/positions (perpetuals) and the account balance (spot)
  balances    the bot's net movement per currency (from its fills) is shown apart from the demo account balance: the initial
              demo funds belong to the account, never to the bot

Usage (owner's machine, journal opened READ-ONLY, report written to a new folder):
  python -m okx.reconcile --runtime runtime/okx-demo --out test-output/okx-reconcile-<fecha>
"""
import argparse
import json
import sqlite3
from collections import defaultdict
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

D = Decimal
CLASSES = ('rechazada', 'cancelada sin ejecución', 'cancelada con ejecución parcial', 'parcialmente ejecutada (abierta)',
           'ejecutada', 'viva', 'incierta / no recibida')


class ReadOnly:
    """Wraps a client so that only GET requests are possible."""

    def __init__(self, client):
        self._client = client

    def get(self, path, params=None):
        return self._client.get(path, params)

    def __getattr__(self, name):
        if name in ('post', '_request'):
            raise PermissionError('El contraste con OKX es de solo lectura')
        return getattr(self._client, name)


def _dec(value):
    try:
        return D(str(value)) if value not in (None, '') else None
    except InvalidOperation:
        return None


def _same(a, b, tol=D('0')):
    a, b = _dec(a), _dec(b)
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= tol


def _paged(client, path, params, cursor_key, pages=20):
    rows, after = [], None
    for _ in range(pages):
        p = dict(params, limit='100')
        if after:
            p['after'] = after
        got = client.get(path, p)
        if not got:
            break
        rows.extend(got)
        if len(got) < 100:
            break
        after = got[-1].get(cursor_key)
    return rows


def classify(intent):
    status, filled = intent['status'], _dec(intent.get('acc_fill_sz')) or D(0)
    if status == 'rejected':
        return 'rechazada'
    if status in ('canceled', 'mmp_canceled'):
        return 'cancelada con ejecución parcial' if filled > 0 else 'cancelada sin ejecución'
    if status == 'partially_filled':
        return 'parcialmente ejecutada (abierta)'
    if status == 'filled':
        return 'ejecutada'
    if status == 'live':
        return 'viva'
    return 'incierta / no recibida'


def read_journal(path):
    db = sqlite3.connect(f'file:{Path(path).as_posix()}?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    intents = [dict(r) for r in db.execute('SELECT * FROM intents ORDER BY created_at')]
    fills = [dict(r) for r in db.execute('SELECT * FROM fills ORDER BY ts')]
    positions = [dict(r) for r in db.execute('SELECT * FROM positions')]
    meta = dict(db.execute('SELECT k, v FROM meta').fetchall())
    db.close()
    return intents, fills, positions, meta


def run(client, journal_path, now=None):
    client = ReadOnly(client)
    now = now or datetime.now(timezone.utc)
    intents, fills, positions, meta = read_journal(journal_path)
    if meta.get('platform') != 'okx' or meta.get('environment') != 'demo':
        raise RuntimeError('El diario no es de OKX DEMO')
    okx_orders, okx_fills = {}, {}
    for kind in ('SPOT', 'SWAP'):
        for o in _paged(client, '/api/v5/trade/orders-history', dict(instType=kind), 'ordId'):
            okx_orders[o.get('ordId')] = o
        for f in _paged(client, '/api/v5/trade/fills-history', dict(instType=kind), 'billId'):
            okx_fills[(f.get('instId'), f.get('tradeId'))] = f
    by_cl = {o.get('clOrdId'): o for o in okx_orders.values() if o.get('clOrdId')}
    oldest_okx = min((int(o.get('cTime') or 0) for o in okx_orders.values()), default=None)
    counts = {c: 0 for c in CLASSES}
    order_issues, verified_orders, outside_window = [], 0, 0
    for i in intents:
        cls = classify(i)
        counts[cls] += 1
        o = by_cl.get(i['cl_ord_id']) or (okx_orders.get(i['ord_id']) if i.get('ord_id') else None)
        if cls == 'rechazada':
            if o is not None:
                order_issues.append(dict(cl_ord_id=i['cl_ord_id'], inst_id=i['inst_id'], issue='rechazada en el diario pero OKX la registra',
                                         okx_state=o.get('state')))
            continue
        if o is None:
            created = int(datetime.fromisoformat(i['created_at']).timestamp() * 1000)
            if oldest_okx is None or created < oldest_okx - 60_000 or (now.timestamp() * 1000 - created) > 7 * 86_400_000:
                outside_window += 1
            else:
                order_issues.append(dict(cl_ord_id=i['cl_ord_id'], inst_id=i['inst_id'], issue='OKX no devuelve esta orden en su historial',
                                         journal_state=i['status']))
            continue
        diffs = {}
        if o.get('state') != i['status']:
            diffs['estado'] = (i['status'], o.get('state'))
        if not _same(i.get('acc_fill_sz') or '0', o.get('accFillSz') or '0'):
            diffs['cantidad ejecutada'] = (i.get('acc_fill_sz'), o.get('accFillSz'))
        if (_dec(o.get('accFillSz')) or 0) > 0:
            if not _same(i.get('avg_px'), o.get('avgPx')):
                diffs['precio medio'] = (i.get('avg_px'), o.get('avgPx'))
            if not _same(i.get('fee'), o.get('fee')):
                diffs['comisión'] = (i.get('fee'), o.get('fee'))
            if (i.get('fee_ccy') or '') != (o.get('feeCcy') or ''):
                diffs['moneda de comisión'] = (i.get('fee_ccy'), o.get('feeCcy'))
        if diffs:
            order_issues.append(dict(cl_ord_id=i['cl_ord_id'], inst_id=i['inst_id'], issue='diferencias', diffs=diffs))
        else:
            verified_orders += 1
    ours = {i['cl_ord_id'] for i in intents}
    foreign = [dict(ord_id=o.get('ordId'), cl_ord_id=o.get('clOrdId'), inst_id=o.get('instId'), state=o.get('state'), tag=o.get('tag'))
               for o in okx_orders.values() if o.get('clOrdId') not in ours]
    fill_issues, verified_fills = [], 0
    for f in fills:
        k = (f['inst_id'], f['trade_id'])
        g = okx_fills.get(k)
        if g is None:
            fill_issues.append(dict(trade_id=f['trade_id'], inst_id=f['inst_id'], issue='OKX no devuelve esta ejecución'))
            continue
        diffs = {}
        for mine, theirs, label in (('fill_px', 'fillPx', 'precio'), ('fill_sz', 'fillSz', 'cantidad'), ('fee', 'fee', 'comisión')):
            if not _same(f.get(mine), g.get(theirs)):
                diffs[label] = (f.get(mine), g.get(theirs))
        if (f.get('fee_ccy') or '') != (g.get('feeCcy') or ''):
            diffs['moneda de comisión'] = (f.get('fee_ccy'), g.get('feeCcy'))
        if diffs:
            fill_issues.append(dict(trade_id=f['trade_id'], inst_id=f['inst_id'], issue='diferencias', diffs=diffs))
        else:
            verified_fills += 1
    known_fills = {(f['inst_id'], f['trade_id']) for f in fills}
    okx_only_fills = [dict(inst_id=k[0], trade_id=k[1], cl_ord_id=v.get('clOrdId'), side=v.get('side'), sz=v.get('fillSz'))
                      for k, v in okx_fills.items() if k not in known_fills]
    # net movement per currency caused by the bot's own fills (spot): base +/- size, quote -/+ size*px, fees in their currency
    net = defaultdict(D)
    for f in fills:
        if f['inst_id'].endswith('-SWAP'):
            continue
        base, quote = f['inst_id'].split('-')[:2]
        sz, px = _dec(f['fill_sz']) or D(0), _dec(f['fill_px']) or D(0)
        sign = 1 if f['side'] == 'buy' else -1
        net[base] += sign * sz
        net[quote] -= sign * sz * px
        if f.get('fee_ccy'):
            net[f['fee_ccy']] += _dec(f['fee']) or D(0)
    balance = client.get('/api/v5/account/balance')
    details = {d.get('ccy'): d for d in ((balance[0] if balance else {}).get('details') or [])}
    currencies = [dict(ccy=c, account_eq=(details.get(c) or {}).get('eq'), bot_net_from_fills=str(v.quantize(D('0.00000001'))),
                       not_attributed=None if (details.get(c) or {}).get('eq') is None else
                       str((_dec(details[c]['eq']) - v).quantize(D('0.00000001'))))
                  for c, v in sorted(net.items())]
    okx_pos = [p for p in client.get('/api/v5/account/positions', dict(instType='SWAP')) if p.get('pos') not in (None, '', '0')]
    open_bot = [p for p in positions if p['status'] in ('opening', 'open', 'closing')]
    position_issues = []
    for p in open_bot:
        if p['inst_type'] == 'SWAP' and not any(x.get('instId') == p['inst_id'] for x in okx_pos):
            position_issues.append(dict(position_id=p['position_id'], inst_id=p['inst_id'], issue='abierta en el diario, sin posición en OKX'))
        if p['inst_type'] == 'SPOT':
            base = p['inst_id'].split('-')[0]
            if _dec((details.get(base) or {}).get('eq')) in (None, D(0)):
                position_issues.append(dict(position_id=p['position_id'], inst_id=p['inst_id'], issue=f'abierta en el diario, sin saldo {base} en OKX'))
    ok = not order_issues and not fill_issues and not position_issues
    return dict(
        at=now.isoformat(), platform='okx', environment='demo', method='solo GET autenticados (orders-history, fills-history, positions, balance)',
        ok=ok, orders=dict(journal=len(intents), okx_history=len(okx_orders), verified=verified_orders, by_class=counts,
                           outside_okx_window=outside_window, issues=order_issues[:200], not_from_this_journal=foreign[:100]),
        fills=dict(journal=len(fills), okx_history=len(okx_fills), verified=verified_fills, issues=fill_issues[:200],
                   okx_only=okx_only_fills[:100]),
        positions=dict(open_in_journal=len(open_bot), okx_swap_positions=len(okx_pos), issues=position_issues),
        currencies=currencies,
        attribution=('El saldo de la cuenta demo incluye los fondos iniciales que entrega OKX. «Movimiento neto del bot» se calcula solo '
                     'con las ejecuciones de órdenes del bot; el resto del saldo no se atribuye al bot.'),
        notes=['Las órdenes rechazadas (sCode distinto de 0) nunca llegan a existir en OKX: se verifica que OKX no las tenga.',
               'OKX conserva 7 días en orders-history y 3 meses en fills-history; lo anterior se marca «fuera de la ventana de OKX».'])


def main():
    from .client import DemoClient
    from .credentials import CredentialStore
    ap = argparse.ArgumentParser()
    ap.add_argument('--runtime', default='runtime/okx-demo')
    ap.add_argument('--out', required=True)
    a = ap.parse_args()
    out = Path(a.out)
    if out.exists() and any(out.iterdir()):
        raise SystemExit('La carpeta de salida debe ser nueva o estar vacía')
    out.mkdir(parents=True, exist_ok=True)
    store = CredentialStore(Path(a.runtime))
    report = run(DemoClient(store.get), Path(a.runtime) / 'journal.sqlite3')
    (out / 'reconcile.json').write_text(json.dumps(report, indent=1, ensure_ascii=False, default=str), encoding='utf-8')
    print(json.dumps(dict(ok=report['ok'], orders={k: v for k, v in report['orders'].items() if k not in ('issues', 'not_from_this_journal')},
                          order_issues=len(report['orders']['issues']), fills={k: v for k, v in report['fills'].items() if k not in ('issues', 'okx_only')},
                          fill_issues=len(report['fills']['issues']), okx_only_fills=len(report['fills']['okx_only']),
                          positions=report['positions']), ensure_ascii=False, indent=1))


if __name__ == '__main__':
    main()
