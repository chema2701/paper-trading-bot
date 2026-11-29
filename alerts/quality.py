"""Selective phone notifications: relevance of a bot signal, computed ONLY from data the bot already has.

This module decides what reaches the phone. It never changes trading decisions, orders, risk limits,
balances or model probabilities: the engine has already decided before anything here runs.

Four separate quantities, never mixed:
  relevance (0-100)  technical ranking of how much the move stands out (move vs. usual variation, volume, net reward/risk).
                     It is NOT a probability of success and NOT an expected return.
  target_net_usdt    scenario: net result if the target is reached (entry/exit taker fees and current spread included).
  stop_risk_usdt     scenario: net loss if the stop is reached (same costs).
  model              only when the selected policy really produces calibrated probabilities (neural candidate);
                     its probability is of "15-min return above costs", so the expected value of the stop/target
                     trade is NOT derivable from it and is reported as not computable.

Thresholds below are preliminary technical proposals (not scientifically validated): every one is shown
with its meaning in the dashboard and can be changed there.
"""
import math
from decimal import Decimal, InvalidOperation
from statistics import pstdev

D = Decimal
VERSION = 'relevance-v1'
DEFAULTS = dict(selective=True, min_move_pct=0.4, min_move_sigma=2.0, max_move_sigma=8.0, max_shock_sigma=3.0,
                min_volume_ratio=1.3, min_quote_volume_24h=1_000_000, max_spread_bps=5.0, min_net_rr=1.5,
                cooldown_minutes=45, max_notifications_per_hour=4, routine_simulated=False, risk_alerts=True)
LIMITS = dict(min_move_pct=(0.01, 20), min_move_sigma=(0, 10), max_move_sigma=(1, 50), max_shock_sigma=(1, 20),
              min_volume_ratio=(0, 20), min_quote_volume_24h=(0, 10_000_000_000), max_spread_bps=(0.1, 200),
              min_net_rr=(0.5, 10), cooldown_minutes=(1, 1440), max_notifications_per_hour=(1, 100))
INTEGERS = {'cooldown_minutes', 'max_notifications_per_hour', 'min_quote_volume_24h'}
BOOLEANS = {'selective', 'routine_simulated', 'risk_alerts'}
RENAMED = dict(max_signals_per_hour='max_notifications_per_hour')     # preliminary key of the first draft
EXPLAIN = dict(
    selective='Modo selectivo: solo se notifican las oportunidades que superan todas las comprobaciones; el resto queda en el dashboard.',
    min_move_pct='Movimiento mínimo a favor de la dirección de la señal en los últimos 15 min (%).',
    min_move_sigma='Cuántas veces debe superar ese movimiento la variación típica de 15 min del propio instrumento '
                   '(desviación de los rendimientos de 1 min de los 45 min anteriores × √15).',
    max_move_sigma='Por encima de este múltiplo el movimiento se considera extremo (riesgo de giro): se clasifica «conviene evitar».',
    max_shock_sigma='Caída (o subida, para cortos) contra la señal dentro de los últimos 30 min, en múltiplos de la variación típica. '
                    'Si la supera, un rebote tras un desplome no se presenta como oportunidad: «conviene evitar».',
    min_volume_ratio='Volumen medio de los últimos 15 min frente al de los 45 min anteriores (veces).',
    min_quote_volume_24h='Volumen negociado en 24 h (USDT) según MEXC; si no está disponible se indica y no se usa.',
    max_spread_bps='Spread máximo actual entre compra y venta (puntos básicos; 1 bps = 0,01 %).',
    min_net_rr='Potencial neto al objetivo ÷ riesgo neto al stop, ambos con comisiones taker de entrada y salida y spread actual.',
    cooldown_minutes='Tiempo mínimo entre avisos de la misma oportunidad (mercado, instrumento, dirección y política); '
                     'nunca menor que la tenencia máxima configurada. Persistente tras reinicios.',
    max_notifications_per_hour='Límite global de notificaciones de oportunidades y operaciones simuladas por hora (los avisos de riesgo tienen su propio límite).',
    routine_simulated='Notificar también entradas y salidas simuladas rutinarias (si está desactivado, solo quedan en el dashboard).',
    risk_alerts='Avisos importantes de riesgo: liquidación simulada, límite de pérdida diaria, datos atrasados con posiciones abiertas '
                'y movimiento brusco contra una posición simulada anunciada.')
