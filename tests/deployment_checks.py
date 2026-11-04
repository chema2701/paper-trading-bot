"""Focused deployment checks; synthetic files only, no market/task/bot execution."""
import copy
import json
import socket
import sqlite3
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

repository,sandbox,identity_path = (Path(p).resolve() for p in sys.argv[1:4])
sandbox.mkdir(parents=True,exist_ok=False)
sys.path[:0]=[str(repository),str(repository/"tests")]
from test_isolation import instalar_aislamiento
instalar_aislamiento(repository,sandbox)
from deployment import preflight, migrate
from execution import ledger as db
from execution.accounting_lock import contexto_datos
import test_transactions as fixtures


class DeploymentChecks(unittest.TestCase):
    def setUp(self):
        self.base=sandbox/self._testMethodName
        self.base.mkdir()
        self.root=self.base/"release"
        self.root.mkdir()
        self.identity=json.loads(identity_path.read_text(encoding="utf-8"))
        names=["main.py","run_bot.ps1","deployment/__init__.py","deployment/preflight.py",
               "deployment/migrate.py","deployment/launcher-core.ps1"]
        names += [p.relative_to(repository).as_posix() for p in (repository/"execution").glob("*.py")]
        self.hashes={}
        for name in names:
            path=self.root/name
            path.parent.mkdir(parents=True,exist_ok=True)
            data=(repository/name).read_bytes()
            path.write_bytes(data); self.hashes[name]=preflight.sha(data)
        self.manifest=dict(format=1,planned_root=str(self.root),data_root=str(self.root/"logs"),
            log_path=str(self.root/"logs/runtime.log"),interpreter=self.identity,files=self.hashes)
        self.manifest_path=self.root/"runtime-manifest.json"
        self.save_manifest()
        self.binding_path=self.root/"candidate-activation.json"
        self.window_path=self.base/"window.json"
        task=self.base/"task.xml";task.write_text("<synthetic-task/>")
        processes=self.base/"processes.json";processes.write_text('{"simulation":true}')
        self.attestation=dict(user_authorized=True,task_disabled_verified=True,no_writers_verified=True,
            operator="synthetic-test",authorization_reference="SYNTHETIC ONLY",
            checked_at_utc="2026-11-04T00:00:00+00:00",task_name="\\Trading Bot Paper",
            task_xml_path=str(task),process_evidence_path=str(processes))
        self.window_path.write_text(json.dumps(self.attestation))
        self.root_patch=patch.object(migrate,"ROOT",self.root)
        self.root_patch.start();self.addCleanup(self.root_patch.stop)

    def save_manifest(self):
        self.manifest_path.write_text(json.dumps(self.manifest),encoding="utf-8")

    def staged(self):
        source,_=fixtures.TransaccionesTests.legacy(self)
        original={n:(source/n).read_bytes() for n in db.FILES}
        operation=self.base/"operation"
        result=migrate.stage(source,operation,self.window_path)
        self.assertEqual({n:(source/n).read_bytes() for n in db.FILES},original)
        return source,operation,result

    def test_no_authority_cannot_start_and_no_logs_created(self):
        preflight.verify_release(self.manifest_path)
        with self.assertRaises(ValueError):
            preflight.check(self.manifest_path,self.binding_path)
        self.assertFalse((self.root/"logs").exists())

    def test_moved_root_is_rejected(self):
        self.manifest["planned_root"]=str(self.base/"another")
        self.save_manifest()
        with self.assertRaises(ValueError): preflight.verify_release(self.manifest_path)

    def test_wrong_log_or_data_root_rejected(self):
        for key in ("data_root","log_path"):
            with self.subTest(key=key):
                before=self.manifest[key]
                self.manifest[key]=str(self.base/"outside")
                self.save_manifest()
                with self.assertRaises(ValueError): preflight.verify_release(self.manifest_path)
                self.manifest[key]=before

    def test_modified_or_extra_code_rejected(self):
        path=self.root/"main.py"; original=path.read_bytes()
        path.write_bytes(original+b"\n# altered")
        with self.assertRaises(ValueError): preflight.verify_release(self.manifest_path)
        path.write_bytes(original)
        (self.root/"unexpected.py").write_text("pass")
        with self.assertRaises(ValueError): preflight.verify_release(self.manifest_path)

    def test_interpreter_and_dependency_changes_rejected(self):
        for key in ("version","python_sha256","base_python_sha256","venv_config_sha256"):
            with self.subTest(key=key):
                original=self.manifest["interpreter"][key]
                self.manifest["interpreter"][key]="wrong"
                self.save_manifest()
                with self.assertRaises(ValueError): preflight.verify_release(self.manifest_path)
                self.manifest["interpreter"][key]=original
        self.manifest["interpreter"]["packages"]["pandas"]="0.0"
        self.save_manifest()
        with self.assertRaises(ValueError): preflight.verify_release(self.manifest_path)

    def test_stage_reconciles_reimports_and_restores_synthetic_capture(self):
        _,operation,result=self.staged()
        self.assertTrue(result["snapshots_preserved"])
        self.assertEqual(result["receipt"]["snapshots_con_diferencia_temporal"],["2026-10-20"])
        self.assertEqual(migrate.snapshot(operation/"restaurado"),result["baseline"])
        self.assertFalse((self.root/"logs").exists())
        self.assertEqual(result["baseline"]["info"]["counts"]["interests"],1)

    def test_install_current_backup_binds_authority_and_passes_preflight(self):
        _,operation,result=self.staged()
        info=migrate.install(operation,self.window_path)
        self.assertEqual(info,result["baseline"]["info"])
        self.assertEqual(preflight.check(self.manifest_path,self.binding_path),info)
        binding=json.loads(self.binding_path.read_text())
        self.assertEqual(binding["wallet_uuid"],result["baseline"]["wallet"]["uuid"])

    def test_wrong_uuid_marker_and_release_binding_rejected(self):
        _,operation,_=self.staged()
        migrate.install(operation,self.window_path)
        good=json.loads(self.binding_path.read_text())
        for key in ("wallet_uuid","fingerprint","release_manifest_sha256","data_root"):
            with self.subTest(key=key):
                self.binding_path.write_text(json.dumps(dict(good,**{key:"wrong"})))
                with self.assertRaises(ValueError):
                    preflight.check(self.manifest_path,self.binding_path)
        self.binding_path.write_text(json.dumps(good))
        (self.root/"logs/.paper-authority.json").write_text('{"format":1,"uuid":"wrong"}')
        with self.assertRaises(ValueError): preflight.check(self.manifest_path,self.binding_path)

    def test_changed_source_stops_installation(self):
        source,operation,_=self.staged()
        path=source/db.FILES[0]
        path.write_bytes(path.read_bytes()+b"\n")
        with self.assertRaises(ValueError): migrate.install(operation,self.window_path)
        self.assertFalse((self.root/"logs").exists())

    def test_existing_logs_or_binding_are_never_overwritten(self):
        _,operation,_=self.staged()
        (self.root/"logs").mkdir()
        sentinel=self.root/"logs/sentinel"
        sentinel.write_text("preserve")
        with self.assertRaises(ValueError): migrate.install(operation,self.window_path)
        self.assertEqual(sentinel.read_text(),"preserve")

    def test_quiescence_attestation_is_required_hashes_are_not_proof(self):
        source,_=fixtures.TransaccionesTests.legacy(self)
        for key in ("user_authorized","task_disabled_verified","no_writers_verified"):
            with self.subTest(key=key):
                self.window_path.write_text(json.dumps(dict(self.attestation,**{key:False})))
                with self.assertRaises(ValueError):
                    migrate.stage(source,self.base/("blocked-"+key),self.window_path)
                self.assertFalse((self.base/("blocked-"+key)).exists())

    def test_rollback_requires_identical_authority_and_blocks_new_events(self):
        _,operation,_=self.staged()
        migrate.install(operation,self.window_path)
        self.assertTrue(migrate.rollback_eligibility(operation)["unchanged_authority"])
        with contexto_datos(self.root/"logs"):
            book=db.Libro(self.root/"logs")
            book.crear_orden(fixtures.intent("2026-10-23"),"synthetic-new")
            book.confirmar_orden("synthetic-new",110,"2026-10-26")
        with self.assertRaises(ValueError): migrate.rollback_eligibility(operation)

    def test_linked_log_paths_are_rejected_before_launch(self):
        _,operation,_=self.staged()
        migrate.install(operation,self.window_path)
        path=self.root/"logs/runtime.log"
        path.write_text("synthetic")
        original=Path.is_symlink
        with patch.object(Path,"is_symlink",lambda p: p==path or original(p)):
            with self.assertRaises(ValueError):
                preflight.check(self.manifest_path,self.binding_path)

    def test_existing_sqlite_or_marker_source_blocks_legacy_migration(self):
        source,_=fixtures.TransaccionesTests.legacy(self)
        for name in (db.DB_NAME, ".paper-authority.json"):
            with self.subTest(name=name):
                evidence=source/name
                evidence.write_bytes(b"existing authority evidence")
                with self.assertRaises(ValueError):
                    migrate.stage(source,self.base/("blocked-"+name),self.window_path)
                self.assertEqual(evidence.read_bytes(),b"existing authority evidence")
                evidence.unlink()

    def test_network_blocked_and_no_bot_imported(self):
        with socket.socket() as connection:
            with self.assertRaises(PermissionError): connection.connect(("127.0.0.1",9))
        self.assertNotIn("main",sys.modules)
        self.assertNotIn("yfinance",sys.modules)


result=unittest.TextTestRunner(verbosity=2,stream=sys.stdout).run(
    unittest.defaultTestLoader.loadTestsFromTestCase(DeploymentChecks))
summary=dict(tests=result.testsRun,failures=len(result.failures),errors=len(result.errors),
    skipped=len(result.skipped),synthetic_only=True,network_blocked=True,bot_executed=False)
(sandbox/"resultado.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
print(json.dumps(summary))
sys.exit(0 if result.wasSuccessful() else 1)
