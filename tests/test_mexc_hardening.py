"""Fixes found in the owner's LIVE session and the closing checks: unsellable spot residue, audit-event dedupe, EOL-insensitive code
fingerprint, learning loop gating/status/recovery in a real separate process, production criteria untouched, publish != select,
disconnection and recovery of the valuation."""
import json
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

from integrated.launcher import code_fingerprint
from mexc import candidate, learning, neural, trainer
from mexc.rules import RuleError
from test_mexc_neural import T0, write_bars
from test_mexc_neural_live import VERSION, make_package
from test_mexc_terminal import TerminalBase, bulk_requests, funding, write_day

D = Decimal
HERE = Path(__file__).resolve().parent


class DustTests(TerminalBase):
    config = dict(TerminalBase.config, max_open_positions=1, max_hold_minutes=3,
                  spot=dict(enabled=True, symbols=['ETHUSDT']), futures=dict(enabled=True, symbols=['BTC_USDT'], leverage=3, allow_short=True))

    def make_dust(self, s):
        engine = s.engines['spot']
        qty = engine.book.db.execute("SELECT qty FROM lots WHERE symbol='ETHUSDT'").fetchone()[0]
        keep = D('0.0001')
        sell = D(qty) - keep
        self.assertGreater(sell, 0)
        s.order('spot', 'sell-most-manual-000001', dict(symbol='ETHUSDT', side='SELL', type='MARKET', quantity=str(sell)))
        return keep

    def test_unsellable_residue_is_not_retried_spams_nothing_and_does_not_block_limits(self):
        s = self.service()
        self.tick(s)
        self.assertTrue(s.engines['spot'].open_positions(), 'spot ETH entry')
        s.engines['futures'].venue  # noqa: B018 - engine exists
        keep = self.make_dust(s)
        engine = s.engines['spot']
        self.assertTrue(s._is_dust('spot', engine, 'ETHUSDT'))
        before = len(engine.book.intents(limit=500))
        events_before = engine.book.db.execute("SELECT COUNT(*) FROM events WHERE kind='exit_decision'").fetchone()[0]
        for _ in range(12):                          # well past max_hold_minutes: the time exit would be attempted every cycle
            self.tick(s, 20)
        self.assertEqual(len(engine.book.intents(limit=500)), before, 'No order is attempted for an unsellable residue')
        self.assertEqual(engine.book.db.execute("SELECT COUNT(*) FROM events WHERE kind='exit_decision'").fetchone()[0], events_before,
                         'No repeated audit events')
        s._exits('spot', engine, s.clock())
        decision = s.decisions['spot']['ETHUSDT']
        self.assertEqual(decision['decision'], 'residuo no vendible')
        self.assertIn('no se puede vender', decision['reasons'][0])
        self.assertEqual(s._active('spot', engine), [])
        # the residue stays in the books and in the equity, flagged in the position table and in the assets table
        summ, rows = s.state()['portfolio']['summary'], s.state()['portfolio']['positions']
        row = next(r for r in rows if r['symbol'] == 'ETHUSDT')
        self.assertTrue(row['dust'])
        self.assertEqual(float(row['qty']), float(keep))
        self.assertTrue(summ['accounting_ok'])
        self.assertEqual(next(a for a in s.assets() if a['symbol'] == 'ETHUSDT')['status'], 'residuo no vendible')
        # global limit is 1: the residue does not count, so the futures entry was allowed
        self.assertTrue(any(p['symbol'] == 'BTC_USDT' for p in s.engines['futures'].open_positions()) or
                        s.state()['markets']['futures']['decisions']['BTC_USDT']['decision'] != 'bloqueada')

    def test_decision_events_are_written_once_per_request(self):
        s = self.service()
        self.tick(s)
        engine = s.engines['futures']
        for _ in range(5):
            s._decision_event(engine, 'exit_decision', 'exit-test-request-0001', s.clock(), symbol='BTC_USDT', reason='time')
        self.assertEqual(engine.book.db.execute("SELECT COUNT(*) FROM events WHERE kind='exit_decision'").fetchone()[0], 1)


class FingerprintTests(unittest.TestCase):
    def test_line_endings_do_not_change_the_code_fingerprint_but_content_does(self):
        with tempfile.TemporaryDirectory() as a, tempfile.TemporaryDirectory() as b:
            for root, eol in ((Path(a), '\r\n'), (Path(b), '\n')):
                (root / 'mexc').mkdir()
                (root / 'mexc' / 'x.py').write_bytes(f'def f():{eol}    return 1{eol}'.encode())
            self.assertEqual(code_fingerprint(a), code_fingerprint(b))
            (Path(b) / 'mexc' / 'x.py').write_bytes(b'def f():\n    return 2\n')
            self.assertNotEqual(code_fingerprint(a), code_fingerprint(b))