SCORE_NOTE = ('Relevancia técnica 0–100 = 40 × min(1, σ / (2 × σ mínimo)) + 30 × min(1, volumen / (2 × volumen mínimo)) '
              '+ 30 × min(1, potencial/riesgo / (2 × mínimo)). Sirve para ordenar avisos; no es probabilidad ni rentabilidad esperada.')
COSTS_NOTE = 'Escenarios con comisión taker de entrada y salida y el spread actual; no incluyen financiación (funding) ni deslizamiento adicional.'


def settings(raw=None):
    out = dict(DEFAULTS)
    if raw is not None and not isinstance(raw, dict):
        raise ValueError('El filtro de relevancia debe ser un objeto')
    for k, v in (raw or {}).items():
        k = RENAMED.get(k, k)
        if k not in out:
            raise ValueError('Ajuste de relevancia desconocido: ' + k)
        if k in BOOLEANS:
            if not isinstance(v, bool):
                raise ValueError(k + ' debe ser verdadero o falso')
        else:
            low, high = LIMITS[k]
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or not low <= v <= high:
                raise ValueError(f'{k} debe estar entre {low} y {high}')
            if k in INTEGERS and int(v) != v:
                raise ValueError(k + ' debe ser entero')
            v = int(v) if k in INTEGERS else float(v)
        out[k] = v
    return out


def describe_settings(config):
    return [dict(key=k, value=config[k], default=DEFAULTS[k], text=EXPLAIN[k], limits=LIMITS.get(k)) for k in DEFAULTS]


def _closed(bars, now, keep):
    rows = sorted(bars or [], key=lambda b: int(b['open_time']))
    return [b for b in rows if int(b['open_time']) + 60000 <= now.timestamp() * 1000][-keep:]


