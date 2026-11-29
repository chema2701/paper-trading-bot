"""Regresiones de precision heredada y recuperacion en rutas extensas; sin red."""
import json
import math
import os
import sqlite3
import tempfile
import unittest
from contextlib import closing
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from execution import ledger as db, state_store as store
from execution.accounting_lock import contexto_datos
from execution.legacy_import import importar_heredado
import test_transactions as fixtures


IRX = 4.027999877929688
SAVED = 0.0001598412649972
CALCULATED = IRX / 100 / 252


def observed():
    return dict(fecha="2026-09-24", fecha_tasa_usada="2026-09-23",
                tasa_irx=IRX, tasa_diaria=SAVED)


class PrecisionTests(unittest.TestCase):
    setUp = fixtures.TransaccionesTests.setUp
    call = fixtures.TransaccionesTests.call
    legacy = fixtures.TransaccionesTests.legacy

    def capture(self):
        source, files = self.legacy()
        row = observed()
        # Historical amounts follow the saved representation, never recomputed
        # by the importer from the canonical request.
        row.update(cash_anterior=8999.5, interes=8999.5*SAVED,
                   cash_final=8999.5+8999.5*SAVED)
        state = json.loads(files[db.FILES[0]])
        state.update(cash=round(row["cash_final"], 8),
                     ultima_fecha_rendimiento_cash=row["fecha"])
        files[db.FILES[0]] = json.dumps(state).encode()
        files[db.FILES[2]] = fixtures.csvbytes(db.INTEREST_FIELDS, [row])
        for name, content in files.items():
            (source/name).write_bytes(content)
        target = self.base/"imported"
        importar_heredado(source, target)
        return source, target, files, row

    def test_discrepancia_observada_solo_en_modo_heredado(self):
        self.assertNotEqual(SAVED, CALCULATED)
        with self.assertRaises(ValueError): db._rate_request(observed())
        self.assertEqual(db._rate_request(observed(), compatibilidad_heredada=True)["tasa_diaria"], CALCULATED)
        self.assertEqual(observed()["tasa_diaria"], SAVED)

    def test_limites_de_redondeo_y_vecinos_rechazados(self):
        # Both sides approach the half-unit boundary from inside and outside.
        # Exactly one fixed-16 rendering is accepted, not every close float.
        for offset in (-5.01e-17, -4.99e-17, 4.99e-17, 5.01e-17):
            with self.subTest(offset=offset):
                irx = (.00016 + offset)*100*252
                expected = irx/100/252
                rendered = format(expected, ".16f")
                saved = float(rendered)
                row = dict(observed(), tasa_irx=irx, tasa_diaria=saved)
                self.assertLessEqual(abs(Decimal(rendered)-Decimal.from_float(expected)), Decimal("5e-17"))
                self.assertEqual(db._rate_request(row, compatibilidad_heredada=True)["tasa_diaria"], expected)
                if abs(offset) < 5e-17: self.assertEqual(saved, .00016)
                else: self.assertNotEqual(saved, .00016)
                for adjacent in (math.nextafter(saved, -math.inf), math.nextafter(saved, math.inf)):
                    if adjacent == expected: continue
                    with self.assertRaises(ValueError):
                        db._rate_request(dict(row, tasa_diaria=adjacent), compatibilidad_heredada=True)

    def test_rechaza_otros_formatos_cero_y_tasas_invalidas(self):
        variants = [dict(observed(), tasa_diaria=float(format(CALCULATED, ".15f"))),
                    dict(observed(), tasa_diaria=SAVED+1e-16),
                    dict(observed(), tasa_irx=IRX+.01),
                    dict(observed(), tasa_irx=1e-14, tasa_diaria=0),
                    dict(observed(), tasa_diaria=float("nan")),
                    dict(observed(), tasa_diaria=float("inf")),
                    dict(observed(), tasa_diaria=-SAVED),
                    dict(observed(), fecha_tasa_usada="2026-09-25")]
        for row in variants:
            with self.subTest(row=row), self.assertRaises(ValueError):
                db._rate_request(row, compatibilidad_heredada=True)

    def test_importacion_concreta_conserva_datos_y_canoniza_identidad(self):
        source, target, files, row = self.capture()
        with closing(sqlite3.connect(target/db.DB_NAME)) as c:
            request, data, legacy = c.execute("SELECT request,data,legacy FROM interests").fetchone()
            self.assertEqual(json.loads(request)["tasa_diaria"], CALCULATED)
            self.assertEqual(json.loads(data), row)
            self.assertEqual(legacy, 1)
            self.assertEqual(dict(c.execute("SELECT name,content FROM legacy_files")), files)
        for name, content in files.items(): self.assertEqual((source/name).read_bytes(), content)
        self.assertEqual((target/db.FILES[2]).read_bytes(), files[db.FILES[2]])

    def test_reintentos_importados_con_ambas_representaciones_no_duplican(self):
        source, target, files, row = self.capture()
        before = self.call("inspeccionar", root=target)
        first = self.call("acreditar_dias", [row], root=target)
        self.assertFalse(first["aplicado"])
        self.assertEqual(self.call("acreditar_dias", [dict(row, tasa_diaria=CALCULATED)], root=target), first)
        explicit = self.call("acreditar_dias", [row], batch_id="retry", root=target)
        self.assertEqual(self.call("acreditar_dias", [dict(row, tasa_diaria=CALCULATED)], batch_id="retry", root=target), explicit)
        after = self.call("inspeccionar", root=target)
        self.assertEqual(after["state"], before["state"])
        self.assertEqual(after["revision"], before["revision"])
        self.assertEqual(after["counts"]["interests"], 1)
        self.assertEqual(after["counts"]["batches"], 2)
        importar_heredado(source, target)
        self.assertEqual(self.call("inspeccionar", root=target), after)
        self.assertEqual((target/db.FILES[2]).read_bytes(), files[db.FILES[2]])

    def test_reintentos_rechazan_cambios_reales_sin_mutacion(self):
        _, target, _, row = self.capture()
        before = self.call("inspeccionar", root=target)
        variants = [dict(row, tasa_irx=IRX+.01, tasa_diaria=(IRX+.01)/100/252),
                    dict(row, fecha_tasa_usada="2026-09-22"),
                    dict(row, fecha="2026-09-23", tasa_diaria=CALCULATED)]
        variants += [dict(row, **{key: math.nextafter(row[key], math.inf)})
                     for key in ("cash_anterior", "interes", "cash_final")]
        for changed in variants:
            with self.subTest(changed=changed), self.assertRaises(db.ConflictoIdentidadError):
                self.call("acreditar_dias", [changed], root=target)
            self.assertEqual(self.call("inspeccionar", root=target), before)

    def test_nueva_fecha_no_admite_precision_heredada(self):
        _, target, _, _ = self.capture()
        before = self.call("inspeccionar", root=target)
        for root in (target, self.root):
            with self.assertRaises(ValueError):
                self.call("acreditar_dias", [dict(observed(), fecha="2026-10-22")], root=root)
        self.assertEqual(self.call("inspeccionar", root=target), before)

    def test_importacion_rechaza_tasa_o_importe_material(self):
        for kind in ("rate", "amount", "date"):
            with self.subTest(kind=kind):
                source, files = self.legacy()
                row = db.leer_csv(files[db.FILES[2]], db.INTEREST_FIELDS)[0]
                if kind == "rate": row["tasa_diaria"] = float(row["tasa_diaria"])+1e-10
                if kind == "amount": row["interes"] = float(row["interes"])+.01
                if kind == "date": row["fecha_tasa_usada"] = "2026-10-21"
                (source/db.FILES[2]).write_bytes(fixtures.csvbytes(db.INTEREST_FIELDS, [row]))
                target = self.base/kind
                with self.assertRaises(ValueError): importar_heredado(source, target)
                self.assertFalse((target/db.DB_NAME).exists())


