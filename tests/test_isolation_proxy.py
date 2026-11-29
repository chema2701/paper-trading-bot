"""The isolated-process representatives never hide a result: fail, error, skip or not-run in the sandbox -> the proxy fails."""
import unittest

import test_isolation


class Real(unittest.TestCase):
    def test_a(self):
        pass

    def test_b(self):
        pass

    def test_c(self):
        pass

    def test_d(self):
        pass


class ProxyTests(unittest.TestCase):
    def run_proxies(self, outcomes):
        saved = dict(test_isolation._informe)
        test_isolation._informe.clear()
        test_isolation._informe.update(outcomes=outcomes, returncode=1, tail='salida del proceso aislado')
        try:
            loader = unittest.TestLoader()
            suite = test_isolation.cargar_en_proceso_aislado(loader, loader.loadTestsFromTestCase(Real), __name__)
            ids = sorted(t.id() for t in suite)                  # before running: a TestSuite releases its tests
            result = unittest.TestResult()
            suite.run(result)
            return result, ids
        finally:
            test_isolation._informe.clear()
            test_isolation._informe.update(saved)

    def test_same_ids_and_every_non_ok_outcome_fails(self):
        p = __name__ + '.Real.'
        result, ids = self.run_proxies({p + 'test_a': dict(status='ok'), p + 'test_b': dict(status='fail', detail='AssertionError: x'),
                                          p + 'test_c': dict(status='skip', detail='omitida')})      # test_d never ran
        self.assertEqual(ids, sorted(p + n for n in ('test_a', 'test_b', 'test_c', 'test_d')))
        self.assertEqual(result.testsRun, 4)
        failed = sorted(t.id().rsplit('.', 1)[1] for t, _ in result.failures)
        self.assertEqual(failed, ['test_b', 'test_c', 'test_d'])
        self.assertTrue(any('AssertionError: x' in msg for _, msg in result.failures))
        self.assertTrue(any('no se ejecutó' in msg for _, msg in result.failures))

    def test_inside_the_runner_the_real_tests_are_used(self):
        loader = unittest.TestLoader()
        real = loader.loadTestsFromTestCase(Real)
        test_isolation.WORKTREE = 'x'
        try:
            self.assertIs(test_isolation.cargar_en_proceso_aislado(loader, real, __name__), real)
        finally:
            del test_isolation.WORKTREE


def load_tests(loader, tests, pattern):
    return loader.loadTestsFromTestCase(ProxyTests)        # Real is only a fixture
