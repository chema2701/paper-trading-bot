"""Pandas instalado: snapshots, backfill y reportes reales, mercado simulado.
Uso: python -I -B pandas_integration.py WORKTREE DESTINO_NUEVO
Se ejecuta aparte de la suite stdlib para no sustituir pandas por sus stubs.
"""
import json
import socket
import sys
import types
import unittest
from contextlib import ExitStack
from pathlib import Path
from unittest.mock import patch

worktree, sandbox = map(lambda x: Path(x).resolve(), sys.argv[1:3])
sandbox.mkdir(parents=True, exist_ok=False)
sys.path[:0] = [str(worktree), str(worktree/"tests")]
from test_isolation import instalar_aislamiento
instalar_aislamiento(worktree, sandbox)
import pandas as pd

# Do not import yfinance or initialize any network-capable provider.
market = types.ModuleType("data.market_data")
def unexpected(*args, **kwargs):
    raise AssertionError("Unsimulated market access")
market.obtener_datos = unexpected
market.obtener_tasa_tbill = unexpected
market.obtener_tasas_tbill_desde = unexpected
sys.modules["data.market_data"] = market
from execution import ledger as db, paper_engine as engine
from execution.accounting_lock import contexto_datos
from monitoring import equity_tracker as equity, performance_tracker as report


class PandasIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.root = sandbox/self._testMethodName
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        for module in (engine, equity, report):
            changes = dict(LOGS_DIR=self.root, TRADES_PATH=self.root/db.FILES[1],
                           CASH_INTEREST_PATH=self.root/db.FILES[2])
            if module is engine: changes["ESTADO_PATH"] = self.root/db.FILES[0]
            else: changes["HISTORIAL_PATH"] = self.root/db.FILES[3]
            self.stack.enter_context(patch.multiple(module, **changes))
        self.market = self.stack.enter_context(patch.object(equity, "obtener_datos"))
        self.market.return_value = pd.DataFrame({"Close": [100.]},
                                               index=pd.to_datetime(["2026-10-19"]))
        with contexto_datos(self.root):
            book = db.Libro(self.root)
            book.inicializar()
            book.crear_orden(dict(ticker="SYNTH", semana="2026-10-16",
                fecha_senal="2026-10-16", exposicion_objetivo=.5,
                creada_en="2026-10-19T09:30:00-04:00"), "synthetic-order")
            self.trade = book.confirmar_orden("synthetic-order", 100, "2026-10-19T10:00:00-04:00")
        self.snapshot("2026-10-19", 100)
        with contexto_datos(self.root):
            self.interest = db.Libro(self.root).acreditar_dias([dict(fecha="2026-10-20",
                fecha_tasa_usada="2026-10-19", tasa_irx=4., tasa_diaria=4/100/252)])
        self.market.return_value = pd.DataFrame({"Close": [100., 105.]},
            index=pd.to_datetime(["2026-10-19", "2026-10-20"]))

    def snapshot(self, date, price):
        with contexto_datos(self.root):
            state = engine.cargar_estado()
            valuation = engine.calcular_valor_portafolio(state, "SYNTH", price)
            equity.registrar_equity("SYNTH", price, "SIMULADO", date+"T16:00:00-04:00",
                                    valuation, "TEST", .5)

    def test_snapshot_y_backfill_con_importes_y_posiciones(self):
        self.assertEqual(equity.rellenar_equity_faltante("SYNTH"), 1)
        self.assertEqual(equity.rellenar_equity_faltante("SYNTH"), 0)
        self.snapshot("2026-10-21", 110)
        rows = report.cargar_historial_equity()
        self.assertEqual(len(rows), 3)
        self.assertEqual(list(rows["precio"]), [100., 105., 110.])
        middle = rows.iloc[1]
        self.assertAlmostEqual(float(middle["cash"]), self.interest["cash_final"], places=7)
        self.assertAlmostEqual(float(middle["patrimonio"]),
            self.interest["cash_final"]+50*105, places=7)
        self.snapshot("2026-10-21", 111)
        self.assertEqual(len(report.cargar_historial_equity()), 3)
        self.assertEqual(float(report.cargar_historial_equity().iloc[-1]["precio"]), 111.)
        with contexto_datos(self.root):
            info = db.Libro(self.root).inspeccionar()
        self.assertEqual(info["counts"]["movements"], 1)
        self.assertEqual(info["counts"]["interests"], 1)

    def test_lectores_y_metricas_reales_reparan_caches(self):
        self.snapshot("2026-10-21", 110)
        with contexto_datos(self.root): before = db.Libro(self.root).inspeccionar()
        for name in db.FILES: (self.root/name).write_bytes(b"corrupto")
        self.assertEqual(len(report.cargar_historial_equity()), 3)
        self.assertEqual(len(report.cargar_historial_trades()), 1)
        self.assertEqual(len(report.cargar_historial_cash_interest()), 1)
        self.assertEqual(len(equity.cargar_trades_backfill()), 1)
        self.assertEqual(len(equity.cargar_intereses_backfill()), 1)
        metrics = report.calcular_comparacion()
        self.assertEqual(metrics["bot"]["numero_registros"], 3)
        self.assertEqual(metrics["operaciones"]["numero_trades"], 1)
        self.assertEqual(metrics["cash_interest"]["dias_rendimiento"], 1)
        self.assertAlmostEqual(metrics["bot"]["patrimonio_actual"],
            self.interest["cash_final"]+50*110, places=7)
        with contexto_datos(self.root):
            self.assertEqual(db.Libro(self.root).inspeccionar(), before)

    def test_red_bloqueada_y_lectores_no_consumen_cache_si_falla_reparacion(self):
        with socket.socket() as connection:
            with self.assertRaises(PermissionError): connection.connect(("127.0.0.1", 9))
        self.snapshot("2026-10-21", 110)
        (self.root/db.FILES[2]).write_bytes(b"corrupto")
        with patch.object(db, "_atomic_bytes", side_effect=OSError("injected")):
            with self.assertRaises(OSError): report.cargar_historial_cash_interest()
        self.assertEqual(len(report.cargar_historial_cash_interest()), 1)


result = unittest.TextTestRunner(verbosity=2, stream=sys.stdout).run(
    unittest.defaultTestLoader.loadTestsFromTestCase(PandasIntegrationTests))
assert "main" not in sys.modules and "yfinance" not in sys.modules
summary = dict(pandas=pd.__version__, tests=result.testsRun, failures=len(result.failures),
               errors=len(result.errors), skipped=len(result.skipped), network_blocked=True,
               simulated_market=True)
(sandbox/"resultado.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
print(json.dumps(summary))
sys.exit(0 if result.wasSuccessful() else 1)