class LongPathTests(unittest.TestCase):
    setUp = fixtures.TransaccionesTests.setUp
    call = fixtures.TransaccionesTests.call

    def long_root(self):
        evidence_name = db.FILES[0]+".corrupt-"+db._sha(b"corrupto")
        # Reproduce the observed 265-character temporary path, regardless of
        # runner location. A longer runner also remains a valid regression.
        parent_length = 265 - (1 + len("."+evidence_name+".") + 8 + 4)
        extra = max(1, parent_length-len(str(self.base))-1)
        root = self.base/("r"*extra)
        old_temporary = root/("."+evidence_name+"."+"x"*8+".tmp")
        self.assertGreaterEqual(len(str(old_temporary)), 265)
        self.call("inicializar", 10000, root=root)
        self.call("acreditar_dias", [fixtures.rates()[0]], root=root)
        return root, evidence_name

    def test_cache_corrupta_ruta_observada_sin_amplificar_temporales(self):
        root, name = self.long_root()
        backup = (root/(db.FILES[0]+".bak")).read_bytes()
        before = self.call("inspeccionar", root=root)
        (root/db.FILES[0]).write_bytes(b"corrupto")
        original = tempfile.NamedTemporaryFile
        created = []
        def bounded(*args, **kwargs):
            f = original(*args, **kwargs)
            created.append(Path(f.name))
            return f
        with patch.object(tempfile, "NamedTemporaryFile", side_effect=bounded):
            self.call("asegurar_proyecciones", root=root)
        self.assertTrue(created)
        self.assertTrue(all(len(p.name) <= 16 for p in created))
        self.assertEqual((root/name).read_bytes(), b"corrupto")
        self.assertEqual((root/(db.FILES[0]+".bak")).read_bytes(), backup)
        self.assertEqual(self.call("inspeccionar", root=root), before)
        self.assertEqual(json.loads((root/db.FILES[0]).read_bytes()), before["state"])
        self.assertFalse(list(root.glob("*.tmp")))

    def test_fallo_replace_preserva_sqlite_backup_y_evidencia(self):
        root, name = self.long_root()
        backup_path = root/(db.FILES[0]+".bak")
        backup = backup_path.read_bytes()
        authority = (root/db.DB_NAME).read_bytes()
        before = self.call("inspeccionar", root=root)
        (root/db.FILES[0]).write_bytes(b"corrupto")
        replace = os.replace
        def fail(source, target):
            # Comparación por ruta real: el libro resuelve las rutas y el temporal puede llegar con nombre corto 8.3
            # (p. ej. C:\Users\RUNNER~1 en GitHub Actions).
            if os.path.normcase(os.path.realpath(target)) == os.path.normcase(os.path.realpath(root/db.FILES[0])):
                raise OSError("replace injected")
            return replace(source, target)
        with patch.object(db.os, "replace", side_effect=fail):
            with self.assertRaises(OSError): self.call("leer_estado", root=root)
        self.assertEqual((root/name).read_bytes(), b"corrupto")
        self.assertEqual((root/db.FILES[0]).read_bytes(), b"corrupto")
        self.assertEqual(backup_path.read_bytes(), backup)
        self.assertEqual((root/db.DB_NAME).read_bytes(), authority)
        self.assertEqual(self.call("inspeccionar", root=root), before)
        self.assertFalse(list(root.glob("*.tmp")))
        self.call("asegurar_proyecciones", root=root)
        self.assertEqual(backup_path.read_bytes(), backup)

    def test_fallo_evidencia_bloquea_reemplazo_y_conserva_fuente(self):
        root, _ = self.long_root()
        backup = (root/(db.FILES[0]+".bak")).read_bytes()
        before = self.call("inspeccionar", root=root)
        (root/db.FILES[0]).write_bytes(b"corrupto")
        with patch.object(db, "_atomic_bytes", side_effect=OSError("evidence injected")):
            with self.assertRaises(OSError): self.call("leer_estado", root=root)
        self.assertEqual((root/db.FILES[0]).read_bytes(), b"corrupto")
        self.assertEqual((root/(db.FILES[0]+".bak")).read_bytes(), backup)
        self.assertEqual(self.call("inspeccionar", root=root), before)
        self.assertFalse(list(root.glob("*.tmp")))

    def test_temporales_cortos_huerfanos_bloquean_reinicializacion(self):
        for prefix in (".ps-", ".pa-", "."+db.FILES[0]+"."):
            with self.subTest(prefix=prefix):
                root = self.base/("orphan-"+prefix.replace(".", "").replace("-", ""))
                root.mkdir()
                evidence = root/(prefix+"orphan.tmp")
                evidence.write_bytes(b"previous evidence")
                with contexto_datos(root):
                    with self.assertRaises(store.EstadoInvalidoError):
                        store.cargar_estado_estricto(root/db.FILES[0], db.estado_inicial)
                    with self.assertRaises(store.EstadoInvalidoError):
                        db.Libro(root).inicializar()
                self.assertEqual(evidence.read_bytes(), b"previous evidence")
                self.assertFalse((root/db.FILES[0]).exists())
                self.assertFalse((root/db.DB_NAME).exists())
