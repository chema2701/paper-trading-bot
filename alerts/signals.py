"""Alert contents built ONLY from the bot's own decisions and the simulated MEXC books.

Three kinds, never mixed:
  opportunity  - the bot's decision path would open now (dry evaluation, no order exists anywhere)
  sim_entry    - a simulated order of the local MEXC book was filled (opening)
  sim_exit     - a simulated position of the local book was reduced/closed (exit, stop, take, time, liquidation)
Nothing here produces prices or probabilities: every number comes from the quote/bars/book of the cycle.
"""
import json
from datetime import datetime, timedelta
from decimal import Decimal

from mexc import neural, policy

D = Decimal
MANUAL_NOTE = ('El bot no sigue operaciones manuales: si operas por tu cuenta a partir de este aviso, '
               'no recibirás su salida. Las salidas que se avisan son solo de posiciones SIMULADAS del bot.')
DISCLAIMER = ('Estrategia experimental en simulación local: no está validada ni demostrada rentable. '
              'No es una recomendación de inversión.')
ACTION_TEXT = dict(buy='Comprar', sell='Vender', open_long='Abrir largo (comprar)', open_short='Abrir corto',
                   close_long='Cerrar largo (vender)', close_short='Cerrar corto (comprar)')
EXIT_TEXT = dict(time='Salida por tiempo máximo configurado', reversal='Reversión de tendencia (reglas mexc-rules-v1)',
                 horizon=f'Horizonte del pronóstico cumplido ({neural.H} min)', stop='Stop de pérdida alcanzado',
                 take='Objetivo de ganancia alcanzado', liquidation='Liquidación simulada (se pierde el margen)',
                 manual='Cierre manual en el dashboard (simulación)', unknown='Salida simulada')


def _s(value, places=None):
    if value is None:
        return None
    value = D(str(value))
    if places is not None:
        value = value.quantize(D(1).scaleb(-places))
    text = format(value.normalize(), 'f')
    return text


def _iso(value):
    return value.isoformat() if isinstance(value, datetime) else value


def policy_info(policy_id):
    if str(policy_id).startswith('neural:'):
        return dict(id=policy_id, kind='Red neuronal candidata (probabilidades calibradas del propio modelo)', validated=False)
    return dict(id=policy_id, kind='Reglas experimentales, sin probabilidades (' + policy.VERSION + ')', validated=False)


def instrument(market, symbol, rules):
    if market == 'spot':
        base, quote = (rules.base, rules.quote) if rules else (symbol, 'USDT')
        return f'{base}/{quote} · MEXC spot ({symbol})'
    base, settle = (rules.base, rules.settle) if rules else (symbol, 'USDT')
    return f'{base} perpetuo {settle}-M · MEXC futuros ({symbol})'


def time_exit_minutes(policy_id, max_hold):
    if str(policy_id).startswith('neural:'):
        return min(int(max_hold), neural.H)
    return int(max_hold)


def _reasons(items, limit=700):
    out, used = [], 0
    for text in items or []:
        text = str(text)
        if used + len(text) > limit:
            out.append(text[:max(0, limit - used)] + '…')
            break
        out.append(text)
        used += len(text)
    return out


