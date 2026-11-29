"""Exclusión real entre procesos/hilos y guardas de integración, sin trading."""
import ast
import csv
import importlib
import json
import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import test_isolation
from execution import accounting_lock as lock, state_store as store


def inicial():
    return {"cash": 1000, "posiciones": {}, "ultima_actualizacion": None,
            "ultima_semana_rebalanceada": None, "ultima_exposicion_objetivo": None,
            "orden_pendiente": None, "ultima_fecha_rendimiento_cash": None}


class Worker:
    def __init__(self, datos, modo):
        work, sandbox = test_isolation.WORKTREE, test_isolation.SANDBOX
        args = [sys.executable, "-I", "-B", str(work / "tests/lock_worker.py"),
                str(work), str(sandbox), str(datos), modo]
        env = {"SystemRoot": os.environ.get("SystemRoot", ""), "TEMP": str(sandbox),
               "TMP": str(sandbox), "PYTHONUTF8": "1"}
        self.process = subprocess.Popen(args, executable=sys.executable, cwd=sandbox, env=env,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE, text=True, encoding="utf-8")
        self.events = queue.Queue()
        self.errors = []
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.error_reader = threading.Thread(target=lambda: self.errors.append(self.process.stderr.read()), daemon=True)
        self.reader.start(); self.error_reader.start()

    def _read(self):
        for line in self.process.stdout:
            self.events.put(json.loads(line))
        self.events.put({"event": "EOF"})

    def event(self, expected):
        event = self.events.get(timeout=10)
        if event["event"] != expected:
            self.process.wait(timeout=5)
            self.error_reader.join(timeout=2)
            raise AssertionError(f"Esperado {expected}: {event}; {''.join(self.errors)}")
        return event

    def send(self, command):
        self.process.stdin.write(command + "\n"); self.process.stdin.flush()

    def finish(self, code=0):
        actual = self.process.wait(timeout=10)
        self.reader.join(timeout=2); self.error_reader.join(timeout=2)
        if actual != code:
            raise AssertionError(f"Auxiliar salió {actual}: {''.join(self.errors)}")

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()  # Solo el auxiliar que acabamos de crear.
            self.process.wait(timeout=5)
        self.reader.join(timeout=2); self.error_reader.join(timeout=2)
        for stream in (self.process.stdin, self.process.stdout, self.process.stderr):
            stream.close()


class BloqueoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "datos"
        self.path = self.root / "paper_portfolio.json"

    def worker(self, modo, datos=None):
        worker = Worker(datos or self.root, modo)
        self.addCleanup(worker.close)
        return worker

    def load(self):
        return store.cargar_estado_estricto(self.path, inicial)

    def test_exclusion_real_entre_procesos_y_archivo_persistente(self):
        holder = self.worker("hold"); holder.event("acquired")
        probe = self.worker("probe"); probe.event("busy"); probe.finish()
        holder.send("RELEASE"); holder.event("released"); holder.finish()
        self.assertTrue((self.root / lock.NOMBRE_BLOQUEO).exists())
        again = self.worker("probe"); again.event("acquired"); again.finish()

    def test_dos_escritores_sin_perdidas_ni_duplicados_en_40_actualizaciones(self):
        with lock.contexto_datos(self.root): self.load()
        workers = [self.worker("increment"), self.worker("increment")]
        for worker in workers: worker.event("ready")
        for worker in workers: worker.send("GO")
        for worker in workers:
            self.assertEqual(worker.event("done")["updates"], 20); worker.finish()
        with lock.contexto_datos(self.root): self.assertEqual(self.load()["cash"], 1040)
        with (self.root / "updates.csv").open(newline="", encoding="utf-8") as archivo:
            rows = list(csv.reader(archivo))
        self.assertEqual(len(rows), 40)
        self.assertEqual(len({(r[0], r[1]) for r in rows}), 40)
        self.assertEqual([int(r[2]) for r in rows], list(range(1000, 1040)))
        self.assertEqual([int(r[3]) for r in rows], list(range(1001, 1041)))

    def test_liberacion_tras_excepcion(self):
        with self.assertRaisesRegex(RuntimeError, "sintético"):
            with lock.contexto_datos(self.root): raise RuntimeError("sintético")
        probe = self.worker("probe"); probe.event("acquired"); probe.finish()

    def test_liberacion_tras_salida_abrupta_sin_finally(self):
        worker = self.worker("abrupt"); worker.event("acquired"); worker.send("EXIT"); worker.finish(17)
        probe = self.worker("probe"); probe.event("acquired"); probe.finish()

    def test_liberacion_tras_terminacion_forzada_del_auxiliar(self):
        worker = self.worker("hold"); worker.event("acquired")
        worker.process.terminate(); worker.process.wait(timeout=5)
        probe = self.worker("probe"); probe.event("acquired"); probe.finish()

    def test_ocupado_tiene_plazo_acotado_y_no_inicia_una_lectura(self):
        holder = self.worker("hold"); holder.event("acquired")
        inicio = time.monotonic()
        with self.assertRaises(lock.BloqueoOcupadoError):
            with lock.contexto_datos(self.root, timeout=0.1): self.fail("No debe entrar")
        self.assertLess(time.monotonic() - inicio, 2)
        self.assertFalse(self.path.exists())
        holder.send("RELEASE"); holder.event("released"); holder.finish()

    def test_anidamiento_alias_y_datos_obsoletos(self):
        with lock.contexto_datos(self.root, timeout=0) as outer:
            estado = self.load()
            alias = self.root / ".." / self.root.name
            with lock.contexto_datos(alias, timeout=0) as inner:
                self.assertIs(outer, inner)
                estado["cash"] += 1
                store.guardar_estado_atomico(self.path, estado)
            probe = self.worker("probe"); probe.event("busy"); probe.finish()
        with lock.contexto_datos(self.root):
            with self.assertRaises(lock.ContextoContableError): store.guardar_estado_atomico(self.path, estado)
            actual = self.load()
            copia = dict(actual)
            with self.assertRaises(lock.ContextoContableError): store.guardar_estado_atomico(self.path, copia)
            mas_reciente = self.load()
            with self.assertRaises(lock.ContextoContableError): store.guardar_estado_atomico(self.path, actual)
            store.guardar_estado_atomico(self.path, mas_reciente)

    @unittest.skipUnless(os.name == "nt", "Identidad de ruta Windows")
    def test_alias_de_mayusculas_comparte_identidad(self):
        with lock.contexto_datos(self.root):
            probe = self.worker("probe", Path(str(self.root).upper()))
            probe.event("busy"); probe.finish()

    def test_hilos_distintos_no_comparten_sesion_y_no_pierden_actualizaciones(self):
        errores = queue.Queue(); iniciar = threading.Event()
        def incrementar():
            try:
                if not iniciar.wait(timeout=5): raise RuntimeError("Faltó señal")
                for _ in range(10):
                    with lock.contexto_datos(self.root, timeout=3):
                        estado = self.load(); estado["cash"] += 1
                        store.guardar_estado_atomico(self.path, estado)
            except BaseException as error: errores.put(error)
        hilos = [threading.Thread(target=incrementar) for _ in range(2)]
        for hilo in hilos: hilo.start()
        iniciar.set()
        for hilo in hilos:
            hilo.join(timeout=10); self.assertFalse(hilo.is_alive())
        if not errores.empty(): raise errores.get()
        with lock.contexto_datos(self.root): self.assertEqual(self.load()["cash"], 1020)

    def test_otro_hilo_no_hereda_propiedad_y_timeout_local(self):
        resultados = queue.Queue(); listo = threading.Event()
        def otro():
            listo.set()
            try:
                with self.assertRaises(lock.ContextoContableError): lock.exigir_ciclo(self.root)
                with self.assertRaises(lock.ContextoContableError): store.guardar_estado_atomico(self.path, estado)
                with self.assertRaises(lock.BloqueoOcupadoError):
                    with lock.contexto_datos(self.root, timeout=0.1): pass
                resultados.put(None)
            except BaseException as error: resultados.put(error)
        with lock.contexto_datos(self.root):
            estado = self.load()
            hilo = threading.Thread(target=otro); hilo.start(); self.assertTrue(listo.wait(2))
            hilo.join(timeout=3); self.assertFalse(hilo.is_alive())
            error = resultados.get(timeout=1)
            if error: raise error

    def test_independencia_de_directorios(self):
        with lock.contexto_datos(self.root):
            otra = Path(self.tmp.name) / "otros"
            probe = self.worker("probe", otra); probe.event("acquired"); probe.finish()

    def test_backfill_otro_proceso_usa_el_mismo_bloqueo(self):
        with lock.contexto_datos(self.root):
            worker = self.worker("backfill"); worker.event("busy"); worker.finish()
        worker = self.worker("backfill")
        self.assertEqual(worker.event("backfill")["rows"], 0); worker.finish()

    def test_timeout_invalido_y_archivo_sin_propietario(self):
        for valor in [None, True, -1, 61, 10**400, float("nan"), float("inf")]:
            with self.subTest(timeout=valor), self.assertRaises(ValueError):
                with lock.contexto_datos(self.root, timeout=valor): pass
        self.root.mkdir()
        (self.root / lock.NOMBRE_BLOQUEO).write_text("archivo persistente", encoding="utf-8")
        with lock.contexto_datos(self.root, timeout=0): self.load()

    def test_estado_sin_contexto_rechazado_antes_de_crear_archivos(self):
        with self.assertRaises(lock.ContextoContableError): self.load()
        with self.assertRaises(lock.ContextoContableError): store.guardar_estado_atomico(self.path, inicial())
        self.assertFalse(self.root.exists())

    def test_contexto_sin_estado_no_acepta_none_y_fallo_del_kernel_libera_recursos(self):
        import errno
        with lock.contexto_datos(self.root):
            with self.assertRaises(lock.ContextoContableError): lock.exigir_estado(self.path, None)
        with patch.object(lock, "_bloquear", side_effect=OSError(errno.EINVAL, "fallo simulado")):
            with self.assertRaises(OSError):
                with lock.contexto_datos(self.root): self.fail("No debe entrar")
        with lock.contexto_datos(self.root, timeout=0): self.load()

    def test_aislamiento_rechaza_otros_procesos_y_escrituras_fuera_del_sandbox(self):
        env = {"SystemRoot": os.environ.get("SystemRoot", ""), "TEMP": str(test_isolation.SANDBOX),
               "TMP": str(test_isolation.SANDBOX), "PYTHONUTF8": "1"}
        with self.assertRaises(PermissionError):
            subprocess.Popen([sys.executable, "-I", "-B", "-c", "pass"],
                             executable=sys.executable, cwd=test_isolation.SANDBOX, env=env)
        fuera = test_isolation.SANDBOX.parent / ("no-crear-" + Path(self.tmp.name).name)
        with self.assertRaises(PermissionError): fuera.write_text("prohibido", encoding="utf-8")
        self.assertFalse(fuera.exists())


