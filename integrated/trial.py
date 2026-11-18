"""Explicitly authorized PAPER trial, separate from scientific validation.

The private receipt configures eligibility only. An authenticated dashboard
activation, reconciliation and every existing execution guard are still needed.
"""
import json
from decimal import Decimal
from pathlib import Path

from broker.alpaca_paper import PaperError, number

VERSION = 'paper-manual-trial-v1'
MODEL_SHA = '9a48f35926db02f190c5acb2df79ac661e00fca008e7ad5b961b238e6d1b8782'
REFERENCE_ORDER = 'tb-d097ba6d555e5c51a4516d4fb774450c'
REFERENCE_QTY = '0.01311323'
REFERENCE_COST = '9.98999955798'
PROBABILITY_MIN = .8
NOTICE = ('Ensayo experimental PAPER autorizado; estrategia sin validar. '
          'No exige rentabilidad demostrada y no la presupone. '
          'SPY es referencia, sin compras ni ventas; su lote heredado no se gestiona.')


def status(root, account_id=None):
    path = Path(root)/'config/paper-trial.local.json'
    if not path.exists():
        return None
    try:
        receipt = json.loads(path.read_text(encoding='utf-8'))
        expected = dict(version=VERSION, mode='experimental_paper',
            account_id=account_id or receipt['account_id'], model_sha256=MODEL_SHA,
            authorized_on='2026-11-18', allow_unvalidated_strategy=True,
            manual_activation_required=True, per_entry_usd=10, max_positions=10,
            spy_reference_only=True, legacy_spy_managed=False,
            reference_order=REFERENCE_ORDER, reference_qty=REFERENCE_QTY,
            reference_cost=REFERENCE_COST)
        if receipt != expected or not isinstance(receipt['account_id'], str) or not receipt['account_id']:
            raise ValueError('Receipt does not match the authorized trial')
        return dict(authorized=True, version=VERSION, mode='experimental_paper',
            strategy_validated=False, model_sha256=MODEL_SHA,
            account_id=receipt['account_id'], reference_only=True,
            probability_min=PROBABILITY_MIN, reason=NOTICE)
    except (ValueError, KeyError, OSError, TypeError):
        return dict(authorized=False, version=VERSION, mode='experimental_paper',
            strategy_validated=False, reference_only=True,
            reason='Autorización del ensayo PAPER inválida; conservar compras apagadas y revisar el recibo local')


def reference_inventory(report, authorization):
    """Exempt only the unchanged, known legacy lot from owned-trade protection.

    Never remove it from accounting, cash, exposure or slot calculations. Any
    other SPY lot/order/fill keeps the usual protection block.
    """
    info = dict(symbol='SPY', reference_only=True, managed=False,
        exempt_from_owned_protection=False,
        notice='SPY se usa como comparación de mercado; no garantiza un precio mínimo.')
    if not (authorization.get('authorized') and authorization.get('mode')=='experimental_paper'):
        return info
    qty = number(report['positions'].get('SPY', {}).get('qty', 0))
    info['qty'] = str(qty)
    if qty == 0:
        return info
    orders = [o for o in report['orders'] if o['symbol']=='SPY']
    fills = [f for f in report['fills'] if f['symbol']=='SPY']
    unchanged = (qty == Decimal(REFERENCE_QTY)
        and number(report['positions']['SPY']['cost']) == Decimal(REFERENCE_COST)
        and len(orders)==1 and len(fills)==1
        and orders[0]['client_order_id']==REFERENCE_ORDER
        and orders[0]['side']=='buy' and orders[0]['status']=='filled'
        and not orders[0]['parent']
        and fills[0]['client_order_id']==REFERENCE_ORDER
        and fills[0]['side']=='buy' and number(fills[0]['qty'])==qty)
    info['exempt_from_owned_protection'] = unchanged
    info['notice'] = ('Lote heredado SPY visible, sin protección gestionada por esta candidata. '
        'Conserva su riesgo y cuenta dentro de las diez posiciones; no se compra ni se vende.'
        if unchanged else 'SPY cambió respecto al lote heredado autorizado; revisar la conciliación y conservar bloqueo.')
    return info


def decide(signal, authorization):
    checks = []
    def test(name, ok):
        checks.append(dict(name=name, ok=bool(ok)))
    test('autorización explícita de ensayo PAPER', authorization.get('authorized') is True)
    test('activo distinto de SPY', signal.get('symbol')!='SPY')
    try:
        p = number(signal.get('probability_net'))
        spread = number(signal.get('spread_bps'))
        test('probabilidad neta >= 0.80 (criterio experimental)', number('.8')<=p<=1)
        test('spread finito no negativo', spread>=0)
    except (ValueError, TypeError, PaperError):
        test('probabilidad y spread finitos disponibles', False)
    test('calidad de datos', signal.get('quality_ok') is True)
    test('datos vigentes <= 90 s', signal.get('fresh') is True)
    test('modelo congelado autorizado', bool(authorization.get('model_sha256'))
        and signal.get('model_sha256')==authorization.get('model_sha256'))
    ok = all(c['ok'] for c in checks)
    return dict(allowed=ok, version=VERSION, checks=checks, net_expectation_bps=None,
        strategy_validated=False,
        reason='Criterios del ensayo PAPER cumplidos; rentabilidad no validada' if ok else
            '; '.join(c['name'] for c in checks if not c['ok']))
