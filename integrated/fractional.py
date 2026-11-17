"""Candidate-only DAY fractions and a durable outbox. Legacy v2 stays frozen."""
import json
import re
from decimal import Decimal

from broker.alpaca_paper import PaperError, number
from multiasset.ledger import Ledger, identity, encoded, stamp


def validate_simple(p):
    common={'symbol','side','type','time_in_force','qty','order_class','extended_hours','client_order_id'}
    field={'limit':'limit_price','stop':'stop_price','market':None}.get(p.get('type'))
    expected=common|({field} if field else set())
    if (set(p)!=expected or p.get('order_class')!='simple' or p.get('time_in_force')!='day'
        or p.get('extended_hours') is not False or p.get('symbol')=='SPY'
        or not re.fullmatch(r'[A-Z]{1,5}(?:\.[A-Z])?',str(p.get('symbol')))
        or not re.fullmatch(r'ma-[0-9a-f]{32}',str(p.get('client_order_id')))
        or (p.get('side'),p.get('type')) not in {('buy','limit'),('sell','stop'),('sell','market')}):
        raise PaperError('Solo fracción PAPER limit DAY larga, stop DAY o salida market DAY propia; SPY excluida')
    qty=number(p['qty'])
    if qty<=0 or qty.as_tuple().exponent < -9:raise PaperError('Cantidad fraccionaria inválida')
    if field:
        price=number(p[field])
        if price<1 or price.as_tuple().exponent < -2:raise PaperError('Precio simple inválido')
    if p['side']=='buy' and qty*number(p['limit_price'])>10:raise PaperError('Entrada fraccionaria excede USD 10')


class CandidateLedger(Ledger):
    def reconcile(self,snapshot):
        # FILL qty/price have sub-cent precision; the account cash field is USD
        # currency precision. Apply the inherited one-cent tolerance in cents,
        # retaining BOTH raw amounts in the audit, without adjusting the ledger.
        from multiasset.evidence import PendingEvidence,SnapshotMismatch
        if snapshot['account']['id']!=self.config.account_id:raise PaperError('Snapshot de otra cuenta')
        with self.tx() as c:
            cash,positions=self.state(c)
            remote={p['symbol']:number(p['qty']) for p in snapshot['positions']}
            own={r['client_order_id'] for r in c.execute('SELECT * FROM ma_orders')}
            difference=number(snapshot['account']['cash'])-cash
            cent_difference=number(snapshot['account']['cash']).quantize(Decimal('.01'))-cash.quantize(Decimal('.01'))
            ok=(abs(cent_difference)<=Decimal('.01')
                and all(abs(remote.get(s,Decimal(0))-number(positions.get(s,{}).get('qty',0)))<=Decimal('.000000001') for s in set(remote)|set(positions))
                and all(o.get('client_order_id') in own for o in snapshot['open_orders']))
            if ok:
                c.execute('UPDATE binding SET last_reconciled=?',(stamp(),))
                c.execute('INSERT INTO ma_events(at,kind,detail) VALUES(?,?,?)',(stamp(),'cash_precision_reconciliation',
                    encoded(dict(raw_difference=str(difference),usd_cent_difference=str(cent_difference),tolerance_usd='.01',balances_changed=False))))
        if not ok:
            if self._may_be_temporal(snapshot):raise PendingEvidence('Evidencia financiera pendiente de GET')
            raise SnapshotMismatch('Efectivo, posiciones u órdenes ajenas requieren otra observación coherente')

    def stage(self,key,payload):
        if payload.get('order_class')!='simple':return super().stage(key,payload)
        validate_simple(payload);self.ready()
        if not key.startswith('paper-fraction-v2:') or payload['client_order_id']!=identity(self.config.account_id,key):
            raise PaperError('Identidad fraccionaria no válida')
        with self.tx() as c:
            old=c.execute('SELECT * FROM ma_orders WHERE client_order_id=? OR intent_key=?',(payload['client_order_id'],key)).fetchone()
            if old:
                if old['request']!=encoded(payload):raise PaperError('Identidad reutilizada con otros parámetros')
                return dict(old)
            c.execute('INSERT INTO ma_orders(client_order_id,intent_key,symbol,side,request,status,updated_at) VALUES(?,?,?,?,?,?,?)',
                (payload['client_order_id'],key,payload['symbol'],payload['side'],encoded(payload),'prepared',stamp()))
        return next(o for o in self.orders() if o['client_order_id']==payload['client_order_id'])


def protection_issues(report):
    from multiasset.engine import protection_issues as legacy
    issues=legacy(report)
    # Only substitute the explicitly owned fractional route. Imported positions
    # and whole brackets continue to require their original native protection.
    fractions={o['symbol'] for o in report['orders'] if o['side']=='buy' and o['intent_key'].startswith('paper-fraction-v2:')}
    for symbol in fractions:
        qty=number(report['positions'].get(symbol,{}).get('qty',0))
        if qty<=0:continue
        issues=[s for s in issues if not s.startswith(symbol+':')]
        stops=[o for o in report['orders'] if o['symbol']==symbol and o['side']=='sell'
            and o['intent_key'].startswith('paper-fraction-v2:') and o['status'] in {'new','accepted','partially_filled'}
            and json.loads(o['request']).get('type')=='stop']
        covered=sum((number(json.loads(o['request'])['qty'])-number(o['filled_qty']) for o in stops),Decimal(0))
        if covered!=qty:issues.append(symbol+': protección fraccionaria DAY ausente/incompleta; entradas pausadas, TP/tiempo requieren gestión local')
    return issues
