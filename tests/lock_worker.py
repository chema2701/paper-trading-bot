"""Auxiliar sintético: contabilidad local, sin main, mercados ni red."""
import csv
import json
import os
import queue
import sys
import threading
from pathlib import Path

work, sandbox, datos = map(lambda x: Path(x).resolve(), sys.argv[1:4])
modo = sys.argv[4]
sys.path[:0] = [str(work), str(work / "tests")]
from test_isolation import instalar_aislamiento
instalar_aislamiento(work, sandbox)
from execution.accounting_lock import contexto_datos, BloqueoOcupadoError
from execution.state_store import cargar_estado_estricto, guardar_estado_atomico


def inicial():
    return {"cash": 1000, "posiciones": {}, "ultima_actualizacion": None,
            "ultima_semana_rebalanceada": None, "ultima_exposicion_objetivo": None,
            "orden_pendiente": None, "ultima_fecha_rendimiento_cash": None}


def emitir(evento, **extra):
    print(json.dumps(dict(event=evento, **extra)), flush=True)


def esperar(comando):
    mensajes = queue.Queue()
    threading.Thread(target=lambda: mensajes.put(sys.stdin.readline().strip()), daemon=True).start()
    recibido = mensajes.get(timeout=15)
    if recibido != comando:
        raise RuntimeError(f"Se esperaba {comando}, recibido {recibido!r}")


if modo in {"hold", "abrupt"}:
    with contexto_datos(datos, timeout=3):
        emitir("acquired")
        esperar("EXIT" if modo == "abrupt" else "RELEASE")
        if modo == "abrupt":
            os._exit(17)  # Solo este auxiliar; sin finally ni liberación explícita.
    emitir("released")
elif modo == "increment":
    emitir("ready")
    esperar("GO")
    for numero in range(20):
        with contexto_datos(datos, timeout=5):
            ruta = datos / "paper_portfolio.json"
            estado = cargar_estado_estricto(ruta, inicial)
            anterior = estado["cash"]
            estado["cash"] += 1
            guardar_estado_atomico(ruta, estado)
            with (datos / "updates.csv").open("a", newline="", encoding="utf-8") as archivo:
                csv.writer(archivo).writerow([os.getpid(), numero, anterior, estado["cash"]])
    emitir("done", updates=20)
elif modo == "probe":
    try:
        with contexto_datos(datos, timeout=0.15):
            emitir("acquired")
    except BloqueoOcupadoError:
        emitir("busy")
elif modo == "backfill":
    # Componente real con dependencias simuladas; sin CSV existente retorna 0.
    import types
    from unittest.mock import patch
    pd = types.ModuleType("pandas")
    market = types.ModuleType("data.market_data")
    market.obtener_datos = lambda *a, **k: (_ for _ in ()).throw(AssertionError("Sin mercado"))
    with patch.dict(sys.modules, {"pandas": pd, "data.market_data": market}):
        from monitoring import equity_tracker as equity
    equity.LOGS_DIR = datos
    equity.HISTORIAL_PATH = datos / "equity_history.csv"
    equity.TRADES_PATH = datos / "paper_trades.csv"
    equity.CASH_INTEREST_PATH = datos / "cash_interest.csv"
    equity.contexto_datos = lambda directorio: contexto_datos(directorio, timeout=0.15)
    try:
        with contexto_datos(datos, timeout=0.15):
            from execution.ledger import Libro
            if not (datos / "paper_accounting.sqlite3").exists(): Libro(datos).inicializar(1000)
            emitir("backfill", rows=equity.rellenar_equity_faltante("SYNTH"))
    except BloqueoOcupadoError:
        emitir("busy")
elif modo == "transaction":
    from execution import ledger
    request = json.loads((datos / "worker_request.json").read_text(encoding="utf-8"))
    def fault(name):
        if name == request.get("fault"):
            emitir("fault", point=name)
            esperar("EXIT")
            os._exit(17)
    ledger._punto = fault
    emitir("ready")
    esperar("GO")
    try:
        with contexto_datos(datos):
            libro = ledger.Libro(datos)
            action = request["action"]
            if action == "confirm":
                result = libro.confirmar_orden(request["id"], request.get("price", 100), "2026-10-19T10:00:00-04:00", expected=request.get("expected"))
            elif action == "interest": result = libro.acreditar_dias(request["rows"], request.get("batch"))
            elif action == "inspect":
                libro.asegurar_proyecciones(); result = None
            elif action == "import":
                from execution.legacy_import import importar_heredado
                result = importar_heredado(request["source"], datos)
            else: raise ValueError("Acción de prueba no autorizada")
            emitir("done", result=result, info=libro.inspeccionar())
    except ledger.ConflictoIdentidadError as error:
        emitir("conflict", message=str(error))
else:
    raise RuntimeError("Modo no autorizado")