def opportunity(service, item, now, source_test):
    """Alert dict from one dry signal of MexcService._dry_signals (only unblocked ones are passed here)."""
    market, symbol, direction = item['market'], item['symbol'], item['direction']
    engine = service.engines[market]
    rules = engine.rules.get(symbol)
    risk = service.config[market]
    order, quote = item['order'], item['quote']
    made = item.get('forecast')
    bar_close = datetime.fromtimestamp((int(item['bar']) + 60_000) / 1000, tz=now.tzinfo)
    if made:
        expires = min(datetime.fromisoformat(made['expires_at']), bar_close + policy.MAX_BAR_AGE)
    else:
        expires = bar_close + policy.MAX_BAR_AGE
    hold = time_exit_minutes(item['policy'], risk.max_hold_minutes)
    if market == 'spot':
        price = D(str(quote['ask']))
        qty = D(order['quantity'])
        nominal = qty * price
        sizing = dict(notional_usdt=_s(nominal, 4), margin_usdt=_s(nominal, 4), quantity=_s(qty), quantity_unit=rules.base if rules else '',
                      leverage=None, exposure_note='Spot al contado: la exposición es el importe comprado (sin apalancamiento).')
        stop, take, action = order.get('stop_price'), order.get('take_price'), 'buy'
        price_kind = 'ask (precio de compra) de MEXC'
    else:
        price = D(str(quote['ask'] if direction == 'long' else quote['bid']))
        vol = D(order['vol'])
        nominal = rules.notional(vol, price)
        leverage = int(order.get('leverage') or risk.leverage)
        sizing = dict(notional_usdt=_s(nominal, 4), margin_usdt=_s(nominal / leverage, 4), contracts=_s(vol),
                      quantity=_s(vol * rules.contract_size), quantity_unit=rules.base, leverage=leverage,
                      exposure_note=f'Exposición nominal {_s(nominal, 2)} USDT con margen aislado {_s(nominal / leverage, 2)} USDT '
                                    f'(apalancamiento {leverage}x): el apalancamiento reduce el margen, no la exposición.')
        stop, take = order.get('stop_loss_price'), order.get('take_profit_price')
        action = 'open_long' if direction == 'long' else 'open_short'
        price_kind = ('ask' if direction == 'long' else 'bid') + ' de MEXC futuros'
    data_at = item.get('quote_at') or now
    probabilities = None
    if made:
        probabilities = dict(values=made.get('probabilities'), thresholds=made.get('thresholds'),
                             note='Probabilidades calibradas del modelo seleccionado; no son una garantía.')
    alert_id = f'opp-{market}-{symbol}-{direction}-{item["bar"]}'
    return dict(
        id=alert_id, kind='opportunity', test=bool(source_test), market=market, symbol=symbol,
        instrument=instrument(market, symbol, rules), direction=direction, action=action, action_text=ACTION_TEXT[action],
        price=_s(price), price_kind=price_kind, stop=_s(stop), take=_s(take),
        time_exit_minutes=hold, time_exit_text=f'Salida por tiempo a los {hold} min de la entrada',
        reasons=_reasons(item['reasons']), policy=policy_info(item['policy']), probabilities=probabilities,
        data_at=_iso(data_at), bar_close=_iso(bar_close), generated_at=_iso(now), expires_at=_iso(expires),
        status_text='Oportunidad: el bot NO ha ejecutado nada' + ('' if engine.session else ' (operaciones simuladas detenidas; solo observación)'),
        manual_tracking=False, manual_note=MANUAL_NOTE, disclaimer=DISCLAIMER, source=service.source, **sizing)


# ---- simulated book ---------------------------------------------------------------------------------------

def _opening(market, payload):
    return payload.get('side') == 'BUY' if market == 'spot' else payload.get('side') in (1, 3)


def _action(market, payload):
    if market == 'spot':
        return 'buy' if payload.get('side') == 'BUY' else 'sell'
    return {1: 'open_long', 2: 'close_short', 3: 'open_short', 4: 'close_long'}[payload.get('side')]


def _entry_intent(db, symbol, market, before):
    """Latest filled opening intent of the symbol created before `before` (gives stop/take/policy of the position)."""
    cond = "json_extract(payload,'$.side')='BUY'" if market == 'spot' else "json_extract(payload,'$.side') IN (1,3)"
    row = db.execute(f"SELECT request_id,payload,created_at FROM intents WHERE symbol=? AND {cond} AND CAST(filled AS REAL)>0 "
                     "AND created_at<=? ORDER BY created_at DESC LIMIT 1", (symbol, before)).fetchone()
    return row and dict(request_id=row[0], payload=json.loads(row[1]), created_at=row[2])


def _decision(db, kind, request_id):
    row = db.execute("SELECT detail FROM events WHERE kind=? AND json_extract(detail,'$.request_id')=? ORDER BY seq LIMIT 1",
                     (kind, request_id)).fetchone()
    return json.loads(row[0]) if row else None


def _exit_reason(market, intent, fills_price, entry):
    rid, origin = intent['request_id'], intent['origin']
    if origin == 'auto_exit':
        return rid.split('-')[-2] if rid.count('-') >= 2 else 'unknown'
    if rid.startswith('gap-'):
        return rid.rsplit('-', 1)[-1]
    if origin == 'protection' and entry:
        p = entry['payload']
        stop = p.get('stop_price') or p.get('stop_loss_price')
        long = market == 'spot' or p.get('side') == 1
        if stop is not None:
            hit_stop = fills_price <= D(stop) if long else fills_price >= D(stop)
            return 'stop' if hit_stop else 'take'
    return 'manual' if origin == 'manual' else 'unknown'


