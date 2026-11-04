"""Transición explícita. Lee el origen sin escribirlo y conserva sus bytes en SQLite."""
import hashlib
import json
from pathlib import Path

from execution.accounting_lock import contexto_datos
from execution.state_store import _decodificar, _timestamp, _ticker
from execution.ledger import (Libro, FILES, TRADE_FIELDS, INTEREST_FIELDS, EQUITY_FIELDS,
    leer_csv, _validar_equity, _rate_request, _numero, ImportacionAmbiguaError)


def importar_heredado(origen, destino, capital_inicial=10000):
    origen, destino = Path(origen).resolve(), Path(destino).resolve()
    if origen == destino or origen in destino.parents:
        raise ValueError("El destino debe ser independiente del origen conservado")
    with contexto_datos(destino):
        files = {n: (origen/n).read_bytes() for n in FILES if (origen/n).exists()}
        if FILES[0] not in files: raise ImportacionAmbiguaError("Falta el estado heredado")
        state = _decodificar(files[FILES[0]], origen/FILES[0])
        trades = leer_csv(files.get(FILES[1]), TRADE_FIELDS)
        raw_interest = leer_csv(files.get(FILES[2]), INTEREST_FIELDS)
        equity = leer_csv(files.get(FILES[3]), EQUITY_FIELDS); _validar_equity(equity)
        interest = []
        for row in raw_interest:
            converted = dict(row)
            for k in INTEREST_FIELDS[2:]: converted[k] = float(row[k]); _numero(converted[k], k)
            _rate_request(converted, compatibilidad_heredada=True)
            if abs(converted["cash_anterior"]*converted["tasa_diaria"]-converted["interes"]) > 1e-12:
                raise ImportacionAmbiguaError("Fórmula de interés heredada incompatible")
            if abs(converted["cash_anterior"]+converted["interes"]-converted["cash_final"]) > 1e-10:
                raise ImportacionAmbiguaError("Interés heredado desalineado")
            interest.append(converted)
        _conciliar(state, trades, interest, capital_inicial)
        pending = state["orden_pendiente"]
        if pending is not None:
            if state["ultima_semana_rebalanceada"] is not None and pending["semana"] <= state["ultima_semana_rebalanceada"]:
                raise ImportacionAmbiguaError("Pendiente de semana ya marcada: ejecución parcial posible")
            if any(t["fecha"][:10] >= pending["creada_en"][:10] for t in trades):
                raise ImportacionAmbiguaError("Trade posterior a creación de pendiente sin vínculo verificable")
        # Los snapshots no son fuente para reconstruir saldos ni se corrigen.
        temporal_diffs = []
        by_date = {r["fecha"]: r for r in interest}
        for row in equity:
            if row["fecha"] in by_date and abs(float(row["cash"])-by_date[row["fecha"]]["cash_final"]) > 1e-8:
                temporal_diffs.append(row["fecha"])
        fingerprint = hashlib.sha256(json.dumps({"files": {n: hashlib.sha256(b).hexdigest() for n,b in sorted(files.items())},
            "capital_inicial": float(capital_inicial), "format": 1}, sort_keys=True).encode()).hexdigest()
        # Barrido final: no se acepta una captura que cambió o apareció/desapareció.
        reread = {n: (origen/n).read_bytes() for n in FILES if (origen/n).exists()}
        if reread != files: raise ImportacionAmbiguaError("El origen cambió durante la importación")
        receipt = dict(origin=str(origen), legacy_trade_rows=len(trades), legacy_interest_rows=len(interest),
            legacy_equity_rows=len(equity), snapshots_con_diferencia_temporal=temporal_diffs,
            legacy_controls_unlinked=True, note="No se infieren órdenes/semanas para trades históricos ni se reparan snapshots.")
        return Libro(destino)._crear(state, files, fingerprint, receipt, interest, equity)


def _conciliar(state, trades, interest, capital):
    _numero(capital, "capital_inicial")
    for rows, name in ((trades,"trades"),(interest,"intereses")):
        if [r["fecha"] for r in rows] != sorted(r["fecha"] for r in rows): raise ImportacionAmbiguaError(f"{name} desordenados")
        keys = [json.dumps(r,sort_keys=True) if name=="trades" else r["fecha"] for r in rows]
        if len(set(keys)) != len(keys): raise ImportacionAmbiguaError(f"{name} duplicados")
    if state["ultima_fecha_rendimiento_cash"] != (interest[-1]["fecha"] if interest else None):
        raise ImportacionAmbiguaError("Control de intereses no verificable")
    cash = float(capital); positions = {}; ti = ii = 0
    while ti < len(trades) or ii < len(interest):
        t = trades[ti] if ti<len(trades) else None
        r = interest[ii] if ii<len(interest) else None
        t_after = _trade_after(t, cash, positions) if t else None
        t_ok = t_after is not None
        i_ok = r is not None and abs(r["cash_anterior"]-cash) <= 5.1e-9
        if t_ok == i_ok:
            raise ImportacionAmbiguaError("Secuencia de cash ambigua/inconciliable; no se inventa el orden entre trade e interés")
        if t_ok:
            cash, positions = t_after; ti += 1
        else:
            cash = r["cash_final"]; ii += 1
    if abs(round(cash,8)-float(state["cash"])) > 5.1e-9:
        raise ImportacionAmbiguaError("Saldo final JSON no concilia con movimientos")
    symbols = set(positions) | set(state["posiciones"])
    if any(abs(positions.get(s,0)-state["posiciones"].get(s,0))>1e-8 for s in symbols):
        raise ImportacionAmbiguaError("Posiciones no concilian")


def _trade_after(row, cash, positions):
    _timestamp(row["fecha"], "trade.fecha")
    _ticker(row["ticker"], "trade.ticker")
    qty, price, fee, end_cash, end_shares = (float(row[k]) for k in ("cantidad","precio","costo","cash_final","acciones_finales"))
    for name, value in zip(("cantidad","precio","costo","cash_final","acciones_finales"),(qty,price,fee,end_cash,end_shares)):
        _numero(value,name,positivo=(name=="precio"))
    if abs(qty*price*.0005-fee)>1e-10: raise ImportacionAmbiguaError("Comisión heredada incompatible")
    previous = positions.get(row["ticker"],0)
    if row["accion"]=="COMPRAR": result_cash=cash-qty*price-fee; shares=previous+qty
    elif row["accion"]=="VENDER": result_cash=cash+qty*price-fee; shares=previous-qty
    else: raise ImportacionAmbiguaError("Acción desconocida")
    if abs(result_cash)<.01: result_cash=0.0
    if abs(shares)<.0001: shares=0.0
    if result_cash < 0 or shares < 0 or abs(round(result_cash,8)-end_cash)>1e-8 or abs(round(shares,4)-end_shares)>1e-8:
        return None
    final = dict(positions); final[row["ticker"]]=end_shares
    return end_cash, final