class TimestampFalso:
    def __init__(self, value): self.value = datetime.fromisoformat(str(value))
    @classmethod
    def now(cls, **kwargs): return cls("2026-10-19T09:30:00-04:00")
    def date(self): return self.value.date()
    def isoformat(self): return self.value.isoformat()
    def __str__(self): return str(self.value)


class IntegracionC5Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        pd = types.ModuleType("pandas"); pd.Timestamp = TimestampFalso
        mercado = types.ModuleType("data.market_data")
        def prohibido(*a, **k): raise AssertionError("Sin mercado")
        for nombre in ["obtener_tasa_tbill", "obtener_tasas_tbill_desde", "obtener_datos"]: setattr(mercado, nombre, prohibido)
        with patch.dict(sys.modules, {"pandas": pd, "data.market_data": mercado}):
            cls.engine = importlib.import_module("execution.paper_engine")
            cls.orders = importlib.import_module("execution.order_manager")
            cls.equity = importlib.import_module("monitoring.equity_tracker")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "datos"; self.path = self.root / "paper_portfolio.json"
        for module in (self.engine, self.equity):
            ajustes = {"LOGS_DIR": self.root, "TRADES_PATH": self.root / "paper_trades.csv",
                       "CASH_INTEREST_PATH": self.root / "cash_interest.csv"}
            ajustes["ESTADO_PATH" if module is self.engine else "HISTORIAL_PATH"] = (
                self.path if module is self.engine else self.root / "equity_history.csv")
            p = patch.multiple(module, **ajustes); p.start(); self.addCleanup(p.stop)
        from execution.ledger import Libro
        with self.engine.ciclo_contable(): Libro(self.root).inicializar(10000)

    def test_mutadores_de_estado_rechazan_contexto_ausente_y_estado_obsoleto(self):
        with self.engine.ciclo_contable(): estado = self.engine.cargar_estado()
        llamadas = [lambda: self.engine.guardar_estado(estado), lambda: self.engine.aplicar_rendimiento_cash(estado),
                    lambda: self.engine.ejecutar_orden_paper(estado, "SPY", 100, 1, "2026-10-19"),
                    lambda: self.engine.marcar_semana_procesada(estado, "2026-10-16", 1, "2026-10-19"),
                    lambda: self.orders.crear_orden_pendiente(estado, "SPY", "2026-10-16", "2026-10-16", 1),
                    lambda: self.orders.eliminar_orden_pendiente(estado)]
        antes = self.path.read_bytes()
        for llamada in llamadas:
            with self.assertRaises(lock.ContextoContableError): llamada()
        with self.engine.ciclo_contable():
            self.engine.cargar_estado()
            for llamada in llamadas:
                with self.assertRaises(lock.ContextoContableError): llamada()
        self.assertEqual(self.path.read_bytes(), antes)

    def test_registros_csv_y_preparacion_requieren_contexto_y_lectura(self):
        interes = lambda: self.engine.registrar_interes_cash("2026-10-19", "2026-10-16", 4, .0001, 1000, .1, 1000.1)
        trade = lambda: self.engine.registrar_trade("2026-10-19", "SPY", "COMPRAR", 1, 100, .05, 900, 1)
        for llamada in [self.engine.preparar_logs, self.engine.cargar_estado, interes, trade]:
            with self.assertRaises(lock.ContextoContableError): llamada()
        with self.engine.ciclo_contable():
            for llamada in [interes, trade]:
                with self.assertRaises(lock.ContextoContableError): llamada()
        self.assertFalse((self.root / "paper_trades.csv").exists())
        self.assertFalse((self.root / "cash_interest.csv").exists())

    def test_ordenes_y_snapshot_sinteticos_dentro_del_ciclo(self):
        with self.engine.ciclo_contable():
            estado = self.engine.cargar_estado()
            self.orders.crear_orden_pendiente(estado, "SYNTH", "2026-10-16", "2026-10-16", 0.5)
            self.assertIsNotNone(estado["orden_pendiente"])
            self.orders.eliminar_orden_pendiente(estado)
            cartera = self.engine.calcular_valor_portafolio(estado, "SYNTH", 100)
            self.equity.registrar_equity("SYNTH", 100, "SINTETICO", "2026-10-19T09:30:00-04:00", cartera, "TEST", 0)
        self.assertTrue((self.root / "equity_history.csv").exists())
        self.assertIsNone(json.loads(self.path.read_bytes())["orden_pendiente"])

    def test_snapshot_ajeno_de_otro_ciclo_o_de_estado_modificado_se_rechaza(self):
        with self.engine.ciclo_contable():
            estado = self.engine.cargar_estado()
            cartera = self.engine.calcular_valor_portafolio(estado, "SYNTH", 100)
        def registrar(snapshot): self.equity.registrar_equity("SYNTH", 100, "SINTETICO", "2026-10-19", snapshot, "TEST", 0)
        with self.assertRaises(lock.ContextoContableError): registrar(cartera)
        with self.engine.ciclo_contable():
            estado = self.engine.cargar_estado()
            with self.assertRaises(lock.ContextoContableError): registrar(cartera)
            nueva = self.engine.calcular_valor_portafolio(estado, "SYNTH", 100)
            estado["cash"] += 1
            with self.assertRaises(lock.ContextoContableError): registrar(nueva)
            with self.assertRaises(lock.ContextoContableError): registrar(dict(nueva))
        self.assertFalse((self.root / "equity_history.csv").exists())

    def test_backfill_directo_adquiere_contexto_antes_de_leer(self):
        real = self.equity._exigir_rutas_equity
        comprobaciones = []
        def observar():
            lock.exigir_ciclo(self.root); comprobaciones.append(True); return real()
        with patch.object(self.equity, "_exigir_rutas_equity", side_effect=observar):
            self.assertEqual(self.equity.rellenar_equity_faltante("SYNTH"), 0)
        self.assertEqual(comprobaciones, [True, True])  # Proyección y backfill, ambas bajo C5.

    def test_main_se_integra_sin_ejecutarlo_y_componente_pendiente_aislado(self):
        tree = ast.parse((test_isolation.WORKTREE / "main.py").read_text(encoding="utf-8-sig"))
        main = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "main")
        self.assertEqual([n.id for n in main.decorator_list], ["proteger_ciclo_contable"])
        pendiente = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "procesar_orden_pendiente")
        self.assertEqual(pendiente.body[0].value.func.id, "exigir_estado_activo")
        namespace = {"exigir_estado_activo": self.engine.exigir_estado_activo, "obtener_orden_pendiente": lambda e: None}
        # Solo esta función extraída, sin imports, configuración ni main().
        exec(compile(ast.Module(body=[pendiente], type_ignores=[]), "pendiente_aislado", "exec"), namespace)
        with self.assertRaises(lock.ContextoContableError): namespace["procesar_orden_pendiente"](inicial())
        @self.engine.proteger_ciclo_contable
        def componente():
            estado = self.engine.cargar_estado()
            self.assertFalse(namespace["procesar_orden_pendiente"](estado))
        componente()

    def test_adaptadores_confirman_y_recargan_estado_sin_escrituras_libres(self):
        from execution.ledger import Libro, ConflictoIdentidadError, AutoridadError
        with self.engine.ciclo_contable():
            state = self.engine.cargar_estado()
            pending = self.orders.crear_orden_pendiente(state, "SYNTH", "2026-10-16", "2026-10-16", .5)
            result = self.engine.ejecutar_orden_paper(state, "SYNTH", 100, 50, "2026-10-19", pending["order_id"])
            self.assertEqual(state["cash"], 4997.5); self.assertEqual(state["posiciones"], {"SYNTH":50})
            self.assertIsNone(state["orden_pendiente"])
            self.assertEqual(self.engine.ejecutar_orden_paper(state, "SYNTH", 999, 12345, "2026-10-20", pending["order_id"]), result)
            self.assertEqual(Libro(self.root).inspeccionar()["counts"]["movements"], 1)
            with self.assertRaises(AutoridadError): self.engine.registrar_trade("2026-10-20", "SYNTH", "COMPRAR", 1, 100, .05, 4897.45, 51)
            state["cash"] += 1
            with self.assertRaises(ConflictoIdentidadError): self.engine.guardar_estado(state)
            with self.assertRaises(ConflictoIdentidadError): self.engine.calcular_valor_portafolio(state,"SYNTH",100)

    def test_adaptador_intereses_con_tasas_simuladas_conserva_calendario_y_redondeo(self):
        from test_transactions import rates
        rows = rates()
        with self.engine.ciclo_contable():
            state = self.engine.cargar_estado()
            first = dict(rows[0]); first["fecha"] = first["fecha_tasa_usada"]
            with patch.object(self.engine,"obtener_tasa_tbill",return_value=first):
                result = self.engine.aplicar_rendimiento_cash(state)
            expected = round(10000*(1+first["tasa_diaria"]),8)
            self.assertEqual(state["cash"], expected); self.assertEqual(result["dias_aplicados"], 1)
            with patch.object(self.engine,"obtener_tasas_tbill_desde",return_value=rows) as supplied:
                result = self.engine.aplicar_rendimiento_cash(state)
            supplied.assert_called_once_with("2026-10-16")
            for row in rows: expected += expected*row["tasa_diaria"]
            self.assertEqual(state["cash"], round(expected,8)); self.assertEqual(result["dias_aplicados"],3)
            before = state["cash"]
            with patch.object(self.engine,"obtener_tasas_tbill_desde",return_value=[]):
                self.assertFalse(self.engine.aplicar_rendimiento_cash(state)["aplicado"])
            self.assertEqual(state["cash"], before)

    def test_componente_pendiente_confirma_atomicamente_sin_main_ni_cotizacion_real(self):
        from risk.risk_manager import calcular_posicion_objetivo
        tree = ast.parse((test_isolation.WORKTREE/"main.py").read_text(encoding="utf-8-sig"))
        function = next(n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name=="procesar_orden_pendiente")
        namespace = {"EJECUTAR_PAPER": True, "print": lambda *a, **k: None,
            "obtener_orden_pendiente": self.orders.obtener_orden_pendiente,
            "calcular_posicion_objetivo": calcular_posicion_objetivo}
        for name in ("exigir_estado_activo","obtener_resultado_orden","calcular_valor_portafolio","calcular_orden","ejecutar_orden_paper"):
            namespace[name] = getattr(self.engine,name)
        quote = unittest.mock.Mock(return_value=dict(precio_actual=103.25, apertura_sesion=102, timestamp="2026-10-19T10:00:00-04:00"))
        namespace["obtener_cotizacion_actual"] = quote
        exec(compile(ast.Module(body=[function],type_ignores=[]),"pendiente_sintetico","exec"),namespace)
        with self.engine.ciclo_contable():
            state = self.engine.cargar_estado()
            pending = self.orders.crear_orden_pendiente(state,"SYNTH","2026-10-16","2026-10-16",.5, permitir_fracciones=True)
            self.assertTrue(namespace["procesar_orden_pendiente"](state))
            self.assertFalse(namespace["procesar_orden_pendiente"](state))
            quote.assert_called_once_with("SYNTH")
            self.assertIsNone(state["orden_pendiente"])
            self.assertEqual(state["ultima_semana_rebalanceada"],"2026-10-16")
            result = self.engine.obtener_resultado_orden(pending["order_id"])
            self.assertEqual(result["cantidad"], round(5000/103.25,4))

    def test_lector_directo_de_backfill_repara_derivados_antes_de_consumir(self):
        with self.engine.ciclo_contable():
            state=self.engine.cargar_estado()
            self.orders.crear_orden_pendiente(state,"SYNTH","2026-10-16","2026-10-16",.5)
            self.engine.ejecutar_orden_paper(state,"SYNTH",100,50,"2026-10-19")
        path=self.root/"paper_trades.csv"; path.write_bytes(b"obsoleto")
        sentinel=types.SimpleNamespace(empty=True)
        def leer(actual):
            lock.exigir_ciclo(self.root)
            self.assertEqual(actual,path)
            with path.open() as file: self.assertEqual(len(list(csv.DictReader(file))),1)
            return sentinel
        with patch.object(self.equity.pd,"read_csv",side_effect=leer,create=True):
            self.assertIs(self.equity.cargar_trades_backfill(),sentinel)

    def test_snapshot_obsoleto_por_mutacion_sqlite_directa_es_rechazado(self):
        from execution.ledger import Libro
        from test_transactions import rates
        with self.engine.ciclo_contable():
            state=self.engine.cargar_estado()
            value=self.engine.calcular_valor_portafolio(state,"SYNTH",100)
            Libro(self.root).acreditar_dias(rates()[:1])
            with self.assertRaises(lock.ContextoContableError):
                self.equity.registrar_equity("SYNTH",100,"SINTETICO","2026-10-19",value,"TEST",0)
        self.assertFalse((self.root/"equity_history.csv").exists())


def load_tests(loader, tests, pattern):
    """Fuera de run_isolated_tests.py, estas pruebas se ejecutan en su sandbox aislado (ver test_isolation)."""
    return test_isolation.cargar_en_proceso_aislado(loader, tests, __name__)
