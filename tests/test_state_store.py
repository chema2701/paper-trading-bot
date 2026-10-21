"""Pruebas de almacenamiento: solo estados sintéticos y TemporaryDirectory."""

import copy
import importlib
import json
import os
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import patch

from execution import state_store as store
from execution.ledger import Libro, AutoridadError
from execution.accounting_lock import contexto_datos, ContextoContableError


def estado_sintetico(cash=123.45678901):
    return {
        "cash": cash, "posiciones": {"SPY": 2.1234, "QQQ": 0},
        "ultima_actualizacion": "2026-10-19 09:40:08.798178-04:00",
        "ultima_semana_rebalanceada": "2026-10-16",
        "ultima_exposicion_objetivo": 1.0,
        "orden_pendiente": None,
        "ultima_fecha_rendimiento_cash": "2026-10-20",
    }


class AlmacenamientoTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "paper_portfolio.json"
        self.backup = store.ruta_respaldo(self.path)
        self.old = estado_sintetico()
        self.new = estado_sintetico(234.56789012)

    def escribir(self, estado):
        self.path.write_text(json.dumps(estado, ensure_ascii=False), encoding="utf-8")

    def cargar(self, historicos=()):
        with contexto_datos(self.path.parent):
            return store.cargar_estado_estricto(self.path, lambda: estado_sintetico(10000), historicos)

    def guardar(self, ruta, estado, historicos=()):
        # Fixture: decidir el nuevo payload solo después de la lectura protegida.
        with contexto_datos(Path(ruta).parent):
            if not Path(ruta).exists():
                return store.cargar_estado_estricto(ruta, lambda: estado, historicos)
            actual = store.cargar_estado_estricto(ruta, lambda: None, historicos)
            actual.clear()
            actual.update(estado)
            return store.guardar_estado_atomico(ruta, actual, historicos)

    def assert_anterior_intacto(self, anterior, respaldo=None):
        self.assertEqual(self.path.read_bytes(), anterior)
        self.assertEqual(self.cargar(), self.old)
        if respaldo is not None:
            self.assertEqual(self.backup.read_bytes(), respaldo)

    def test_roundtrip_conserva_numeros_y_no_muta_entrada(self):
        self.old["extension"] = {"dato": [1, True, "á", None]}
        original = copy.deepcopy(self.old)
        self.guardar(self.path, self.old)
        self.assertEqual(self.cargar(), original)
        self.assertEqual(self.old, original)
        self.assertIs(type(self.cargar()["posiciones"]["QQQ"]), int)
        self.assertFalse(self.backup.exists())  # Primer estado: no hay anterior.

    def test_carga_metadato_opcional_solo_en_memoria(self):
        del self.old["ultima_actualizacion"]
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        self.assertIsNone(self.cargar()["ultima_actualizacion"])
        self.assertEqual(self.path.read_bytes(), anterior)
        self.assertNotIn("ultima_actualizacion", self.old)
        self.assertFalse(self.backup.exists())

    def test_cada_campo_obligatorio_ausente_es_error(self):
        for campo in store.CAMPOS_OBLIGATORIOS:
            with self.subTest(campo=campo):
                incompleto = copy.deepcopy(self.old)
                del incompleto[campo]
                self.escribir(incompleto)
                anterior = self.path.read_bytes()
                with self.assertRaisesRegex(store.EstadoInvalidoError, campo):
                    self.cargar()
                self.assertEqual(self.path.read_bytes(), anterior)
                self.assertFalse(self.backup.exists())

    def test_documentos_invalidos_no_se_reparan(self):
        base = json.dumps(self.old)
        documentos = ["", "  \n", "{", "null", "[]", "{}", "42", "\ufeff" + base,
                      base.replace('123.45678901', 'NaN'),
                      base.replace('123.45678901', 'Infinity'),
                      base.replace('123.45678901', '-Infinity'),
                      base.replace('123.45678901', '1e309'),
                      base.replace('"cash":', '"cash": 10, "cash":'),
                      base.replace('"SPY":', '"SPY": 99, "SPY":')]
        for texto in documentos:
            with self.subTest(texto=texto):
                self.path.write_text(texto, encoding="utf-8")
                anterior = self.path.read_bytes()
                with self.assertRaises(store.EstadoInvalidoError):
                    self.cargar()
                self.assertEqual(self.path.read_bytes(), anterior)
        self.path.write_bytes(b'\xff')
        with self.assertRaises(store.EstadoInvalidoError):
            self.cargar()

    def test_rechaza_tipos_numeros_y_controles_invalidos(self):
        mutaciones = []
        for valor in [None, True, False, "10", [], {}, -0.01, float("nan"), float("inf"), -float("inf"), 10**400]:
            mutaciones.append(("cash", valor))
        for valor in [[], None, {"": 1}, {" SPY": 1}, {"SPY": True}, {"SPY": -1}, {"SPY": "2"}, {"SPY": float("inf")}]:
            mutaciones.append(("posiciones", valor))
        for valor in [-0.1, 1.01, True, "0.5", float("nan")]:
            mutaciones.append(("ultima_exposicion_objetivo", valor))
        for campo in ["ultima_semana_rebalanceada", "ultima_fecha_rendimiento_cash"]:
            for valor in [True, 20261016, "2026-02-30", "20261016", "ayer"]:
                mutaciones.append((campo, valor))
        mutaciones += [("ultima_actualizacion", 42), ("ultima_actualizacion", "ayer"),
                       ("orden_pendiente", []), ("orden_pendiente", {})]
        for campo, valor in mutaciones:
            with self.subTest(campo=campo, valor=repr(valor)):
                dato = copy.deepcopy(self.old)
                dato[campo] = valor
                with self.assertRaises(store.EstadoInvalidoError):
                    store.validar_estado(dato)

    def test_orden_pendiente_valida_y_campos_invalidos(self):
        orden = {"ticker": "SPY", "semana": "2026-10-16", "fecha_senal": "2026-10-16",
                 "exposicion_objetivo": 0.5, "creada_en": "2026-10-19T09:30:00-04:00"}
        self.old["orden_pendiente"] = orden
        self.guardar(self.path, self.old)
        self.assertEqual(self.cargar(), self.old)
        for campo in orden:
            with self.subTest(ausente=campo):
                dato = copy.deepcopy(self.old)
                del dato["orden_pendiente"][campo]
                with self.assertRaises(store.EstadoInvalidoError):
                    store.validar_estado(dato)
        for campo, valor in [("ticker", True), ("semana", "ayer"), ("fecha_senal", None),
                             ("exposicion_objetivo", True), ("exposicion_objetivo", 2),
                             ("creada_en", "2026-10-19T09:30:00")]:
            with self.subTest(campo=campo, valor=valor):
                dato = copy.deepcopy(self.old)
                dato["orden_pendiente"][campo] = valor
                with self.assertRaises(store.EstadoInvalidoError):
                    store.validar_estado(dato)

    def test_no_admite_coerciones_de_extensiones_o_ciclos(self):
        for extension in [{1: "dato"}, (1, 2), object(), float("nan")]:
            with self.subTest(extension=repr(extension)):
                dato = dict(self.old, extension=extension)
                with self.assertRaises(store.EstadoInvalidoError):
                    self.guardar(self.path, dato)
                self.assertFalse(self.path.exists())
        circular = dict(self.old)
        circular["extension"] = circular
        with self.assertRaises(store.EstadoInvalidoError):
            store.validar_estado(circular)

    def test_cero_y_limites_de_exposicion_son_validos(self):
        for exposicion in [None, 0, 1, 0.25]:
            dato = estado_sintetico(0)
            dato["ultima_exposicion_objetivo"] = exposicion
            self.assertEqual(store.validar_estado(dato), dato)

    def test_inicializacion_legitima_sin_historial(self):
        self.path = self.path.parent / "nuevo" / self.path.name
        esperado = estado_sintetico(10000)
        self.assertEqual(self.cargar(), esperado)
        self.assertEqual(self.cargar(), esperado)
        self.assertFalse(store.ruta_respaldo(self.path).exists())

    def test_estado_ausente_con_cualquier_historico_bloquea_inicializacion(self):
        for nombre in ["paper_trades.csv", "cash_interest.csv", "equity_history.csv"]:
            for contenido in ["", "fecha\n", "fecha\n2026-10-01\n"]:
                with self.subTest(nombre=nombre, contenido=contenido):
                    historico = self.path.parent / nombre
                    historico.write_text(contenido, encoding="utf-8")
                    with self.assertRaises(store.EstadoInvalidoError):
                        self.cargar((historico,))
                    self.assertFalse(self.path.exists())
                    self.assertEqual(historico.read_text(encoding="utf-8"), contenido)
                    historico.unlink()

    def test_no_inicializa_si_hay_respaldo_o_temporal_huerfano(self):
        for nombre in [self.backup.name, f".{self.path.name}.huerfano.tmp"]:
            with self.subTest(nombre=nombre):
                evidencia = self.path.parent / nombre
                evidencia.write_text("contenido previo", encoding="utf-8")
                with self.assertRaises(store.EstadoInvalidoError):
                    self.cargar()
                self.assertFalse(self.path.exists())
                self.assertEqual(evidencia.read_text(encoding="utf-8"), "contenido previo")
                evidencia.unlink()

    def test_guardado_directo_tambien_bloquea_reinicializacion_con_historial(self):
        historico = self.path.parent / "paper_trades.csv"
        historico.touch()
        with self.assertRaises(store.EstadoInvalidoError):
            self.guardar(self.path, self.old, (historico,))
        self.assertFalse(self.path.exists())

    def test_guardado_invalido_preserva_destino_y_backup(self):
        self.escribir(self.old)
        self.backup.write_text(json.dumps(estado_sintetico(90)), encoding="utf-8")
        anterior, previo = self.path.read_bytes(), self.backup.read_bytes()
        with self.assertRaises(store.EstadoInvalidoError):
            self.guardar(self.path, dict(self.new, cash=-1))
        self.assert_anterior_intacto(anterior, previo)

    def test_destino_corrupto_no_contamina_respaldo_valido(self):
        self.path.write_text("{corrupto", encoding="utf-8")
        self.backup.write_text(json.dumps(self.old), encoding="utf-8")
        previo = self.backup.read_bytes()
        with self.assertRaises(store.EstadoInvalidoError):
            self.guardar(self.path, self.new)
        self.assertEqual(self.path.read_text(encoding="utf-8"), "{corrupto")
        self.assertEqual(self.backup.read_bytes(), previo)
        with self.assertRaises(store.EstadoInvalidoError):
            self.cargar()  # Nunca restaura la copia automáticamente.

    def test_respaldo_anterior_valido_y_recuperable(self):
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        self.guardar(self.path, self.new)
        self.assertEqual(self.cargar(), self.new)
        self.assertEqual(self.backup.read_bytes(), anterior)
        with contexto_datos(self.backup.parent):
            self.assertEqual(store.cargar_estado_estricto(self.backup, lambda: None), self.old)
        self.guardar(self.path, estado_sintetico(345))
        self.assertEqual(json.loads(self.backup.read_bytes()), self.new)

    def test_fallo_escritura_parcial_preserva_ultimo_valido(self):
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        def fallo(archivo, contenido):
            archivo.write(contenido[:12])
            raise OSError("disco lleno simulado")
        with patch.object(store, "_escribir_y_sincronizar", side_effect=fallo):
            with self.assertRaisesRegex(store.PersistenciaEstadoError, "disco lleno"):
                self.guardar(self.path, self.new)
        self.assert_anterior_intacto(anterior)
        self.assertFalse(list(self.path.parent.glob("*.tmp")))

    def test_fallo_fsync_en_cada_temporal_preserva_destino(self):
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        real = store.os.fsync
        for numero in [1, 2]:
            contador = 0
            def fallo(fd):
                nonlocal contador
                contador += 1
                if contador == numero:
                    raise OSError("fsync simulado")
                return real(fd)
            with self.subTest(temporal=numero), patch.object(store.os, "fsync", side_effect=fallo):
                with self.assertRaisesRegex(store.PersistenciaEstadoError, "fsync"):
                    self.guardar(self.path, self.new)
            self.assert_anterior_intacto(anterior)

    def test_fallo_replace_en_backup_y_destino_preserva_destino(self):
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        real = store.os.replace
        for destino in [self.backup, self.path]:
            def fallo(src, dst):
                if Path(dst) == destino:
                    raise PermissionError("archivo bloqueado simulado")
                return real(src, dst)
            with self.subTest(destino=destino.name), patch.object(store.os, "replace", side_effect=fallo):
                with self.assertRaisesRegex(store.PersistenciaEstadoError, "bloqueado"):
                    self.guardar(self.path, self.new)
            self.assert_anterior_intacto(anterior)
        self.assertEqual(self.backup.read_bytes(), anterior)

    def test_interrupcion_antes_replace_conserva_ambas_versiones_validas(self):
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        real = store.os.replace
        def interrupcion(src, dst):
            if Path(dst) == self.path:
                raise KeyboardInterrupt("interrupción simulada")
            return real(src, dst)
        with patch.object(store.os, "replace", side_effect=interrupcion):
            with self.assertRaises(KeyboardInterrupt):
                self.guardar(self.path, self.new)
        self.assert_anterior_intacto(anterior, anterior)

    def test_temporales_mismo_directorio_sincronizados_y_validados(self):
        self.escribir(self.old)
        real_replace = store.os.replace
        destinos = []
        def observar(src, dst):
            self.assertEqual(Path(src).parent, self.path.parent)
            store.validar_estado(json.loads(Path(src).read_bytes()))
            destinos.append(Path(dst))
            return real_replace(src, dst)
        with patch.object(store.os, "replace", side_effect=observar), patch.object(store.os, "fsync", wraps=os.fsync) as sync:
            self.guardar(self.path, self.new)
        self.assertEqual(sync.call_count, 2)
        self.assertEqual(destinos, [self.backup, self.path])

    def test_corrupcion_del_temporal_se_detecta_antes_de_reemplazar(self):
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        real = store._escribir_y_sincronizar
        def corromper(archivo, contenido):
            real(archivo, b"{incompleto")
        with patch.object(store, "_escribir_y_sincronizar", side_effect=corromper):
            with self.assertRaises(store.EstadoInvalidoError):
                self.guardar(self.path, self.new)
        self.assert_anterior_intacto(anterior)

    def test_temporal_valido_pero_distinto_tambien_se_rechaza(self):
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        real = store._escribir_y_sincronizar
        def cambiar(archivo, contenido):
            real(archivo, json.dumps(estado_sintetico(999)).encode())
        with patch.object(store, "_escribir_y_sincronizar", side_effect=cambiar):
            with self.assertRaisesRegex(store.EstadoInvalidoError, "no coincide"):
                self.guardar(self.path, self.new)
        self.assert_anterior_intacto(anterior)

    def test_error_lectura_no_se_interpreta_como_instalacion_nueva(self):
        self.escribir(self.old)
        with patch.object(Path, "read_bytes", side_effect=PermissionError("lectura bloqueada")):
            with self.assertRaisesRegex(store.PersistenciaEstadoError, "lectura bloqueada"):
                self.cargar()

    def test_fallo_flush_y_escritura_corta_son_explicitos(self):
        from unittest.mock import Mock
        archivo = Mock()
        archivo.write.return_value = 2
        with self.assertRaisesRegex(OSError, "incompleta"):
            store._escribir_y_sincronizar(archivo, b"abc")
        archivo.flush.assert_not_called()
        archivo.write.return_value = 3
        archivo.flush.side_effect = OSError("flush falló")
        with self.assertRaisesRegex(OSError, "flush falló"):
            store._escribir_y_sincronizar(archivo, b"abc")

    def test_primera_escritura_fallida_no_publica_estado(self):
        with patch.object(store.os, "fsync", side_effect=OSError("fsync falló")):
            with self.assertRaises(store.PersistenciaEstadoError):
                self.cargar()
        self.assertFalse(self.path.exists())
        self.assertFalse(self.backup.exists())

    def test_backup_corrupto_solo_se_sustituye_por_anterior_validado(self):
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        self.backup.write_text("corrupto", encoding="utf-8")
        self.guardar(self.path, self.new)
        self.assertEqual(self.backup.read_bytes(), anterior)
        self.assertEqual(self.cargar(), self.new)

    def test_fallo_limpieza_no_oculta_el_error_principal(self):
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        real_unlink = Path.unlink
        def fallo_limpieza(path, *args, **kwargs):
            if path.suffix == ".tmp":
                raise PermissionError("limpieza bloqueada")
            return real_unlink(path, *args, **kwargs)
        with patch.object(store.os, "fsync", side_effect=OSError("fsync original")), \
                patch.object(Path, "unlink", fallo_limpieza):
            with self.assertRaisesRegex(store.PersistenciaEstadoError, "fsync original") as caught:
                self.guardar(self.path, self.new)
        self.assertIn("limpieza bloqueada", " ".join(caught.exception.__notes__))
        self.assert_anterior_intacto(anterior)

    def test_no_restaura_backup_si_el_destino_desaparecio(self):
        self.backup.write_text(json.dumps(self.old), encoding="utf-8")
        antes = self.backup.read_bytes()
        with self.assertRaises(store.EstadoInvalidoError):
            self.cargar()
        with self.assertRaises(store.EstadoInvalidoError):
            self.guardar(self.path, self.new)
        self.assertFalse(self.path.exists())
        self.assertEqual(self.backup.read_bytes(), antes)

    def test_error_al_inspeccionar_directorio_bloquea_inicializacion(self):
        with patch.object(store.os, "scandir", side_effect=PermissionError("directorio inaccesible")):
            with self.assertRaisesRegex(store.PersistenciaEstadoError, "directorio inaccesible"):
                self.cargar()
        self.assertFalse(self.path.exists())

    @unittest.skipUnless(os.name == "nt", "Prueba de bloqueo de archivo de Windows")
    def test_archivo_bloqueado_real_en_windows(self):
        import ctypes
        from ctypes import wintypes
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        crear = kernel.CreateFileW
        crear.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                          wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE]
        crear.restype = wintypes.HANDLE
        cerrar = kernel.CloseHandle
        cerrar.argtypes = [wintypes.HANDLE]
        cerrar.restype = wintypes.BOOL
        self.escribir(self.old)
        anterior = self.path.read_bytes()
        # Permite lectura, pero impide eliminar/reemplazar el destino sintético.
        handle = crear(str(self.path), 0x80000000, 1, None, 3, 0x80, None)
        if handle == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            with self.assertRaises(store.PersistenciaEstadoError):
                self.guardar(self.path, self.new)
            self.assert_anterior_intacto(anterior, anterior)
        finally:
            cerrar(handle)


class IntegracionPaperEngineTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Inspeccionados previamente: __init__ vacíos; paper_engine solo define
        # funciones/constantes. Se impide importar pandas/yfinance o consultar tasas.
        mercado = types.ModuleType("data.market_data")
        def prohibido(*args, **kwargs):
            raise AssertionError("No se permiten consultas de mercado")
        mercado.obtener_tasa_tbill = prohibido
        mercado.obtener_tasas_tbill_desde = prohibido
        with patch.dict("sys.modules", {"data.market_data": mercado}):
            cls.engine = importlib.import_module("execution.paper_engine")

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.logs = Path(self.tmp.name) / "logs"
        self.path = self.logs / "paper_portfolio.json"
        patches = {"LOGS_DIR": self.logs, "ESTADO_PATH": self.path,
                   "TRADES_PATH": self.logs / "paper_trades.csv",
                   "CASH_INTEREST_PATH": self.logs / "cash_interest.csv"}
        self.patcher = patch.multiple(self.engine, **patches)
        self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.contexto = self.engine.ciclo_contable()
        self.contexto.__enter__()
        self.addCleanup(self.contexto.__exit__, None, None, None)
        if self._testMethodName not in {"test_capital_inicial_invalido_no_crea_archivos", "test_los_tres_historiales_impiden_recrear_cash"}:
            Libro(self.logs).inicializar(10000)

    def test_interfaces_existentes_inicializan_y_guardan_en_rutas_aisladas(self):
        inicial = self.engine.cargar_estado(10000)
        self.assertEqual(inicial, self.engine.crear_estado_inicial(10000))
        self.assertIsNone(self.engine.guardar_estado(inicial))
        self.assertEqual(self.engine.cargar_estado(), inicial)
        self.assertTrue(store.ruta_respaldo(self.path).exists())

    def test_los_tres_historiales_impiden_recrear_cash(self):
        for nombre in ["paper_trades.csv", "cash_interest.csv", "equity_history.csv"]:
            with self.subTest(nombre=nombre):
                self.logs.mkdir(exist_ok=True)
                historico = self.logs / nombre
                historico.touch()
                with self.assertRaises(AutoridadError):
                    self.engine.cargar_estado()
                with self.assertRaises(ContextoContableError):
                    self.engine.guardar_estado(estado_sintetico())
                self.assertFalse(self.path.exists())
                historico.unlink()

    def test_capital_inicial_invalido_no_crea_archivos(self):
        for capital in [-1, float("nan"), float("inf")]:
            with self.subTest(capital=capital):
                with self.assertRaises(store.EstadoInvalidoError):
                    Libro(self.logs).inicializar(capital)
                self.assertFalse(self.path.exists())


if __name__ == "__main__":
    unittest.main()