def book_alert(service, market, engine, intent, now, source_test):
    """Alert for one filled simulated intent (aggregating all its fills)."""
    db = engine.book.db
    rows = db.execute('SELECT qty,price,fee,realized,at FROM fills WHERE client_id=? ORDER BY venue_seq', (intent['client_id'],)).fetchall()
    if not rows:
        return None
    symbol, payload = intent['symbol'], intent['payload']
    rules = engine.rules.get(symbol)
    qty = sum((D(r[0]) for r in rows), D(0))
    value = sum((D(r[0]) * D(r[1]) for r in rows), D(0))
    price = value / qty if qty else D(0)
    fee = sum((D(r[2]) for r in rows), D(0))
    realized = sum((D(r[3]) for r in rows), D(0))
    filled_at = rows[-1][4]
    action = _action(market, payload)
    opening = _opening(market, payload)
    risk = service.config.get(market)
    if market == 'spot':
        sizing = dict(notional_usdt=_s(value, 4), margin_usdt=_s(value, 4) if opening else None, quantity=_s(qty),
                      quantity_unit=rules.base if rules else '', leverage=None)
    else:
        nominal = rules.notional(qty, price) if rules else value
        leverage = payload.get('leverage')
        entry = None if opening else _entry_intent(db, symbol, market, intent['created_at'])
        leverage = leverage or (entry and entry['payload'].get('leverage'))
        sizing = dict(notional_usdt=_s(nominal, 4), margin_usdt=_s(nominal / leverage, 4) if leverage else None, contracts=_s(qty),
                      quantity=_s(qty * rules.contract_size) if rules else None, quantity_unit=rules.base if rules else '',
                      leverage=leverage)
    base = dict(test=bool(source_test), market=market, symbol=symbol, instrument=instrument(market, symbol, rules), action=action,
                action_text=ACTION_TEXT[action], price=_s(price), price_kind='precio medio de ejecución simulada', fee_usdt=_s(fee, 6),
                data_at=filled_at, generated_at=_iso(now), expires_at=_iso(now + timedelta(hours=24)), order_origin=intent['origin'],
                request_id=intent['request_id'], manual_tracking=False, manual_note=MANUAL_NOTE, disclaimer=DISCLAIMER,
                source=service.source, **sizing)
    if opening:
        decision = _decision(db, 'entry_decision', intent['request_id']) or {}
        pid = decision.get('policy') or ('manual' if intent['origin'] == 'manual' else service.policy_id(market))
        hold = time_exit_minutes(pid, risk.max_hold_minutes) if risk else None
        opened = datetime.fromisoformat(rows[0][4])
        return dict(base, id=f'entry-{market}-{intent["request_id"]}', kind='sim_entry',
                    stop=payload.get('stop_price') or payload.get('stop_loss_price'),
                    take=payload.get('take_price') or payload.get('take_profit_price'),
                    time_exit_minutes=hold, time_exit_at=_iso(opened + timedelta(minutes=hold)) if hold else None,
                    time_exit_text=f'Salida por tiempo a los {hold} min ({(opened + timedelta(minutes=hold)).strftime("%H:%M")} UTC)' if hold else None,
                    reasons=_reasons(decision.get('reasons') or (['Orden manual simulada desde el dashboard'] if intent['origin'] == 'manual' else [])),
                    policy=policy_info(pid), probabilities=decision.get('probabilities') and dict(values=decision['probabilities']),
                    status_text='Operación SIMULADA ejecutada en el libro local MEXC (no es dinero real)')
    entry = _entry_intent(db, symbol, market, intent['created_at'])
    reason = _exit_reason(market, intent, price, entry)
    decision = entry and (_decision(db, 'entry_decision', entry['request_id']) or {})
    entry_price = None
    if entry:
        crow = db.execute('SELECT SUM(CAST(qty AS REAL)*CAST(price AS REAL)),SUM(CAST(qty AS REAL)) FROM fills f JOIN intents i '
                          'ON f.client_id=i.client_id WHERE i.request_id=?', (entry['request_id'],)).fetchone()
        if crow and crow[1]:
            entry_price = _s(D(str(crow[0])) / D(str(crow[1])))
    return dict(base, id=f'exit-{market}-{intent["request_id"]}', kind='sim_exit', exit_reason=reason,
                exit_text=EXIT_TEXT.get(reason, EXIT_TEXT['unknown']), entry_price=entry_price,
                entry_request_id=entry and entry['request_id'], realized_pnl_usdt=_s(realized, 6),
                reasons=[EXIT_TEXT.get(reason, EXIT_TEXT['unknown'])],
                policy=policy_info((decision or {}).get('policy') or service.policy_id(market)),
                status_text='Salida de una posición SIMULADA del bot (no implica que tú hayas comprado)')


def liquidation_alert(service, market, engine, seq, at, detail, now, source_test):
    symbol = detail.get('symbol')
    rules = engine.rules.get(symbol)
    side = detail.get('side')
    action = 'close_long' if side == 'long' else 'close_short'
    return dict(id=f'liq-{market}-{seq}', kind='sim_exit', test=bool(source_test), market=market, symbol=symbol,
                instrument=instrument(market, symbol, rules), action=action, action_text=ACTION_TEXT[action],
                price=_s(detail.get('fair')), price_kind='precio justo (fair) de MEXC', exit_reason='liquidation',
                exit_text=EXIT_TEXT['liquidation'], realized_pnl_usdt=_s(detail.get('pnl'), 6), reasons=[detail.get('note') or EXIT_TEXT['liquidation']],
                data_at=at, generated_at=_iso(now), expires_at=_iso(now + timedelta(hours=24)), manual_tracking=False,
                manual_note=MANUAL_NOTE, disclaimer=DISCLAIMER, policy=policy_info(service.policy_id(market)), source=service.source,
                status_text='Salida de una posición SIMULADA del bot (no implica que tú hayas comprado)')