class ProductionCriteriaTests(unittest.TestCase):
    def test_production_constants_are_the_declared_ones(self):
        self.assertEqual((trainer.MIN_TEST_ROWS, trainer.MIN_VALIDATION_ROWS, trainer.MIN_SEALED_TRADES, trainer.SEALED_MIN_T),
                         (3000, 2000, 30, 1.0))
        self.assertEqual((candidate.MIN_SIGNALS, neural.MIN_TRAIN_ROWS, neural.MIN_DAYS), (50, 20_000, 7))
        self.assertEqual(trainer.MIN_SYMBOL_BARS, dict(futures=10_080, spot=2_000))
        source = Path(trainer.__file__).read_text(encoding='utf-8')
        self.assertNotIn('DEMOSTRACION', source)
        self.assertEqual(learning.DEFAULTS['min_interval_hours'], 6)


class LearningLoopBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.data, self.models, self.learn = self.root / 'data', self.root / 'models', self.root / 'learning'
        for p in (patch.object(neural, 'MIN_TRAIN_ROWS', 800), patch.object(neural, 'MIN_DAYS', 1), patch.object(trainer, 'MIN_TEST_ROWS', 600),
                  patch.object(trainer, 'MIN_VALIDATION_ROWS', 500), patch.dict(trainer.MIN_SYMBOL_BARS, dict(futures=1000, spot=1000))):
            p.start()
            self.addCleanup(p.stop)
        self.symbols = ['BTC_USDT', 'SOL_USDT']
        for k, sym in enumerate(self.symbols):
            write_bars(self.data, 'futures', 'backfill', sym, 4000, seed=11 + k)
        funding(self.data, self.symbols)
        self.now = datetime(2026, 11, 19, 18, tzinfo=timezone.utc)
        self.obs = dict(futures=self.symbols, spot=[])

    def manager(self, **kw):
        return learning.LearningManager(self.learn, self.data, self.models, lambda: self.now, spawn=kw.pop('spawn', False), **kw)

    def wait(self, mgr, seconds=240):
        import subprocess
        end = datetime.now().timestamp() + seconds
        while mgr.job is not None and datetime.now().timestamp() < end:
            job = mgr.job
            if job.get('proc'):
                try:
                    job['proc'].wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
            else:
                job['thread'].join(1)
            mgr.step(self.now, self.obs)
        self.assertIsNone(mgr.job)


