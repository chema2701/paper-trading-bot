"""C2/C3: solo precios/tasas sintéticos, SQLite temporal y auxiliares acotados."""
import ast
import copy
import csv
import hashlib
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

import test_isolation
from test_accounting_lock import Worker
from execution import ledger as db
from execution.accounting_lock import contexto_datos, ContextoContableError
from execution.legacy_import import importar_heredado
from execution.ledger_backup import respaldar, restaurar_a_nuevo


def intent(week="2026-10-16", exposure=.5):
    return dict(ticker="SYNTH", semana=week, fecha_senal=week,
                exposicion_objetivo=exposure, creada_en="2026-10-19T09:30:00-04:00",
                permitir_fracciones=True)


def rates():
    return [dict(fecha=date, fecha_tasa_usada=prior, tasa_irx=irx, tasa_diaria=irx/100/252)
            for date, prior, irx in [("2026-10-19", "2026-10-16", 4.123),
                                     ("2026-10-20", "2026-10-19", 4.127),
                                     ("2026-10-21", "2026-10-20", 4.125)]]


def csvbytes(fields, rows):
    stream = io.StringIO(newline="")
    writer = csv.DictWriter(stream, fieldnames=fields)
    writer.writeheader(); writer.writerows(rows)
    return stream.getvalue().encode()


class TransaccionesTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(); self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.root = self.base/"datos"
        with contexto_datos(self.root): db.Libro(self.root).inicializar(10000)

    def call(self, name, *args, root=None, **kwargs):
        with contexto_datos(root or self.root):
            return getattr(db.Libro(root or self.root), name)(*args, **kwargs)

    def pending(self, root=None, **kwargs):
        return self.call("crear_orden", intent(**kwargs), order_id="order-1", root=root)

    def buy(self):
        self.pending()
        return self.call("confirmar_orden", "order-1", 100, "2026-10-19T10:00:00-04:00")

    def worker(self, request, root=None):
        root = root or self.root
        root.mkdir(parents=True, exist_ok=True)
        (root/"worker_request.json").write_text(json.dumps(request), encoding="utf-8")
        child = Worker(root, "transaction"); self.addCleanup(child.close)
        child.event("ready")
        return child

    def fresh(self, root=None):
        child = self.worker(dict(action="inspect"), root)
        child.send("GO"); info = child.event("done")["info"]; child.finish()
        return info

    def assert_buy(self, info):
        state, counts = info["state"], info["counts"]
        self.assertEqual(state["cash"], 4997.5)
        self.assertEqual(state["posiciones"], {"SYNTH": 50.0})
        self.assertIsNone(state["orden_pendiente"])
        self.assertEqual(state["ultima_semana_rebalanceada"], "2026-10-16")
        self.assertEqual(state["ultima_exposicion_objetivo"], .5)
        self.assertEqual(counts["orders"], 1); self.assertEqual(counts["movements"], 1)

    def test_compra_y_venta_con_comision_redondeo_y_controles(self):
        buy = self.buy()
        self.assertEqual((buy["cantidad"], buy["costo"], buy["cash_final"]), (50, 2.5, 4997.5))
        self.assert_buy(self.fresh())
        self.call("crear_orden", intent("2026-10-23", .25), order_id="sale")
        result = self.call("confirmar_orden", "sale", 110, "2026-10-26T10:00:00-04:00")
        target = round((4997.5+50*110)*.25/110, 4)
        qty = round(50-target, 4); fee = qty*110*.0005
        info = self.fresh()
        self.assertEqual(result["accion"], "VENDER")
        self.assertEqual(result["cantidad"], qty); self.assertEqual(result["costo"], fee)
        self.assertEqual(info["state"]["cash"], round(4997.5+qty*110-fee, 8))
        self.assertEqual(info["state"]["posiciones"]["SYNTH"], target)
        self.assertEqual(info["counts"]["movements"], 2)
        self.assertEqual(info["state"]["ultima_semana_rebalanceada"], "2026-10-23")

    def test_identidad_persistida_antes_y_reintento_antes_de_recalcular(self):
        pending = self.pending()
        self.assertEqual(self.fresh()["state"]["orden_pendiente"]["order_id"], "order-1")
        result = self.call("confirmar_orden", "order-1", 100, "2026-10-19")
        for quote in (None, float("nan"), 99999):
            self.assertEqual(self.call("confirmar_orden", "order-1", quote, "otra fecha", objetivo_esperado=123), result)
        self.assertEqual(self.call("crear_orden", dict(pending, creada_en="2026-10-20T10:00:00-04:00"), order_id="order-1"), pending)
        self.assert_buy(self.fresh())

    def test_identidad_incompatible_y_semana_procesada_bloqueadas(self):
        self.buy(); before = self.call("inspeccionar")
        with self.assertRaises(db.ConflictoIdentidadError): self.call("crear_orden", intent(exposure=.7), order_id="order-1")
        with self.assertRaises(db.ConflictoIdentidadError): self.call("confirmar_orden", "order-1", 999, "2026-10-19", expected=intent(exposure=.7))
        with self.assertRaises(db.ConflictoIdentidadError): self.call("crear_orden", intent(), order_id="new-id-same-week")
        with self.assertRaises(db.ConflictoIdentidadError): self.call("confirmar_orden", "missing", 100, "2026-10-19")
        self.assertEqual(self.call("inspeccionar"), before)

    def test_mantener_tiene_resultado_idempotente_sin_movimiento(self):
        self.pending(exposure=0)
        result = self.call("confirmar_orden", "order-1", 100, "2026-10-19")
        self.assertEqual((result["accion"], result["cantidad"], result["costo"]), ("MANTENER", 0, 0))
        self.assertEqual(self.call("confirmar_orden", "order-1", 888, "2026-10-20"), result)
        info = self.fresh()
        self.assertEqual(info["state"]["cash"], 10000); self.assertEqual(info["state"]["posiciones"], {})
        self.assertEqual(info["counts"]["movements"], 0); self.assertIsNone(info["state"]["orden_pendiente"])
        self.assertEqual(info["state"]["ultima_semana_rebalanceada"], "2026-10-16")

    def test_compra_limitada_por_cash_cantidad_cero_y_polvo_heredados(self):
        for capital, expected_cash in ((10000, 0), (.01, .01), (.00999, 0)):
            with self.subTest(capital=capital):
                root = self.base/str(capital)
                self.call("inicializar", capital, root=root)
                self.pending(root=root, exposure=1)
                result = self.call("confirmar_orden", "order-1", 100, "2026-10-19", root=root)
                qty = min(round(capital/100, 4), capital/(100*1.0005))
                import math
                qty = math.floor(qty*10000)/10000
                cash = capital-qty*100*(1+.0005)
                cash = 0 if abs(cash)<.01 else round(cash, 8)
                info = self.fresh(root)
                self.assertEqual(result["accion"], "COMPRAR")
                self.assertEqual(result["cantidad"], qty)
                self.assertEqual(info["state"]["cash"], cash)
                self.assertEqual(info["counts"]["movements"], 1)
                if capital < 1: self.assertEqual(cash, expected_cash)

    def test_orden_cancelada_no_se_reabre_y_otra_pendiente_es_conflicto(self):
        self.pending()
        with self.assertRaises(db.ConflictoIdentidadError): self.call("crear_orden", intent("2026-10-23"), order_id="another")
        with self.assertRaises(db.ConflictoIdentidadError): self.call("marcar_semana", "2026-10-16", .5, "2026-10-19")
        self.call("cancelar_pendiente")
        self.call("crear_orden", intent(), order_id="order-1")
        self.assertIsNone(self.call("leer_estado")["orden_pendiente"])
        with self.assertRaises(db.ConflictoIdentidadError): self.call("confirmar_orden", "order-1", 100, "2026-10-19")

    def test_interes_individual_formula_clave_fecha_y_reintento(self):
        row = rates()[0]; result = self.call("acreditar_dias", [row], batch_id="daily")
        interest = 10000*row["tasa_diaria"]
        self.assertEqual(result["interes"], interest)
        self.assertEqual(result["detalle"][0]["cash_anterior"], 10000)
        self.assertEqual(self.call("acreditar_dias", [row], batch_id="daily"), result)
        replay = self.call("acreditar_dias", [row], batch_id="other-envelope")
        self.assertFalse(replay["aplicado"])
        info = self.fresh()
        self.assertEqual(info["state"]["cash"], round(10000+interest, 8))
        self.assertEqual(info["state"]["ultima_fecha_rendimiento_cash"], row["fecha"])
        self.assertEqual(info["counts"]["interests"], 1)

    def test_varios_dias_pendientes_redondean_solo_al_final(self):
        rows = rates(); cash = 10000; expected = []
        for r in rows:
            amount = cash*r["tasa_diaria"]
            expected.append((cash, amount, cash+amount)); cash += amount
        result = self.call("acreditar_dias", rows, batch_id="three-days")
        for row, triple in zip(result["detalle"], expected):
            self.assertEqual((row["cash_anterior"], row["interes"], row["cash_final"]), triple)
        info = self.fresh()
        self.assertEqual(info["state"]["cash"], round(cash, 8))
        self.assertEqual(info["counts"]["interests"], 3)
        self.assertEqual(info["state"]["ultima_fecha_rendimiento_cash"], "2026-10-21")
        self.assertEqual(self.call("acreditar_dias", rows, batch_id="three-days"), result)
        self.assertEqual(self.fresh(), info)

    def test_interes_conflicta_por_tasa_importes_y_lote_sin_sobrescribir(self):
        rows = rates(); result = self.call("acreditar_dias", rows, batch_id="days")
        before = self.call("inspeccionar")
        different = dict(rows[0], tasa_irx=5, tasa_diaria=5/100/252)
        for request, batch in (([different], "new"), ([different], "days"),
                               ([dict(rows[0], interes=result["detalle"][0]["interes"]+1)], "new"),
                               ([dict(rows[0], cash_final=1)], "new")):
            with self.subTest(request=request), self.assertRaises(db.ConflictoIdentidadError):
                self.call("acreditar_dias", request, batch_id=batch)
        self.assertEqual(self.call("inspeccionar"), before)

    def test_interes_solapado_no_repite_y_fechas_duplicadas_o_invalidas_rechazadas(self):
        rows = rates(); self.call("acreditar_dias", rows[:1])
        before = self.call("leer_estado")["cash"]
        result = self.call("acreditar_dias", rows)
        cash = before
        for row in rows[1:]: cash += cash*row["tasa_diaria"]
        self.assertEqual(result["dias_aplicados"], 2)
        self.assertEqual(self.call("leer_estado")["cash"], round(cash, 8))
        before = self.call("inspeccionar")
        for request in ([rows[0], rows[0]], list(reversed(rows)), [dict(rows[0], tasa_diaria=float("nan"))],
                        [dict(rows[0], tasa_irx=True)], [dict(rows[0], tasa_diaria=.1)],
                        [dict(rows[0], fecha_tasa_usada="2026-10-22")]):
            with self.subTest(request=request), self.assertRaises(ValueError): self.call("acreditar_dias", request)
        self.assertEqual(self.call("inspeccionar"), before)

    def test_rollback_ante_excepciones_dentro_de_la_transaccion(self):
        self.pending(); before = self.call("inspeccionar")
        for point in ("order:state", "order:movement", "order:closed", "before_commit"):
            def fail(name):
                if name == point: raise OSError("fallo sintético")
            with self.subTest(point=point), patch.object(db, "_punto", side_effect=fail):
                with self.assertRaises(OSError): self.call("confirmar_orden", "order-1", 100, "2026-10-19")
            self.assertEqual(self.fresh(), before)

    def test_fallo_commit_sqlite_no_confirma_ninguna_parte(self):
        self.pending(); before = self.call("inspeccionar")
        connect = sqlite3.connect
        class CommitFails(sqlite3.Connection):
            def commit(self): raise OSError("Fallo sintético al confirmar SQLite")
        def fail_commit(*args, **kwargs): return connect(*args, factory=CommitFails, **kwargs)
        with patch.object(db.sqlite3,"connect",side_effect=fail_commit):
            with self.assertRaises(OSError): self.call("confirmar_orden","order-1",100,"2026-10-19")
            with self.assertRaises(OSError): self.call("acreditar_dias",rates())
        self.assertEqual(self.fresh(),before)

    def test_creacion_pendiente_es_atomica_y_repetible_tras_fallo_de_respuesta(self):
        def before(name):
            if name=="order:created": raise OSError("No confirmar")
        with patch.object(db,"_punto",side_effect=before):
            with self.assertRaises(OSError): self.call("crear_orden",intent())
        info = self.fresh()
        self.assertEqual(info["counts"]["orders"],0); self.assertIsNone(info["state"]["orden_pendiente"])
        def after(name):
            if name=="before_return": raise OSError("Respuesta perdida")
        with patch.object(db,"_punto",side_effect=after):
            with self.assertRaises(OSError): self.call("crear_orden",intent())
        pending = self.fresh()["state"]["orden_pendiente"]
        self.assertEqual(self.call("crear_orden",intent()),pending)
        self.assertEqual(self.fresh()["counts"]["orders"],1)

    def test_configuracion_de_durabilidad_y_verificacion(self):
        with contexto_datos(self.root), closing(db.Libro(self.root)._connect()) as c:
            self.assertEqual(c.execute("PRAGMA synchronous").fetchone()[0],3)
            self.assertEqual(c.execute("PRAGMA journal_mode").fetchone()[0],"delete")
            self.assertEqual(c.execute("PRAGMA foreign_keys").fetchone()[0],1)
            self.assertEqual(c.execute("PRAGMA busy_timeout").fetchone()[0],5000)
            self.assertEqual(c.execute("PRAGMA integrity_check").fetchone()[0],"ok")

    def test_crashes_de_orden_revisados_desde_un_proceso_nuevo(self):
        for point in ("order:state", "order:movement", "order:closed", "before_commit", "after_commit", "before_return"):
            with self.subTest(point=point):
                root = self.base/point.replace(":", "-")
                self.call("inicializar", 10000, root=root); self.pending(root=root)
                child = self.worker(dict(action="confirm", id="order-1", fault=point), root)
                child.send("GO"); child.event("fault"); child.send("EXIT"); child.finish(17)
                info = self.fresh(root)
                if point in ("after_commit", "before_return"): self.assert_buy(info)
                else:
                    self.assertEqual(info["state"]["cash"], 10000)
                    self.assertEqual(info["state"]["posiciones"], {})
                    self.assertEqual(info["counts"]["movements"], 0)
                    self.assertEqual(info["state"]["orden_pendiente"]["order_id"], "order-1")
                    self.assertIsNone(info["state"]["ultima_semana_rebalanceada"])
                child = self.worker(dict(action="confirm", id="order-1", price=100), root)
                child.send("GO"); done = child.event("done"); child.finish()
                self.assert_buy(done["info"])
                result = done["result"]
                self.assertEqual(self.call("confirmar_orden", "order-1", 999, "2026-10-20", root=root), result)
                self.assert_buy(self.fresh(root))

    def test_terminacion_forzada_durante_interes_o_despues_commit(self):
        for point in ("interest:row", "interest:state", "before_commit", "after_commit", "before_return"):
            with self.subTest(point=point):
                root = self.base/point.replace(":", "-")
                self.call("inicializar", 10000, root=root)
                child = self.worker(dict(action="interest", rows=rates(), batch="pending-days", fault=point), root)
                child.send("GO"); child.event("fault")
                child.process.terminate(); child.process.wait(timeout=5)
                info = self.fresh(root)
                committed = point in ("after_commit", "before_return")
                self.assertEqual(info["counts"]["interests"], 3 if committed else 0)
                self.assertEqual(info["counts"]["batches"], 1 if committed else 0)
                expected = 10000
                if committed:
                    for row in rates(): expected += expected*row["tasa_diaria"]
                self.assertEqual(info["state"]["cash"], round(expected, 8))
                self.assertEqual(info["state"]["ultima_fecha_rendimiento_cash"], "2026-10-21" if committed else None)
                result = self.call("acreditar_dias", rates(), batch_id="pending-days", root=root)
                self.assertEqual(result["dias_aplicados"], 3)
                self.assertEqual(self.fresh(root)["counts"]["interests"], 3)

    def test_dos_procesos_confirman_misma_orden_una_sola_vez(self):
        self.pending()
        children = [self.worker(dict(action="confirm", id="order-1")) for _ in range(2)]
        for child in children: child.send("GO")
        results = []
        for child in children:
            done = child.event("done"); self.assert_buy(done["info"])
            results.append(done["result"]); child.finish()
        self.assertEqual(results[0], results[1]); self.assert_buy(self.fresh())

    def test_dos_procesos_acreditan_mismos_dias_una_sola_vez(self):
        children = [self.worker(dict(action="interest", rows=rates(), batch="same-days")) for _ in range(2)]
        for child in children: child.send("GO")
        results = []
        for child in children:
            done = child.event("done"); results.append(done["result"]); child.finish()
        self.assertEqual(results[0], results[1])
        info = self.fresh(); expected = 10000
        for row in rates(): expected += expected*row["tasa_diaria"]
        self.assertEqual(info["state"]["cash"], round(expected, 8))
        self.assertEqual(info["counts"]["interests"], 3)
        self.assertEqual(info["counts"]["batches"], 1)

    def test_conflicto_de_intencion_desde_otro_proceso_no_modifica_cash(self):
        self.pending()
        good = self.worker(dict(action="confirm", id="order-1"))
        bad = self.worker(dict(action="confirm", id="order-1", expected=intent(exposure=.9)))
        good.send("GO"); bad.send("GO")
        self.assert_buy(good.event("done")["info"]); good.finish()
        bad.event("conflict"); bad.finish(); self.assert_buy(self.fresh())

    def test_fallo_exportacion_despues_commit_no_vuelve_a_operar(self):
        self.pending()
        with patch.object(db, "_atomic_bytes", side_effect=OSError("Disco exportación")):
            with self.assertRaises(db.ProyeccionPendienteError) as caught:
                self.call("confirmar_orden", "order-1", 100, "2026-10-19")
        result = caught.exception.resultado_confirmado
        self.assert_buy(self.call("inspeccionar"))
        self.assertEqual(self.call("confirmar_orden", "order-1", 999, "2026-10-20"), result)
        self.assert_buy(self.fresh())
        rows = list(csv.DictReader(io.StringIO((self.root/db.FILES[1]).read_text())))
        self.assertEqual(len(rows), 1); self.assertEqual(float(rows[0]["costo"]), 2.5)

    def test_interrupcion_exportando_se_repara_sin_reacreditar(self):
        for point in ("export:before_file", "export:after_file", "export:before_ack"):
            with self.subTest(point=point):
                root = self.base/point.replace(":", "-")
                self.call("inicializar", 10000, root=root)
                child = self.worker(dict(action="interest", rows=rates(), batch="days", fault=point), root)
                child.send("GO"); child.event("fault"); child.send("EXIT"); child.finish(17)
                info = self.fresh(root)
                self.assertEqual(info["counts"]["interests"], 3)
                before = info["state"]["cash"]
                self.call("acreditar_dias", rates(), batch_id="days", root=root)
                self.assertEqual(self.fresh(root)["state"]["cash"], before)
                with (root/db.FILES[2]).open() as file: self.assertEqual(len(list(csv.DictReader(file))), 3)

    def test_cache_corrupta_se_preserva_y_reportes_reparan_antes_de_leer(self):
        self.buy()
        previous = (self.root/(db.FILES[0]+".bak")).read_bytes()
        (self.root/db.FILES[0]).write_bytes(b"corrupto")
        (self.root/db.FILES[1]).write_bytes(b"desactualizado")
        # Extrae únicamente el adaptador de IO del reporte; no importa ni ejecuta métricas/main.
        tree = ast.parse((test_isolation.WORKTREE/"monitoring/performance_tracker.py").read_text(encoding="utf-8-sig"))
        function = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name=="_lectura_autoritativa")
        ns = {"LOGS_DIR": self.root, "HISTORIAL_PATH": self.root/db.FILES[3],
              "TRADES_PATH": self.root/db.FILES[1], "CASH_INTEREST_PATH": self.root/db.FILES[2]}
        exec(compile(ast.Module(body=[function], type_ignores=[]), "adaptador_reportes", "exec"), ns)
        @ns["_lectura_autoritativa"]
        def consumer():
            return list(csv.DictReader(io.StringIO((self.root/db.FILES[1]).read_text())))
        rows = consumer()
        self.assertEqual(len(rows), 1); self.assertEqual(float(rows[0]["cash_final"]), 4997.5)
        self.assertEqual((self.root/(db.FILES[0]+".bak")).read_bytes(), previous)
        evidence = list(self.root.glob(db.FILES[0]+".corrupt-*"))
        self.assertEqual(len(evidence), 1); self.assertEqual(evidence[0].read_bytes(), b"corrupto")
        self.assert_buy(self.fresh())

    def test_consumidor_no_lee_cache_si_la_reparacion_falla(self):
        self.buy(); (self.root/db.FILES[1]).write_bytes(b"obsoleto")
        with patch.object(db, "_atomic_bytes", side_effect=OSError("No exportable")):
            with self.assertRaises(OSError): self.call("leer_estado")
        self.assert_buy(self.call("inspeccionar"))

    def test_falta_corrupcion_o_marker_incompatible_no_crean_capital(self):
        original = (self.root/db.DB_NAME).read_bytes(); marker = (self.root/db.MARKER_NAME).read_bytes()
        for kind in ("missing", "corrupt", "empty", "marker", "no-marker"):
            with self.subTest(kind=kind):
                path = self.root/db.DB_NAME; path.write_bytes(original)
                mp = self.root/db.MARKER_NAME; mp.write_bytes(marker)
                if kind=="missing": path.unlink()
                elif kind=="corrupt": path.write_bytes(b"invalid sqlite")
                elif kind=="empty": path.write_bytes(b"")
                elif kind=="marker": mp.write_text('{"format":1,"uuid":"another"}')
                elif kind=="no-marker": mp.unlink()
                with self.assertRaises(db.AutoridadError): self.call("leer_estado")
                self.assertEqual(json.loads((self.root/db.FILES[0]).read_bytes())["cash"], 10000)

    def test_json_interno_invalido_y_control_inconsistente_rechazados(self):
        self.pending()
        for value in ('{"cash":10000}', json.dumps(dict(db.estado_inicial(), cash=-1))):
            root = self.base/hashlib.sha256(value.encode()).hexdigest()
            self.call("inicializar", 10000, root=root)
            with closing(sqlite3.connect(root/db.DB_NAME)) as c:
                c.execute("UPDATE wallet SET state=?", (value,)); c.commit()
            with self.assertRaises(db.AutoridadError): self.call("leer_estado", root=root)
        with closing(sqlite3.connect(self.root/db.DB_NAME)) as c:
            c.execute("UPDATE orders SET status='cancelled'"); c.commit()
        with self.assertRaises(db.AutoridadError): self.call("leer_estado")

    def test_nuevas_apis_exigen_c5_y_guardado_libre_esta_bloqueado(self):
        libro = db.Libro(self.root)
        calls = [lambda: libro.leer_estado(), lambda: libro.crear_orden(intent()),
                 lambda: libro.confirmar_orden("x", 100, "2026-10-19"),
                 lambda: libro.acreditar_dias(rates()), lambda: libro.cancelar_pendiente(),
                 lambda: libro.marcar_semana("2026-10-16", .5, "2026-10-19"),
                 lambda: libro.adoptar_equity_derivado(), lambda: libro.asegurar_proyecciones()]
        for call in calls:
            with self.assertRaises(ContextoContableError): call()
        state = self.call("leer_estado"); state["cash"] = 20000
        with self.assertRaises(db.ConflictoIdentidadError): self.call("exigir_igual", state)
        self.assertEqual(self.call("leer_estado")["cash"], 10000)

    def test_apis_json_heredadas_no_ignoran_autoridad_sqlite(self):
        from execution.state_store import cargar_estado_estricto, guardar_estado_atomico, EstadoInvalidoError
        path = self.root/db.FILES[0]
        with contexto_datos(self.root):
            with self.assertRaises(EstadoInvalidoError): cargar_estado_estricto(path, db.estado_inicial)
            # Vincular solo para comprobar que la guarda SQLite también se aplica al guardado.
            from execution.accounting_lock import _vincular_estado
            state = _vincular_estado(path, db.estado_inicial())
            with self.assertRaises(EstadoInvalidoError): guardar_estado_atomico(path, state)
        self.assertEqual(self.call("leer_estado")["cash"], 10000)

    def test_init_es_explicita_idempotente_y_no_reinicia_capital(self):
        self.buy(); before = self.call("inspeccionar")
        self.call("inicializar", 10000)
        self.assertEqual(self.call("inspeccionar"), before)
        with self.assertRaises(db.ConflictoIdentidadError): self.call("inicializar", 20000)
        for history in db.FILES:
            root = self.base/history; root.mkdir(); (root/history).write_bytes(b"evidencia")
            with self.assertRaises(ValueError): self.call("inicializar", 10000, root=root)
            self.assertFalse((root/db.DB_NAME).exists())

    def legacy(self):
        source = self.base/"heredado"; source.mkdir(exist_ok=True)
        rate = 4/100/252; before = 8999.5; amount=before*rate
        state = db.estado_inicial(); state.update(cash=round(before+amount,8), posiciones={"SYNTH":10},
            ultima_semana_rebalanceada="2026-10-16", ultima_exposicion_objetivo=.5,
            ultima_fecha_rendimiento_cash="2026-10-20", ultima_actualizacion="2026-10-19T10:00:00-04:00")
        trade = dict(fecha="2026-10-19T10:00:00-04:00", ticker="SYNTH", accion="COMPRAR", cantidad=10,
                     precio=100, costo=.5, cash_final=8999.5, acciones_finales=10)
        interest = dict(fecha="2026-10-20", fecha_tasa_usada="2026-10-19", tasa_irx=4, tasa_diaria=rate,
                        cash_anterior=before, interes=amount, cash_final=before+amount)
        eq = dict(fecha="2026-10-20", timestamp="2026-10-20T16:00:00-04:00", ticker="SYNTH", precio=105,
                  fuente_precio="SINTETICO", cash=before, acciones=10, valor_posicion=1050,
                  patrimonio=before+1050, exposicion_actual=1050/(before+1050), regimen="TEST", exposicion_objetivo=.5)
        files = {db.FILES[0]:json.dumps(state).encode(), db.FILES[1]:csvbytes(db.TRADE_FIELDS,[trade]),
                 db.FILES[2]:csvbytes(db.INTEREST_FIELDS,[interest]), db.FILES[3]:csvbytes(db.EQUITY_FIELDS,[eq])}
        for name, content in files.items(): (source/name).write_bytes(content)
        return source, files

    def test_importacion_preserva_bytes_procedencia_y_discrepancia_temporal(self):
        source, files = self.legacy(); target = self.base/"importado"
        receipt = importar_heredado(source, target)
        self.assertEqual(receipt["snapshots_con_diferencia_temporal"], ["2026-10-20"])
        self.assertTrue(receipt["legacy_controls_unlinked"])
        info = self.fresh(target)
        self.assertEqual(info["counts"]["orders"], 0); self.assertEqual(info["counts"]["movements"], 0)
        self.assertEqual(info["counts"]["interests"], 1); self.assertEqual(info["counts"]["legacy_files"], 4)
        for name, content in files.items():
            self.assertEqual((source/name).read_bytes(), content)
            if name!=db.FILES[0]: self.assertEqual((target/name).read_bytes(), content)
        with closing(sqlite3.connect(target/db.DB_NAME)) as c:
            for name, payload, sha in c.execute("SELECT * FROM legacy_files"):
                self.assertEqual(payload, files[name]); self.assertEqual(hashlib.sha256(payload).hexdigest(), sha)
        self.call("crear_orden", intent("2026-10-23", .5), order_id="new", root=target)
        self.call("confirmar_orden", "new", 110, "2026-10-26", root=target)
        after = self.fresh(target)
        self.assertEqual(importar_heredado(source, target), receipt)
        self.assertEqual(self.fresh(target), after)
        self.assertTrue((target/db.FILES[1]).read_bytes().startswith(files[db.FILES[1]]))

    def test_importacion_ambigua_duplicada_o_incompleta_se_bloquea(self):
        for kind in ("cash", "duplicate-trade", "duplicate-interest", "missing-interest", "pending", "extra-column"):
            with self.subTest(kind=kind):
                source, files = self.legacy()
                state = json.loads(files[db.FILES[0]])
                if kind=="cash": state["cash"] += 1
                if kind=="pending": state["orden_pendiente"] = intent()
                (source/db.FILES[0]).write_text(json.dumps(state))
                if kind in ("duplicate-trade", "duplicate-interest"):
                    name = db.FILES[1] if kind=="duplicate-trade" else db.FILES[2]
                    content = files[name]; (source/name).write_bytes(content+content.splitlines(keepends=True)[1])
                if kind=="missing-interest": (source/db.FILES[2]).unlink()
                if kind=="extra-column": (source/db.FILES[1]).write_bytes(files[db.FILES[1]].replace(b"fecha,", b"desconocida,fecha,"))
                target = self.base/kind
                with self.assertRaises((db.ImportacionAmbiguaError, ValueError)): importar_heredado(source, target)
                self.assertFalse((target/db.DB_NAME).exists())

    def test_importacion_crash_despues_commit_se_repite_explicitamente_sin_duplicar(self):
        source, files = self.legacy(); target=self.base/"import-restart"
        child = self.worker(dict(action="import", source=str(source), fault="initial:after_commit"), target)
        child.send("GO"); child.event("fault"); child.send("EXIT"); child.finish(17)
        with self.assertRaises(db.AutoridadError): self.call("leer_estado", root=target)
        receipt = importar_heredado(source, target)
        self.assertEqual(importar_heredado(source, target), receipt)
        info = self.fresh(target)
        self.assertEqual(info["counts"]["interests"], 1); self.assertEqual(info["counts"]["legacy_files"], 4)
        for name, payload in files.items(): self.assertEqual((source/name).read_bytes(), payload)

    def test_importacion_otros_bytes_no_sobrescriben_autoridad(self):
        source, _ = self.legacy(); target=self.base/"imported"
        importar_heredado(source, target); before=self.fresh(target)
        state=json.loads((source/db.FILES[0]).read_bytes()); state["nota"]="otra procedencia"
        (source/db.FILES[0]).write_text(json.dumps(state))
        with self.assertRaises(db.ConflictoIdentidadError): importar_heredado(source, target)
        self.assertEqual(self.fresh(target), before)

    def test_backup_restore_incluye_identidades_procedencia_y_reintentos(self):
        source, _ = self.legacy(); target=self.base/"imported"
        importar_heredado(source, target)
        self.pending(root=target, week="2026-10-23")
        result=self.call("confirmar_orden", "order-1", 100, "2026-10-26", root=target)
        self.call("acreditar_dias", [rates()[2]], batch_id="last", root=target)
        before=self.fresh(target); backup=self.base/"backup"; restored=self.base/"restored"
        manifest=respaldar(target, backup)
        self.assertEqual(set(manifest), {db.DB_NAME, db.MARKER_NAME})
        self.assertEqual(restaurar_a_nuevo(backup, restored), before)
        self.assertEqual(self.fresh(restored), before)
        self.assertEqual(self.call("confirmar_orden", "order-1", 9999, "2026-10-27", root=restored), result)
        self.assertEqual(self.fresh(restored), before)
        with self.assertRaises(ValueError): restaurar_a_nuevo(backup, restored)
        (backup/db.DB_NAME).write_bytes(b"alterado")
        with self.assertRaises(db.AutoridadError): restaurar_a_nuevo(backup, self.base/"bad-restore")

    def test_equity_se_conserva_en_autoridad_y_cache_se_regenera(self):
        row=dict(fecha="2026-10-19", timestamp="2026-10-19T16:00:00-04:00", ticker="SYNTH", precio=100,
            fuente_precio="SINTETICO", cash=10000, acciones=0, valor_posicion=0, patrimonio=10000,
            exposicion_actual=0, regimen="", exposicion_objetivo="")
        (self.root/db.FILES[3]).write_bytes(csvbytes(db.EQUITY_FIELDS,[row]))
        self.call("adoptar_equity_derivado")
        expected=(self.root/db.FILES[3]).read_bytes()
        (self.root/db.FILES[3]).write_bytes(b"incompleto")
        self.call("asegurar_proyecciones")
        self.assertEqual((self.root/db.FILES[3]).read_bytes(), expected)
        self.assertEqual(self.call("inspeccionar")["counts"]["equity_versions"], 1)


def load_tests(loader, tests, pattern):
    """Fuera de run_isolated_tests.py, estas pruebas se ejecutan en su sandbox aislado (ver test_isolation)."""
    return test_isolation.cargar_en_proceso_aislado(loader, tests, __name__)
