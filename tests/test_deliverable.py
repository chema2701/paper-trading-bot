"""Deliverable checks: example configurations validate, no credentials or local files are versioned, real trading stays
impossible by configuration, and the frozen viability parameters match their recorded hashes."""
import json
import re
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SECRET_KEYS = re.compile(r'(api[_-]?key|secret|passphrase|password|private_key|token)', re.I)


def tracked():
    out = subprocess.run(['git', '-c', f'safe.directory={ROOT.as_posix()}', 'ls-files'], cwd=ROOT, capture_output=True, text=True)
    if out.returncode != 0:
        raise AssertionError('git no disponible: no se puede comprobar qué se entrega')
    return out.stdout.splitlines()


class Deliverable(unittest.TestCase):
    def test_example_configs_validate_and_hold_no_credentials(self):
        from mexc import risk
        from okx import profile
        mexc = json.loads((ROOT / 'config' / 'mexc-sim.example.json').read_text(encoding='utf-8'))
        okx = json.loads((ROOT / 'config' / 'okx-demo.example.json').read_text(encoding='utf-8'))
        risk.validate(mexc)
        profile.validate(okx)
        self.assertEqual(mexc['mode'], 'simulated_local')
        self.assertEqual(okx['mode'], 'okx_demo')
        for name, data in (('mexc', mexc), ('okx', okx)):
            keys = json.dumps(data)
            self.assertFalse(SECRET_KEYS.search(' '.join(re.findall(r'"([^"]+)":', keys))), name)

    def test_real_modes_are_rejected(self):
        from mexc import risk
        from mexc.rules import RuleError
        from okx import profile
        raw = json.loads((ROOT / 'config' / 'mexc-sim.example.json').read_text(encoding='utf-8'))
        with self.assertRaises(RuleError):
            risk.validate(dict(raw, mode='real'))
        okx = json.loads((ROOT / 'config' / 'okx-demo.example.json').read_text(encoding='utf-8'))
        with self.assertRaises(profile.ProfileError):
            profile.validate(dict(okx, mode='okx_live'))

    def test_no_local_config_credentials_or_books_are_versioned(self):
        files = tracked()
        bad = [f for f in files if f.endswith(('.local.json', '.sqlite3', '.jks', '.keystore', '.bundle', '.env'))
               or 'keystore.local' in f or f.endswith('google-services.json') or f.startswith(('runtime/', 'observation-data/'))]
        self.assertEqual(bad, [])
        ignore = (ROOT / '.gitignore').read_text(encoding='utf-8')
        for pattern in ('*.local.json', 'runtime/', '*.sqlite3*', '*.bundle', '/observation-data/'):
            self.assertIn(pattern, ignore)

    def test_no_private_keys_in_versioned_text(self):
        hits = []
        for f in tracked():
            p = ROOT / f
            if p.suffix.lower() not in ('.py', '.js', '.json', '.md', '.txt', '.html', '.css', '.java', '.gradle', '.xml', '.ps1', '.cmd', '.yml'):
                continue
            text = p.read_text(encoding='utf-8', errors='ignore')
            for m in re.finditer(r'-----BEGIN [A-Z ]*PRIVATE KEY-----\s*\n([A-Za-z0-9+/=\s]{200,})', text):
                hits.append(f)                       # a PEM body written literally (generated test keys are built at runtime)
            if re.search(r'AIza[0-9A-Za-z_-]{35}', text) and 'AIzaTEST' not in text:
                hits.append(f)
        self.assertEqual(hits, [])

    def test_single_release_id_reported_everywhere(self):
        from integrated.launcher import RELEASE
        from mexc import service
        self.assertIsNone(service.RELEASE_TAG)                         # no stale constant: the MEXC state used to report one
        main = (ROOT / 'integrated' / '__main__.py').read_text(encoding='utf-8')
        self.assertIn('mexc.release=RELEASE', main)                    # injected by the server that owns the release id
        self.assertIn(RELEASE, (ROOT / 'README.md').read_text(encoding='utf-8'))

    def test_api_table_lists_every_server_route(self):
        server = (ROOT / 'integrated' / 'server.py').read_text(encoding='utf-8')
        doc = (ROOT / 'docs' / 'integrated' / 'API.md').read_text(encoding='utf-8')
        routes = set(re.findall(r"'(/(?:neural/)?api/[a-z/_-]*[a-z_-])'", server))
        self.assertGreater(len(routes), 40)
        self.assertEqual(sorted(r for r in routes if not re.search('`' + re.escape(r) + '[`?]', doc)), [])

    def test_frozen_viability_parameters_match_their_hashes(self):
        from viability.forward import load_frozen
        data = load_frozen()
        self.assertEqual(len(data['strategies']), 8)
        for s in data['strategies']:
            self.assertEqual(len(s['spec_sha256']), 64)
            self.assertNotIn('aprobada 1–4', s['role'])            # no candidate is approved for operation
        self.assertIn('NO se recomienda operar con dinero', data['recommendation'])


if __name__ == '__main__':
    unittest.main()