class LearningStatusAndRecoveryTests(LearningLoopBase):
    def test_gate_status_reasons_and_legacy_test_registered(self):
        make_package(self.models, dict(long_net=None, short_net=None))           # an evaluated legacy package
        manifest_path = self.models / 'futures' / VERSION / 'manifest.json'
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        manifest['provenance'] = dict(BTC_USDT=dict(last='2026-11-19T15:33:00+00:00'))
        manifest_path.write_text(json.dumps(manifest), encoding='utf-8')
        mgr = self.manager()
        ledger = json.loads((self.learn / 'examined.json').read_text(encoding='utf-8'))
        self.assertIn('legacy:', ledger['futures']['version'], 'Tests examined before the ledger existed are registered on start-up')
        mgr.gate = lambda: False
        mgr.step(self.now, self.obs)
        self.assertTrue(mgr.state['phase'].startswith('en espera'))
        self.assertIn('Iniciar observación', mgr.state['wait_reason'])
        self.assertIsNone(mgr.job)
        mgr.gate = lambda: True
        mgr.step(self.now, self.obs)
        st = mgr.state['markets']['futures']
        self.assertEqual(st['state'], 'datos_insuficientes')
        self.assertIn('Datos nuevos', st['reason'])
        self.assertTrue(mgr.state['next_cycle_at'])
        self.assertEqual(mgr.view()['enabled'], True)

    def test_interrupted_run_is_recorded_and_its_consumed_test_is_never_reused(self):
        mgr = self.manager()
        folder = self.models / 'futures' / 'mexc-mlpcal-futures-20991231T000000Z'
        folder.mkdir(parents=True)
        (folder / 'selection.json').write_text(json.dumps(dict(dataset=dict(test_until_ms=T0 + 3000 * 60_000))), encoding='utf-8')
        (folder / 'sealed-test.json').write_text('{}', encoding='utf-8')          # evaluated, but the process died before the manifest
        mgr.state['running'] = dict(market='futures', started_at=self.now.isoformat())
        mgr._save()
        again = self.manager()
        self.assertEqual(again.state['last_run']['status'], 'interrumpido')
        self.assertIn('ya se había evaluado', again.state['last_run']['reason'])
        self.assertEqual(trainer.examined_until(self.learn, self.models, 'futures'), T0 + 3000 * 60_000)
        self.assertTrue((folder / 'INTERRUPTED.json').is_file())
        self.assertIsNone(again.state['running'])
        # rows inside the consumed window can never be a test again
        rows, _, _ = trainer.build_rows(self.data, 'futures', self.symbols)
        _, _, te, _ = trainer.split_fresh(rows, trainer.examined_until(self.learn, self.models, 'futures'))
        self.assertTrue(all(r['open_time'] > T0 + 3000 * 60_000 for r in te))
        # an interruption BEFORE the sealed test consumes nothing
        folder2 = self.models / 'futures' / 'mexc-mlpcal-futures-20991231T000001Z'
        folder2.mkdir(parents=True)
        third = self.manager()
        self.assertTrue((folder2 / 'INTERRUPTED.json').is_file())
        self.assertEqual(trainer.examined_until(self.learn, self.models, 'futures'), T0 + 3000 * 60_000)
        self.assertIsNotNone(third)

    def test_real_separate_process_training_timeout_and_kill_are_handled(self):
        entry = str(HERE / 'trainer_entry_for_tests.py')
        mgr = self.manager(spawn=True)
        mgr.command = [sys.executable, '-B', '-X', 'utf8', entry]
        mgr.step(self.now, self.obs)
        self.assertIsNotNone(mgr.job, 'Enough fresh data: the training process was launched')
        proc = mgr.job['proc']
        self.assertNotEqual(proc.pid, os.getpid(), 'Training runs in a separate process')
        self.assertIn('entrenando', mgr.view()['phase'])
        self.wait(mgr)
        run = mgr.state['last_run']
        self.assertIn(run['status'], ('rechazado', 'publicado'))
        self.assertTrue((self.models / 'futures' / run['version'] / 'manifest.json').is_file())
        self.assertEqual(mgr.registry()['futures']['versions'][0]['version'], run['version'])
        until = trainer.examined_until(self.learn, self.models, 'futures')
        # timeout: the process is stopped, nothing is registered as a model
        self.now += timedelta(hours=7)
        mgr.state['next_attempt_at'] = {}
        for k, sym in enumerate(self.symbols):
            write_day(self.data, 'futures', 'backfill', sym, write_bars(self.root / 'tmp', 'futures', 'backfill', sym, 1500, seed=41 + k, start=until + 60_000), '2026-10-31')
        os.environ['TRAINER_TEST_SLEEP'] = '60'
        self.addCleanup(os.environ.pop, 'TRAINER_TEST_SLEEP', None)
        mgr.step(self.now, self.obs)
        self.assertIsNotNone(mgr.job)
        mgr.settings['train_timeout_seconds'] = 5
        self.now += timedelta(seconds=30)
        mgr.step(self.now, self.obs)
        self.assertIsNone(mgr.job)
        self.assertEqual(mgr.state['last_run']['status'], 'tiempo_agotado')
        self.assertEqual(trainer.examined_until(self.learn, self.models, 'futures'), until, 'A timed-out run consumed no test')
        # kill: a process that dies without a result is reported, the loop keeps running
        self.now += timedelta(hours=7)
        mgr.state['next_attempt_at'] = {}
        mgr.settings['train_timeout_seconds'] = 1800
        mgr.step(self.now, self.obs)
        mgr.job['proc'].kill()
        mgr.job['proc'].wait(10)
        mgr.step(self.now, self.obs)
        self.assertIsNone(mgr.job)
        self.assertEqual(mgr.state['last_run']['status'], 'error')
        self.assertIn('sin resultado', mgr.state['last_run']['reason'])
        mgr.close()


