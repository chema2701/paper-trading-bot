"""Offline broker for dedicated demonstrations. No HTTP, credentials or real account."""
import copy
from datetime import datetime, timedelta, timezone
from decimal import Decimal,ROUND_DOWN

from broker.alpaca_paper import PaperError, UncertainResponse, number
from execution.accounting_lock import contexto_datos
from execution.alpaca_ledger import PaperLedger
from multiasset.ledger import migrate_copy
from multiasset.provider import validate_entry
from multiasset.settings import UNIVERSE

ACCOUNT = '00000000-0000-4000-8000-000000000001'


class SimulatedProvider:
    synthetic = True

    def __init__(self, config):
        if config.account_id != ACCOUNT or config.key_id or config.secret:
            raise PaperError('El simulador exige UUID ficticio y ausencia de credenciales')
        self.config = config
        self.now = datetime(2026,11,16,15,tzinfo=timezone.utc)
        self.cash, self.mark = Decimal('1000'), Decimal('5.60')
        self.quantities, self.orders, self.fills = {}, {}, []
        self.posts, self.patches, self.deletes = [], [], []
        self.cancel_behavior='canceled'
        self.behavior, self.exit_behavior = 'filled', 'filled'
        self.disconnected, self.stale, self.open = False, False, True
        self.fixture_signals = {'AAPL':dict(probability_net=.9, expected_gross_bps=50,
            spread_bps=18, quality_ok=True, accepted_validation=True)}

    def account(self):
        if self.disconnected:
            raise UncertainResponse('Desconexión simulada')
        value = sum((q*self.mark for q in self.quantities.values()), Decimal(0))
        return dict(id=ACCOUNT,status='ACTIVE',currency='USD',cash=str(self.cash),equity=str(self.cash+value),
            last_equity='1000',long_market_value=str(value),short_market_value='0',
            trading_blocked=False,account_blocked=False,trade_suspended_by_user=False)

    def clock(self):
        return dict(timestamp=self.now.isoformat(),is_open=self.open,
            next_close=self.now.replace(hour=21,minute=0,second=0).isoformat())

    def snapshot(self):
        return dict(account=self.account(),clock=self.clock(),positions=[dict(symbol=s,qty=str(q),
            qty_available=str(q),side='long',asset_class='us_equity',market_value=str(q*self.mark))
            for s,q in self.quantities.items() if q],open_orders=[copy.deepcopy(o) for o in self.orders.values()
            if o['status'] not in {'filled','canceled','expired','rejected','replaced'}])

    def market(self, at=None, clock=None):
        self.account(); end=self.now.date(); day=end-timedelta(days=500); days=[]
        while day<end:
            if day.weekday()<5: days.append(day.isoformat())
            day+=timedelta(days=1)
        return dict(clock=self.clock(),session=str(end),last_complete=days[-1],sessions=days,
            observed_at=self.now.isoformat(),source='SOFTWARE_TEST_FIXTURE')

    def assets(self):
        return {s:dict(symbol=s,tradable=True,fractionable=True,status='active',exchange='NASDAQ',**{'class':'us_equity'}) for s in UNIVERSE}

    def data(self,symbols,market):
        days=market['sessions'][-240:]
        return ({s:[dict(t=d+'T05:00:00Z',c=2+i*.015,v=10000000) for i,d in enumerate(days)] for s in symbols},
            {s:self.quote(s) for s in symbols})

    def quote(self,symbol):
        self.account()
        return dict(t=(self.now-timedelta(minutes=10) if self.stale else self.now).isoformat(),
            bp=str(self.mark-Decimal('.01')),ap=str(self.mark),bs=100,**{'as':100})

    def find(self,cid):
        self.account(); order=self.orders.get(cid)
        if order is None:return None
        result=copy.deepcopy(order)
        if order.get('order_class')=='bracket':
            result['legs']=[copy.deepcopy(self.orders[order['take_id']]),copy.deepcopy(self.orders[cid+'-sl'])]
        return result

    def order(self,bid):
        self.account()
        return copy.deepcopy(next(o for o in self.orders.values() if o['id']==bid))

    def activities(self):
        self.account();return copy.deepcopy(self.fills)

    def fill(self,cid,qty,price,status='filled'):
        o=self.orders[cid];q,p=number(qty),number(price);old=number(o['filled_qty'])
        previous=old*number(o['filled_avg_price'] or 0)
        o.update(filled_qty=str(old+q),filled_avg_price=str((previous+q*p)/(old+q)),status=status)
        sign=1 if o['side']=='buy' else -1
        self.cash-=sign*q*p;self.quantities[o['symbol']]=self.quantities.get(o['symbol'],Decimal(0))+sign*q
        self.fills.append(dict(id='fill-'+str(len(self.fills)),activity_type='FILL',order_id=o['id'],symbol=o['symbol'],
            side=o['side'],qty=str(q),price=str(p),transaction_time=(self.now+timedelta(microseconds=len(self.fills))).isoformat()))
        if o.get('order_class')=='bracket' and status=='filled':
            self.orders[cid+'-tp']['status']=self.orders[cid+'-sl']['status']='new'
        if o['side']=='sell' and status=='filled':
            parent=next((p for p in self.orders.values() if p.get('order_class')=='bracket' and p['symbol']==o['symbol']),None)
            if parent:
                sibling=parent['client_order_id']+'-sl' if o['type']=='limit' else parent['take_id']
                self.orders[sibling]['status']='canceled'

    def submit(self,payload,guard=None):
        if payload.get('order_class')=='simple':return self._submit_simple(payload,guard)
        validate_entry(payload)
        if guard:guard()
        self.posts.append(copy.deepcopy(payload))
        if self.behavior=='timeout_before':raise UncertainResponse('Timeout simulado previo a recepción')
        cid=payload['client_order_id']
        if cid in self.orders:raise PaperError('POST duplicado')
        self.orders[cid]=dict(payload,id='order-'+str(len(self.posts)),status='accepted',filled_qty='0',filled_avg_price=None,take_id=cid+'-tp')
        for suffix,kind,field,price in [('-tp','limit','limit_price',payload['take_profit']['limit_price']),('-sl','stop','stop_price',payload['stop_loss']['stop_price'])]:
            self.orders[cid+suffix]=dict(id=self.orders[cid]['id']+suffix,client_order_id=cid+suffix,symbol=payload['symbol'],
                side='sell',qty=payload['qty'],type=kind,time_in_force='gtc',extended_hours=False,status='held',
                filled_qty='0',filled_avg_price=None,**{field:price})
        if self.behavior in {'filled','timeout_after_fill'}:self.fill(cid,payload['qty'],self.mark)
        elif self.behavior=='partial':self.fill(cid,'.5',self.mark,'partially_filled')
        elif self.behavior=='rejected':
            self.orders[cid]['status']='rejected';self.orders[cid+'-sl']['status']=self.orders[cid+'-tp']['status']='canceled'
        if self.behavior in {'timeout_after','timeout_after_fill'}:raise UncertainResponse('Respuesta simulada perdida')
        return self.find(cid)

    def submit_legacy_spy(self,payload,guard):
        return self._submit_simple(payload,guard,legacy_spy=True)

    def _submit_simple(self,payload,guard,legacy_spy=False):
        from .fractional import validate_simple
        if legacy_spy:
            from .legacy_spy import validate
            validate(payload)
        else:validate_simple(payload)
        if guard:guard()
        self.posts.append(copy.deepcopy(payload))
        if self.behavior=='timeout_before':raise UncertainResponse('Timeout antes de simple')
        cid=payload['client_order_id']
        if cid in self.orders:raise PaperError('POST duplicado')
        self.orders[cid]=dict(payload,id='simple-'+str(len(self.posts)),status='new',filled_qty='0',filled_avg_price=None)
        if self.behavior=='rejected':self.orders[cid]['status']='rejected'
        elif payload['type']!='stop':
            if self.behavior=='partial':self.fill(cid,str((number(payload['qty'])/2).quantize(Decimal('.000000001'),rounding=ROUND_DOWN)),self.mark,'partially_filled')
            elif self.behavior in {'filled','timeout_after_fill'}:self.fill(cid,payload['qty'],self.mark)
        if self.behavior in {'timeout_after','timeout_after_fill'}:raise UncertainResponse('Respuesta simple perdida')
        return self.find(cid)

    def cancel_owned(self,bid,guard):
        guard();self.deletes.append(bid)
        if self.cancel_behavior=='timeout_before':raise UncertainResponse('Cancelación perdida')
        order=next(o for o in self.orders.values() if o['id']==bid)
        if self.cancel_behavior=='fill_race':
            self.fill(order['client_order_id'],str(number(order['qty'])-number(order['filled_qty'])),order.get('stop_price',self.mark))
        else:order['status']='canceled'
        if self.cancel_behavior=='timeout_after':raise UncertainResponse('Respuesta de cancelación perdida')

    def replace_take(self,bid,price,identity,guard):
        guard();self.patches.append(identity)
        if self.exit_behavior=='timeout_before':raise UncertainResponse('PATCH perdido antes de recepción')
        original=next(o for o in self.orders.values() if o['id']==bid)
        original['status']='replaced'
        replacement=dict(original,id=bid+'-replacement',client_order_id=identity,limit_price=price,status='new',replaces=bid)
        original['replaced_by']=replacement['id'];self.orders[identity]=replacement
        parent=next(o for o in self.orders.values() if o.get('take_id')==original['client_order_id'])
        parent['take_id']=identity
        if self.exit_behavior in {'filled','timeout_after_fill'}:self.fill(identity,original['qty'],price)
        if self.exit_behavior=='timeout_after_fill':raise UncertainResponse('PATCH recibido; respuesta perdida')
        return copy.deepcopy(replacement)


def bootstrap(provider):
    old=PaperLedger(provider.config)
    with contexto_datos(old.path.parent):old.bind(provider.snapshot())
    return migrate_copy(old.path,provider.config)
