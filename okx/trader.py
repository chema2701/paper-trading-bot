"""Order management against the OKX DEMO account. OKX answers and fills are the source of truth.

Guarantees:
  - The clOrdId is saved (status 'prepared') BEFORE the request is sent, and every order carries expTime (now + 5 s):
    OKX discards it if it is processed later. A lost reply (Uncertain) is resolved by GET /trade/order?clOrdId; when OKX
    still does not know it after expTime + margin, it was never accepted ('not_received'). No order is re-sent blindly.
  - Entries are marketable IOC limit orders (price protection); partial fills are kept as they are; IOC leftovers are
    cancelled by OKX itself.
  - Stop and take-profit are attached to the entry (OKX attachAlgoOrds). After the fill the attached algo is looked up in
    orders-algo-pending: if present the protection is 'nativa' (runs on OKX servers even with this computer off),
    otherwise 'local' (only while this process runs) and it is shown as such.
  - Fills without a clOrdId of this bot (native TP/SL execution) close a bot position only when they are on the closing
    side of an open bot position of the same instrument, after it opened. Manual trades in the same instruments of the
    demo account would be ambiguous: the dashboard asks not to do them.
"""
import time
from datetime import datetime, timezone
from decimal import Decimal

from . import instruments as ins
from .authorization import PERMISSION_CODES
from .client import ORDER_NOT_FOUND, NetworkError, OkxError, Uncertain
from .journal import OPEN_STATUSES, new_client_id, utc

D = Decimal
EXP_MS = 5000
NOT_RECEIVED_AFTER_MS = 15000


class TradeBlocked(RuntimeError):
    pass