class PublishVersusSelectTests(TerminalBase):
    def test_publishing_never_selects_a_model_for_operating(self):
        models = self.root / 'runtime' / 'mexc' / 'models'
        make_package(models, dict(long_net=0.6, short_net=None))
        s = self.service()
        self.tick(s)
        self.assertEqual(s.selection['futures']['policy'], 'rules')
        newer = 'mexc-mlpcal-futures-20991231T010101Z'
        make_package(models, dict(long_net=0.6, short_net=None), version=newer)
        s.learning._registry_add('futures', dict(version=newer, status='publicado', at=s.clock().isoformat(), reason='test'), True)
        s._published('futures', newer)
        self.tick(s, 10)
        state = s.state()
        self.assertEqual(s.selection['futures']['policy'], 'rules', 'Rules keep deciding after a publication')
        self.assertEqual(state['markets']['futures']['decider']['id'], 'mexc-rules-v1')
        self.assertEqual(state['brain']['crypto']['futures']['version'], newer, 'The published version is observed (shadow forecasts)')
        self.assertIn('sombra', state['brain']['crypto']['futures']['role'])
        self.assertEqual(self.orders(s, 'futures')[0]['origin'], 'auto')
        self.assertEqual(s.state()['markets']['futures']['decisions']['BTC_USDT']['policy'], 'mexc-rules-v1')

    def test_follow_new_versions_is_explicit_and_persistent(self):
        models = self.root / 'runtime' / 'mexc' / 'models'
        make_package(models, dict(long_net=0.6, short_net=None))
        s = self.service()
        s.select_policy('futures', 'neural', VERSION, True, True)
        s.close()
        again = self.service()
        self.assertTrue(again.selection['futures']['follow_latest'], 'The option survives a restart')
        self.assertEqual(again.state()['markets']['futures']['decider']['follow_latest'], True)
        s2 = self.service()
        s2.select_policy('futures', 'neural', VERSION, True, False)
        self.assertFalse(s2.selection['futures']['follow_latest'])
        with self.assertRaises(RuleError):
            s2.select_policy('futures', 'neural', VERSION, False, True)           # no confirmation, no selection


class DisconnectionRecoveryTests(TerminalBase):
    def test_disconnection_keeps_last_valuation_with_warning_and_recovers(self):
        s = self.service()
        self.tick(s)
        for _ in range(3):
            self.tick(s, 31)
        good = s.state()['portfolio']
        self.assertTrue(good['summary']['valuation_complete'])
        self.market.down = True
        for _ in range(6):                                   # 120 s: the last quotes are now older than the 90 s validity
            self.tick(s, 20)
        samples = len(s.equity_series(1)['points'])
        for _ in range(6):
            self.tick(s, 20)
        down = s.state()
        self.assertTrue(down['errors'], 'Connection errors are shown')
        self.assertFalse(down['portfolio']['summary']['valuation_complete'])
        self.assertTrue(all(not p['reliable'] for p in down['portfolio']['positions']))
        self.assertEqual(down['portfolio']['summary']['total']['unrealized'], good['summary']['total']['unrealized'],
                         'The last valuation is kept; no movement is invented')
        self.assertEqual(len(s.equity_series(1)['points']), samples, 'No valuation history while the data are stale')
        self.market.down = False
        for _ in range(3):
            self.tick(s, 31)
        up = s.state()
        self.assertTrue(up['portfolio']['summary']['valuation_complete'])
        self.assertTrue(all(p['reliable'] for p in up['portfolio']['positions']))
        self.assertGreater(len(s.equity_series(1)['points']), samples, 'History resumes after recovery')


if __name__ == '__main__':
    unittest.main()


class RestartShowsPositionsTests(TerminalBase):
    def test_after_restart_open_positions_are_shown_from_the_books_before_observation_starts(self):
        s = self.service()
        self.tick(s)
        self.assertTrue(s.engines['futures'].open_positions() and s.engines['spot'].open_positions())
        online = s.state()['portfolio']
        s.close()
        again = self.service()                                  # no tick yet: engines are not built, nothing is observed
        self.assertIsNone(again.engines['spot'])
        off = again.state()['portfolio']
        self.assertEqual(sorted((p['market'], p['symbol']) for p in off['positions']), sorted((p['market'], p['symbol']) for p in online['positions']))
        self.assertTrue(all(not p['reliable'] and p['unrealized'] is None for p in off['positions']), 'Not valued: no invented numbers')
        self.assertEqual(sorted(off['summary']['offline_markets']), ['futures', 'spot'])
        self.assertFalse(off['summary']['valuation_complete'])
        self.assertTrue(off['summary']['accounting_ok'])
        for p in off['positions']:
            ref = next(q for q in online['positions'] if (q['market'], q['symbol']) == (p['market'], p['symbol']))
            self.assertEqual((p['qty'], p['stop'], p['take'], p['opened_at']), (ref['qty'], ref['stop'], ref['take'], ref['opened_at']))
        self.assertEqual(off['summary']['markets']['spot']['initial'], online['summary']['markets']['spot']['initial'])
        self.assertAlmostEqual(off['summary']['total']['realized'], online['summary']['total']['realized'], places=6)
        self.assertEqual(again.equity.latest['at'], online['last_sample']['at'] if online['last_sample'] else again.equity.latest['at'])
        self.tick(again)
        self.assertEqual(again.state()['portfolio']['summary'].get('offline_markets'), [], 'Observation resumed: valued again')
