"""Cálculos heredados sin efectos secundarios ni persistencia."""
import math
import copy
COSTO_TRANSACCION=0.0005
TOLERANCIA_ACCIONES=0.0001

def obtener_acciones(estado, ticker):
    return float(estado['posiciones'].get(ticker, 0.0))

def calcular_orden(estado, ticker, acciones_objetivo):
    acciones_actuales = obtener_acciones(estado, ticker)
    diferencia = acciones_objetivo - acciones_actuales
    if abs(diferencia) < TOLERANCIA_ACCIONES:
        accion = 'MANTENER'
        cantidad = 0.0
    elif diferencia > 0:
        accion = 'COMPRAR'
        cantidad = diferencia
    else:
        accion = 'VENDER'
        cantidad = abs(diferencia)
    return {'accion': accion, 'cantidad': float(cantidad), 'acciones_actuales': float(acciones_actuales), 'acciones_objetivo': float(acciones_objetivo)}

def simular_ajuste(estado, ticker, precio, acciones_objetivo, fecha):
    estado = copy.deepcopy(estado)
    orden = calcular_orden(estado, ticker, acciones_objetivo)
    accion = orden['accion']
    cantidad = orden['cantidad']
    acciones_actuales = orden['acciones_actuales']
    cash = float(estado['cash'])
    costo = 0.0
    if accion == 'MANTENER':
        return (estado, {**orden, 'precio': precio, 'costo': 0.0, 'cash_final': cash, 'acciones_finales': acciones_actuales})
    if accion == 'COMPRAR':
        maximo_comprable = cash / (precio * (1 + COSTO_TRANSACCION))
        cantidad = min(cantidad, maximo_comprable)
        cantidad = math.floor(cantidad * 10000) / 10000
        valor = cantidad * precio
        costo = valor * COSTO_TRANSACCION
        cash -= valor + costo
        acciones_finales = acciones_actuales + cantidad
    else:
        cantidad = min(cantidad, acciones_actuales)
        cantidad = round(cantidad, 4)
        valor = cantidad * precio
        costo = valor * COSTO_TRANSACCION
        cash += valor - costo
        acciones_finales = acciones_actuales - cantidad
    if abs(acciones_finales) < 0.0001:
        acciones_finales = 0.0
    if abs(cash) < 0.01:
        cash = 0.0
    estado['cash'] = round(cash, 8)
    estado['posiciones'][ticker] = round(acciones_finales, 4)
    estado['ultima_actualizacion'] = str(fecha)
    return (estado, {'accion': accion, 'cantidad': cantidad, 'precio': precio, 'costo': costo, 'cash_final': cash, 'acciones_finales': acciones_finales, 'acciones_objetivo': acciones_objetivo})