class Trader:
    def __init__(self, client, journal, clock=time.time):
        self.client, self.journal, self.clock = client, journal, clock
        self.instruments = {}          # inst_id -> Instrument
        self.fees = {}                 # 'SPOT'|'SWAP' -> (taker rate Decimal, source)
        self.account = None            # /account/config row
        self.leverage_set = {}         # inst_id -> lever
        self.account_instruments = None   # {'SPOT': [...]|None, 'SWAP': [...]|None}
        self.account_instruments_error = None
        self.last_fill_sync = {}
        self.errors = []
        self.authorization = None      # okx.authorization.Authorization: learns per-instrument permission from OKX answers

    # ---- account context ---------------------------------------------------------------------------
    def load_account(self):
        rows = self.client.get('/api/v5/account/config')
        self.account = rows[0] if rows else {}
        return self.account

    @property
    def pos_mode(self):
        return (self.account or {}).get('posMode', 'net_mode')

    @property
    def swap_allowed(self):
        return str((self.account or {}).get('acctLv')) in ('2', '3')

    def load_instruments(self):
        found = {}
        for kind in ('SPOT', 'SWAP'):
            for item in self.client.get('/api/v5/public/instruments', dict(instType=kind)):
                inst = ins.parse(item)
                if inst is not None:
                    found[inst.inst_id] = inst
        if found:
            self.instruments = found
        return self.instruments

    def load_account_instruments(self):
        """Instruments this account may trade (GET /account/instruments, read permission). None per type when OKX did not answer:
        the universe then relies on the public catalogue and says that availability for the account was not verified."""
        out = {}
        for kind in ('SPOT', 'SWAP'):
            try:
                out[kind] = [r['instId'] for r in self.client.get('/api/v5/account/instruments', dict(instType=kind)) if r.get('instId')]
            except (OkxError, NetworkError) as error:
                out[kind] = None
                self.account_instruments_error = f'{kind}: {error}'
        self.account_instruments = out
        return out

    def load_fees(self):
        for kind in ('SPOT', 'SWAP'):
            try:
                params = dict(instType=kind) if kind == 'SPOT' else dict(instType=kind, instFamily='BTC-USDT')
                rows = self.client.get('/api/v5/account/trade-fee', params)
                row = rows[0] if rows else {}
                raw = row.get('takerU') if kind == 'SWAP' and row.get('takerU') else row.get('taker')
                self.fees[kind] = (abs(D(str(raw))), 'OKX /account/trade-fee') if raw not in (None, '') else (ins.DEFAULT_FEES[kind], 'estimada (OKX no la informó)')
            except (OkxError, NetworkError) as error:
                self.fees[kind] = (ins.DEFAULT_FEES[kind], f'estimada conservadora: {error}')
        return self.fees

    def fee(self, inst):
        return self.fees.get(inst.inst_type, (ins.DEFAULT_FEES[inst.inst_type], 'estimada'))[0]

    # ---- orders ----------------------------------------------------------------------------------------
    def _td_mode(self, inst):
        return 'cash' if inst.inst_type == 'SPOT' else 'isolated'

    def _pos_side(self, inst, direction):
        if inst.inst_type != 'SWAP':
            return None
        return direction if self.pos_mode == 'long_short_mode' else None

    def ensure_leverage(self, inst, lever, direction):
        if inst.inst_type != 'SWAP':
            return
        key = (inst.inst_id, direction if self.pos_mode == 'long_short_mode' else 'net')
        if self.leverage_set.get(key) == str(lever):
            return
        body = dict(instId=inst.inst_id, lever=str(lever), mgnMode='isolated')
        if self.pos_mode == 'long_short_mode':
            body['posSide'] = direction
        self.client.post('/api/v5/account/set-leverage', body)
        self.leverage_set[key] = str(lever)
        self.journal.log('leverage_set', inst_id=inst.inst_id, lever=str(lever), mgn_mode='isolated', pos_side=body.get('posSide'))

    def _send(self, cl_ord_id, body):
        exp = int(self.client.now() * 1000) + EXP_MS
        try:
            rows = self.client.post('/api/v5/trade/order', body, exp_ms=exp)
        except Uncertain as error:
            self.journal.set_status(cl_ord_id, 'uncertain', reason=str(error))
            return self.journal.intent(cl_ord_id)
        except OkxError as error:
            self.journal.set_status(cl_ord_id, 'rejected', reason=f'{error.code}: {error.message}')
            if self.authorization is not None and str(error.code) in PERMISSION_CODES:
                self.authorization.record_rejection(body['instId'], 'SWAP' if body['instId'].endswith('-SWAP') else 'SPOT',
                                                    error.code, error.message, cl_ord_id)
            return self.journal.intent(cl_ord_id)
        row = rows[0] if rows else {}
        self.journal.set_status(cl_ord_id, 'submitted', ord_id=row.get('ordId'))
        if self.authorization is not None:
            self.authorization.record_accepted(body['instId'], 'SWAP' if body['instId'].endswith('-SWAP') else 'SPOT', cl_ord_id)
        return self.journal.intent(cl_ord_id)

    def open(self, inst, direction, quote, budget, stop_pct, take_pct, lever, policy, decision):
        """Send one entry. Raises SizingError/TradeBlocked before sending; returns the intent after sending."""
        if not inst.tradable:
            raise TradeBlocked(f'{inst.inst_id} no está en estado live (estado {inst.state})')
        if inst.inst_type == 'SWAP' and not self.swap_allowed:
            raise TradeBlocked('La cuenta demo está en modo Spot: los perpetuos requieren modo Futuros o Margen multimoneda')
        if inst.inst_type == 'SPOT' and direction != 'long':
            raise TradeBlocked('Spot solo abre largos (sin préstamo de margen)')
        if self.authorization is not None and self.authorization.blocked(inst.inst_id):
            d = self.authorization.detail(inst.inst_id)
            raise TradeBlocked(f'OKX rechazó {inst.inst_id} por permisos de la clave ({d.get("code")}: {d.get("meaning")}); '
                               'pulsa «Volver a comprobar permisos» tras cambiar la clave en OKX')
        side = 'buy' if direction == 'long' else 'sell'
        bid, ask = quote['bid'], quote['ask']
        px = ins.limit_price(inst, side, bid, ask)
        worst = max(px, ask)
        sz, nominal, fee = ins.entry_size(inst, worst, budget, self.fee(inst))
        ref = ask if direction == 'long' else bid
        stop, take = ins.levels(direction, ref, stop_pct, take_pct, inst.tick)
        self.ensure_leverage(inst, lever, direction)
        cid = new_client_id('pe')
        position_id = 'p' + cid[2:]
        body = dict(instId=inst.inst_id, tdMode=self._td_mode(inst), side=side, ordType='ioc', sz=str(sz), px=str(px), clOrdId=cid,
                    tag='paperbot', attachAlgoOrds=[dict(attachAlgoClOrdId='a' + cid[2:], tpTriggerPx=str(take), tpOrdPx='-1',
                                                         slTriggerPx=str(stop), slOrdPx='-1', tpTriggerPxType='last', slTriggerPxType='last')])
        pos_side = self._pos_side(inst, direction)
        if pos_side:
            body['posSide'] = pos_side
        exp = int(self.client.now() * 1000) + EXP_MS
        self.journal.prepare(cid, inst, 'entry', direction, side, pos_side, body['tdMode'], 'ioc', sz, px, policy, position_id,
                             dict(body=body, nominal=str(nominal), fee_est=str(fee), lever=str(lever)), exp, decision)
        self.journal.open_position(position_id, inst, direction, cid, stop, take, policy)
        return self._send(cid, body)

    def close(self, position, inst, quote, reason):
        """Send a closing IOC order for the open quantity of a bot position (after cancelling its pending algos)."""
        qty, *_ = self.journal.position_amounts(position)
        direction = position['direction']
        side = 'sell' if direction == 'long' else 'buy'
        self.cancel_algos(position)
        if position['protection'] == 'nativa':
            # The native stop/take were just cancelled: until this exit fills, the local stop/take must take over.
            self.journal.update_position(position['position_id'], protection='local', algo_ids=[])
        if inst.inst_type == 'SPOT':
            try:
                avail = self.spot_available(inst.base)
            except (OkxError, NetworkError):
                avail = qty
            qty = min(qty, avail)
        sz = ins.floor_to(qty, inst.lot)
        if sz < max(inst.min_sz, inst.lot):
            self.journal.update_position(position['position_id'], status='closed', closed_at=utc().isoformat(),
                                         close_reason=f'{reason}; residuo {qty} {inst.base} por debajo del mínimo de OKX (no vendible)',
                                         note='residuo')
            return None
        px = ins.limit_price(inst, side, quote['bid'], quote['ask'], ins.EXIT_SLIPPAGE)
        cid = new_client_id('px')
        body = dict(instId=inst.inst_id, tdMode=self._td_mode(inst), side=side, ordType='ioc', sz=str(sz), px=str(px), clOrdId=cid,
                    tag='paperbot')
        pos_side = self._pos_side(inst, direction)
        if pos_side:
            body['posSide'] = pos_side
        elif inst.inst_type == 'SWAP':
            body['reduceOnly'] = True
        exp = int(self.client.now() * 1000) + EXP_MS
        self.journal.prepare(cid, inst, 'exit', direction, side, pos_side, body['tdMode'], 'ioc', sz, px, position['policy'],
                             position['position_id'], dict(body=body), exp, dict(reason=reason))
        self.journal.update_position(position['position_id'], status='closing', close_reason=reason)
        return self._send(cid, body)

    def spot_available(self, ccy):
        rows = self.client.get('/api/v5/account/balance', dict(ccy=ccy))
        for detail in (rows[0].get('details') if rows else []) or []:
            if detail.get('ccy') == ccy:
                return D(detail.get('availBal') or '0')
        return D(0)

    def cancel_algos(self, position):
        ids = self.pending_algos(position)
        if ids:
            try:
                self.client.post('/api/v5/trade/cancel-algos', [dict(instId=position['inst_id'], algoId=a) for a in ids])
                self.journal.log('algos_cancelled', position_id=position['position_id'], algo_ids=ids)
            except (OkxError, NetworkError) as error:
                self.journal.log('algos_cancel_failed', position_id=position['position_id'], error=str(error))

    def pending_algos(self, position):
        found = []
        for kind in ('oco', 'conditional'):
            try:
                rows = self.client.get('/api/v5/trade/orders-algo-pending', dict(ordType=kind, instId=position['inst_id']))
            except OkxError:
                continue
            for row in rows:
                if (row.get('attachAlgoClOrdId') or row.get('algoClOrdId') or '').endswith(position['position_id'][1:]) or \
                        row.get('ordId') == self._entry_ord_id(position):
                    found.append(row['algoId'])
        return found

    def _entry_ord_id(self, position):
        intent = self.journal.intent(position['entry_cl_ord_id'])
        return intent and intent['ord_id']

    # ---- reconciliation ----------------------------------------------------------------------------------
    def reconcile_orders(self):
        """Resolve every non-terminal intent from OKX by clOrdId."""
        now_ms = int(self.client.now() * 1000)
        for intent in self.journal.intents(OPEN_STATUSES, limit=500):
            try:
                rows = self.client.get('/api/v5/trade/order', dict(instId=intent['inst_id'], clOrdId=intent['cl_ord_id']))
            except OkxError as error:
                if error.code in ORDER_NOT_FOUND:
                    if now_ms > (intent['exp_ms'] or 0) + NOT_RECEIVED_AFTER_MS:
                        self.journal.set_status(intent['cl_ord_id'], 'not_received',
                                                reason='OKX no conoce el clOrdId tras su expTime: la orden nunca se aceptó')
                    continue
                self.errors.append(f'Consulta {intent["cl_ord_id"]}: {error}')
                continue
            except NetworkError:
                continue
            if rows:
                self.journal.apply_okx_order(rows[0])

    def sync_fills(self):
        """Pull recent fills (last 3 days endpoint) for SPOT and SWAP; insert new ones idempotently."""
        added = 0
        for kind in ('SPOT', 'SWAP'):
            after = None
            for _ in range(5):
                params = dict(instType=kind, limit='100')
                if after:
                    params['after'] = after
                rows = self.client.get('/api/v5/trade/fills', params)
                if not rows:
                    break
                new = sum(self.journal.add_fill(r, 'rest:/trade/fills') for r in rows)
                added += new
                if new < len(rows) or len(rows) < 100:
                    break
                after = rows[-1].get('billId')
        self.last_fill_sync = dict(at=utc().isoformat(), added=added)
        return added

    def attach_external_exits(self, position):
        """Native TP/SL (or other closing) fills without our clOrdId, on the closing side, after the position opened."""
        side = 'sell' if position['direction'] == 'long' else 'buy'
        opened = int(datetime.fromisoformat(position['opened_at']).timestamp() * 1000)
        qty, *_ = self.journal.position_amounts(position)
        for fill in self.journal.unassigned_fills(position['inst_id'], side, opened):
            if qty <= 0:
                break
            if fill['cl_ord_id']:
                continue
            self.journal.assign_fill(position['inst_id'], fill['trade_id'], position['position_id'], 'exit_native')
            qty -= D(fill['fill_sz'])

    def refresh_positions(self):
        """Advance the life cycle of bot positions from the fills and intents recorded from OKX."""
        for position in self.journal.positions():
            inst = self.instruments.get(position['inst_id'])
            entry = self.journal.intent(position['entry_cl_ord_id'])
            self.attach_external_exits(position)
            open_qty, entry_qty, *_ = self.journal.position_amounts(position)
            if position['status'] == 'opening':
                if entry and entry['status'] in ('rejected', 'not_received') or (entry and entry['status'] in ('canceled', 'filled')
                                                                                 and entry_qty <= 0):
                    self.journal.update_position(position['position_id'], status='void', closed_at=utc().isoformat(),
                                                 close_reason=f'Entrada sin ejecución ({entry["status"]}: {entry["reason"] or "IOC sin contrapartida"})')
                elif entry_qty > 0 and entry and entry['status'] in ('filled', 'canceled'):
                    algos = self.pending_algos(position)
                    self.journal.update_position(position['position_id'], status='open', protection='nativa' if algos else 'local',
                                                 algo_ids=algos)
            elif position['status'] in ('open', 'closing') and inst is not None:
                if open_qty < max(inst.min_sz, inst.lot) and entry_qty > 0:
                    pending_exit = [i for i in self.journal.intents(OPEN_STATUSES, purpose='exit') if i['position_id'] == position['position_id']]
                    if not pending_exit:
                        self.journal.update_position(position['position_id'], status='closed', closed_at=utc().isoformat(),
                                                     close_reason=position['close_reason'] or 'Cerrada en OKX (stop/objetivo nativo)')
                elif position['status'] == 'closing':
                    pending_exit = [i for i in self.journal.intents(OPEN_STATUSES, purpose='exit') if i['position_id'] == position['position_id']]
                    if not pending_exit:
                        self.journal.update_position(position['position_id'], status='open')   # partial/no fill: retried by the service