def chart(bars, now, points=24, minutes=60):
    """Real closed 1-min closes of MEXC (no generated points). Timestamps keep gaps visible."""
    rows = _closed(bars, now, minutes)
    if len(rows) < 2:
        return None
    count = min(points, len(rows))
    indexes = sorted({round(i * (len(rows) - 1) / (count - 1)) for i in range(count)})
    return dict(points=[[int(rows[i]['open_time']) // 1000 + 60, str(rows[i]['close'])] for i in indexes],
                label=f'Cierres reales de 1 min de MEXC · últimos {minutes} min al generar el aviso', snapshot=True,
                source='MEXC velas cerradas de 1 min')


def _sign(alert):
    if alert.get('direction') == 'short' or alert.get('action') in ('open_short',):
        return -1
    return 1


def _check(out, cid, label, ok, value, limit, text):
    out['checks'].append(dict(id=cid, label=label, ok=ok, value=value, limit=limit, text=text))
    if ok is False:
        out['reasons'].append(text)


def _fmt(x, nd=2):
    return f'{x:.{nd}f}'


def move_stats(bars, now, sign=1):
    """15-min move, usual variation and adverse shock from 75 closed consecutive bars. None if not computable."""
    bars = _closed(bars, now, 75)
    if len(bars) < 60 or any(int(b['open_time']) - int(a['open_time']) != 60000 for a, b in zip(bars, bars[1:])):
        return None, 'Se necesitan 60 velas cerradas consecutivas de 1 min'
    if now.timestamp() * 1000 - (int(bars[-1]['open_time']) + 60000) > 180000:
        return None, 'Velas atrasadas (última cerrada hace más de 3 min)'
    closes = [D(str(b['close'])) for b in bars]
    if min(closes) <= 0:
        return None, 'Precio inválido en las velas'
    move = float((closes[-1] / closes[-16] - 1) * 100)
    reference = closes[:-15]                                   # baseline excludes the 15 minutes being assessed
    returns = [float(b / a - 1) for a, b in zip(reference, reference[1:])]
    typical = max(pstdev(returns) * math.sqrt(15) * 100, 0.01)
    window = closes[-31:]
    if sign > 0:   # long: drop from the 30-min high; short: rise from the 30-min low
        shock = float((max(window) - closes[-1]) / max(window) * 100)
    else:
        shock = float((closes[-1] - min(window)) / min(window) * 100)
    typical30 = typical * math.sqrt(2)
    volumes = [D(str(b.get('volume', 0) or 0)) for b in bars]
    base = volumes[:-15]
    baseline = sum(base) / len(base) if base else D(0)
    recent = sum(volumes[-15:]) / 15
    ratio = float(recent / baseline) if baseline > 0 else None
    return dict(move=move, aligned=move * sign, typical=typical, sigma=move * sign / typical, shock=shock,
                shock_sigma=shock / typical30, volume_ratio=ratio, last=closes[-1]), None


def evaluate(service, alert, now, config):
    """Relevance of an opportunity or of a simulated entry. Pure reading of bars, quote, rules and universe data."""
    market, symbol = alert['market'], alert['symbol']
    sign = _sign(alert)
    out = dict(version=VERSION, category='sin datos', passed=False, score=0, checks=[], reasons=[], selected_because=[],
               note='Relevancia técnica para decidir si se notifica; no es probabilidad de éxito ni rentabilidad esperada.',
               score_note=SCORE_NOTE, costs_note=COSTS_NOTE, model=model_info(alert))
    try:
        stats, problem = move_stats(service.collector.bars(market, symbol), now, sign)
        quote_at = alert.get('data_at')
        _check(out, 'data', 'Calidad y frescura de datos', problem is None, problem or 'velas y cotización vigentes', None,
               problem or 'Datos completos y recientes')
        if stats is None:
            return out
        engine = service.engines[market]
        rules = engine.rules[symbol]
        quote = engine.quotes.get(symbol) or {}
        bid, ask = D(str(quote['bid'])), D(str(quote['ask']))
        mid = (bid + ask) / 2
        spread_bps = float((ask - bid) / mid * 10000) if mid > 0 else None
        fee = D(str(rules.taker_fee))
        p, stop, take, qty = (D(str(alert[k])) for k in ('price', 'stop', 'take', 'quantity'))
        spread = max(D(0), ask - bid)
        reward = (take - p) * sign * qty - fee * qty * (p + take) - spread * qty
        loss = (p - stop) * sign * qty + fee * qty * (p + stop) + spread * qty
        rr = float(reward / loss) if loss > 0 else None
        notional = p * qty
        entry = (getattr(service, 'universe', None) and service.universe.entries.get(market, {}).get(symbol)) or {}
        vol24 = entry.get('volume24')
        out.update(move_15m_pct=round(stats['move'], 4), typical_15m_pct=round(stats['typical'], 4), move_sigma=round(stats['sigma'], 3),
                   shock_30m_pct=round(stats['shock'], 4), shock_sigma=round(stats['shock_sigma'], 3),
                   volume_ratio=None if stats['volume_ratio'] is None else round(stats['volume_ratio'], 3),
                   volume24_usdt=None if vol24 is None else round(float(vol24), 0), spread_bps=None if spread_bps is None else round(spread_bps, 3),
                   round_trip_cost_pct=round(float(2 * fee * 100) + (spread_bps or 0) / 100, 4),
                   target_net_usdt=str(reward.quantize(D('0.000001'))), stop_risk_usdt=str(loss.quantize(D('0.000001'))),
                   target_net_pct=round(float(reward / notional * 100), 4) if notional > 0 else None,
                   stop_risk_pct=round(float(loss / notional * 100), 4) if notional > 0 else None,
                   net_rr=None if rr is None else round(rr, 3))
        word = 'alcista' if sign > 0 else 'bajista'
        _check(out, 'move', 'Movimiento a favor (15 min)', stats['aligned'] >= config['min_move_pct'], _fmt(stats['aligned']) + ' %',
               f'≥ {config["min_move_pct"]} %', f'Movimiento {word} de {_fmt(stats["aligned"])} % en 15 min '
               + ('suficiente' if stats['aligned'] >= config['min_move_pct'] else f'inferior al mínimo de {config["min_move_pct"]} %'))
        _check(out, 'sigma', 'Frente a su variación habitual', stats['sigma'] >= config['min_move_sigma'], _fmt(stats['sigma']) + ' σ',
               f'≥ {config["min_move_sigma"]} σ', f'{_fmt(stats["sigma"])} veces su variación típica de 15 min ({_fmt(stats["typical"])} %)'
               + ('' if stats['sigma'] >= config['min_move_sigma'] else ': no destaca'))
        extreme = stats['sigma'] > config['max_move_sigma']
        shock = stats['shock_sigma'] > config['max_shock_sigma']
        _check(out, 'extreme', 'Movimiento no extremo', not extreme, _fmt(stats['sigma']) + ' σ', f'≤ {config["max_move_sigma"]} σ',
               'Movimiento extremo: riesgo alto de giro brusco; conviene evitar' if extreme else 'Movimiento dentro de rangos razonables')
        against = 'caída' if sign > 0 else 'subida'
        _check(out, 'shock', f'Sin {against} brusca reciente en contra', not shock, _fmt(stats['shock']) + ' %',
               f'≤ {config["max_shock_sigma"]} σ (30 min)',
               (f'{against.capitalize()} de {_fmt(stats["shock"])} % en 30 min ({_fmt(stats["shock_sigma"])} σ) contra la señal: '
                'un rebote tras un desplome no se trata como oportunidad; conviene evitar') if shock
               else f'Sin {against} brusca en contra en 30 min')
        ratio = stats['volume_ratio']
        vol_ok = config['min_volume_ratio'] <= 0 or (ratio is not None and ratio >= config['min_volume_ratio'])
        _check(out, 'volume', 'Volumen frente al habitual', vol_ok, '—' if ratio is None else _fmt(ratio) + '×', f'≥ {config["min_volume_ratio"]}×',
               ('Volumen sin datos' if ratio is None else f'Volumen {_fmt(ratio)} veces el de los 45 min anteriores')
               + ('' if vol_ok else ': insuficiente para confirmar el movimiento'))
        if vol24 is None:
            _check(out, 'liquidity', 'Liquidez 24 h', None, 'no disponible', f'≥ {config["min_quote_volume_24h"]:,} USDT',
                   'Volumen de 24 h no disponible en este ciclo (no se usa)')
        else:
            liq_ok = float(vol24) >= config['min_quote_volume_24h']
            _check(out, 'liquidity', 'Liquidez 24 h', liq_ok, f'{float(vol24):,.0f} USDT', f'≥ {config["min_quote_volume_24h"]:,} USDT',
                   f'Volumen de 24 h {float(vol24):,.0f} USDT' + ('' if liq_ok else ': liquidez insuficiente'))
        spread_ok = spread_bps is not None and spread_bps <= config['max_spread_bps']
        _check(out, 'spread', 'Spread y costos', spread_ok, '—' if spread_bps is None else _fmt(spread_bps) + ' bps', f'≤ {config["max_spread_bps"]} bps',
               (f'Spread {_fmt(spread_bps or 0)} bps; costo de ida y vuelta ≈ {_fmt(out["round_trip_cost_pct"], 3)} %')
               + ('' if spread_ok else ': demasiado caro'))
        rr_ok = reward > 0 and rr is not None and rr >= config['min_net_rr']
        _check(out, 'rr', 'Potencial neto frente a riesgo', rr_ok, '—' if rr is None else _fmt(rr) + '×', f'≥ {config["min_net_rr"]}×',
               f'Objetivo: {out["target_net_usdt"]} USDT netos; stop: −{out["stop_risk_usdt"]} USDT'
               + ('' if rr_ok else ' (relación insuficiente)'))
        _check(out, 'strategy', 'Dirección y condiciones de la estrategia', True, alert.get('policy', {}).get('id') if isinstance(alert.get('policy'), dict) else alert.get('policy'),
               None, (alert.get('reasons') or ['Condiciones de la política cumplidas'])[0])
        failed = {c['id'] for c in out['checks'] if c['ok'] is False}
        out['category'] = 'evitar' if failed & {'extreme', 'shock', 'spread', 'liquidity'} else 'destacada' if not failed else 'normal'
        out['passed'] = out['category'] == 'destacada'
        out['selected_because'] = [c['text'] for c in out['checks'] if c['ok']]
        sigma_part = 40 * min(1, max(0, stats['sigma']) / (2 * config['min_move_sigma'])) if config['min_move_sigma'] > 0 else 40
        vol_part = 30 * min(1, (ratio or 0) / (2 * config['min_volume_ratio'])) if config['min_volume_ratio'] > 0 else 30
        rr_part = 30 * min(1, max(0, rr or 0) / (2 * config['min_net_rr']))
        out['score'] = round(sigma_part + vol_part + rr_part, 1)
    except (KeyError, TypeError, ValueError, InvalidOperation, ZeroDivisionError, OverflowError, AttributeError):
        out['checks'].append(dict(id='data', label='Calidad y frescura de datos', ok=False, value=None, limit=None,
                                  text='Faltan datos válidos para calcular costos, movimiento o volumen'))
        out['reasons'].append('Faltan datos válidos para calcular costos, movimiento o volumen')
        out['category'], out['passed'] = 'sin datos', False
    return out


def model_info(alert):
    probs = alert.get('probabilities')
    values = probs.get('values') if isinstance(probs, dict) else None
    if not values:
        return dict(available=False, note='La política activa no produce probabilidades: no se muestra ninguna estimación.',
                    expectation='No calculable sin un modelo de probabilidades.')
    target = 'short_net' if _sign(alert) < 0 else 'long_net'
    thresholds = (probs.get('thresholds') or {}) if isinstance(probs, dict) else {}
    return dict(available=True, target=target, probability=values.get(target), threshold=thresholds.get(target),
                note='Probabilidad calibrada del modelo candidato (no validado) de que el rendimiento a 15 min supere los costos estimados (0,12 %).',
                expectation='No calculable: el modelo estima superar costos a 15 min, no la probabilidad de tocar el objetivo antes que el stop.')


# ---- human texts -------------------------------------------------------------------------------------------

def base_name(alert):
    symbol = str(alert.get('symbol') or '')
    for suffix in ('_USDT', 'USDT', '_USDC'):
        if symbol.endswith(suffix):
            return symbol[: -len(suffix)] or symbol
    return symbol


def _pct(x):
    return ('+' if x > 0 else '') + f'{x:.2f}'.replace('-', '−') + ' %'


def headline(alert):
    """Short, natural Spanish title and body built from the alert's own numbers. Never 'buy now' nor certainty."""
    kind, name, r = alert.get('kind'), base_name(alert), alert.get('relevance') or {}
    sign = _sign(alert)
    market = 'futuros' if alert.get('market') == 'futures' else 'spot'
    test = '[PRUEBA] ' if alert.get('test') else ''
    if kind == 'opportunity':
        word = 'alcista' if sign > 0 else 'bajista'
        title = f'{test}{name}: movimiento {word} destacado'
        parts = [f'{name} ({market}) está mostrando un movimiento {word} destacado']
        if 'move_15m_pct' in r:
            parts[0] += f': {_pct(r["move_15m_pct"])} en 15 min, {r["move_sigma"]:.1f} veces su variación habitual'
        if r.get('volume_ratio'):
            parts.append(f'con un volumen {r["volume_ratio"]:.1f} veces el normal')
        side = 'abrir un largo' if alert.get('action') == 'open_long' else 'abrir un corto' if alert.get('action') == 'open_short' else 'comprar'
        body = ', '.join(parts) + f'. Según su estrategia, el bot ve condiciones favorables para {side}; todavía no ha ejecutado nada.'
        return title, body
    if kind == 'sim_entry':
        side = 'un largo' if alert.get('action') in ('open_long', 'buy') else 'un corto'
        title = f'{test}La simulación abrió {side} en {name}'
        body = (f'El bot abrió {side} simulado en {name} ({market}) por {alert.get("notional_usdt")} USDT a {alert.get("price")}. '
                f'Stop {alert.get("stop") or "—"} · objetivo {alert.get("take") or "—"}. No es dinero real.')
        return title, body
    if kind == 'sim_exit':
        pnl = alert.get('realized_pnl_usdt')
        title = f'{test}La simulación cerró {name}'
        body = f'{alert.get("exit_text") or "Salida simulada"} en {name} ({market}) a {alert.get("price")}.'
        if pnl is not None:
            body += f' Resultado simulado: {pnl} USDT.'
        return title, body
    if kind == 'risk':
        return test + (alert.get('title') or 'Aviso de riesgo'), alert.get('text') or ''
    return alert.get('title') or 'Alertas Paper', alert.get('text') or ''


def importance(alert):
    """'riesgo' | 'oportunidad' | 'ejecución' | 'sistema' (separate channels in the app)."""
    kind = alert.get('kind')
    if kind == 'risk' or (kind == 'sim_exit' and alert.get('exit_reason') == 'liquidation'):
        return 'riesgo'
    if kind == 'opportunity':
        return 'oportunidad'
    if kind in ('sim_entry', 'sim_exit'):
        return 'ejecución'
    return 'sistema'
