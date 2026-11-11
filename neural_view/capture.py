"""Load an immutable capture, audit original evidence, expose only selected fields."""
import contextlib
import gzip
import io
import tempfile
from pathlib import Path, PureWindowsPath

from observation.analysis import core
from observation.common import ObservationError, read_json, safe_path, sha
from observation.journal import read_records


def member(root, relative):
    # Reject traversal on both platforms, symlinks/junctions and Windows drive-relative paths.
    win = PureWindowsPath(relative)
    rel = Path(relative)
    if not isinstance(relative, str) or not relative or '\\' in relative or win.drive or rel.is_absolute() or '..' in rel.parts:
        raise ObservationError('capture_path_rejected')
    path = safe_path(root/rel).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ObservationError('capture_path_rejected')
    return path


class VerifiedCapture:
    def __init__(self, root, *, _software_fixture=False):
        if not __debug__:
            raise ObservationError('evidence_audit_requires_assertions')
        self.root = safe_path(root).resolve()
        self.manifest = read_json(self.root/'manifest_captura.json')
        manifest = self.manifest
        listed = set()
        for item in manifest['files']:
            path = member(self.root, item['path'])
            if item['path'] in listed or sha(path) != item['sha256']:
                raise ObservationError('capture_file_mismatch')
            listed.add(item['path'])
        self.data = member(self.root, manifest['snapshot'])
        required = {(self.data/'journal.jsonl').relative_to(self.root).as_posix(),
            'artefactos/bundle.joblib', 'artefactos/frozen.json', 'artefactos/feature_contract.json'}
        if not manifest.get('no_observation_source', False):
            required.add((self.data/'observer.json').relative_to(self.root).as_posix())
        if not required.issubset(listed):
            raise ObservationError('capture_required_files_missing')
        self.records = list(read_records(self.data/'journal.jsonl'))
        for record in self.records:
            if record['kind'] == 'market_response':
                archive = member(self.data, record['payload']['archive'])
                if archive.relative_to(self.root).as_posix() not in listed:
                    raise ObservationError('capture_archive_not_listed')
        # Core's auditor validates archived bars, commitments, timeline and actual outcome evidence.
        # It only computes diagnostics on already recorded labels, never creates labels or infers.
        with tempfile.TemporaryDirectory(prefix='neural-audit-') as directory:
            try:
                with contextlib.redirect_stdout(io.StringIO()):
                    self.summary = core.run(self.root, Path(directory)/'audit', software_fixture=_software_fixture)
            except (AssertionError, SystemExit, KeyError, ValueError):
                raise ObservationError('capture_evidence_invalid') from None
        self.run = self.root/'artefactos'

    def daily_cache(self):
        """Reuse the last complete recorded daily response pages, without a provider client."""
        responses = [r['payload'] for r in self.records if r['kind']=='market_response'
                     and r['payload']['params']['timeframe']=='1Day']
        if not responses:
            return {}
        latest = responses[-1]['params']
        rows = {}
        for response in responses:
            p = response['params']
            if any(p[k] != latest[k] for k in ('start', 'end', 'adjustment')):
                continue
            with gzip.open(member(self.data, response['archive']), 'rb') as stream:
                body = __import__('json').load(stream)
            for symbol, bars in body['bars'].items():
                for b in bars:
                    rows.setdefault(symbol, {})[b['t'][:10]] = dict(date=b['t'][:10], close=b['c'], volume=b['v'])
        return {s:sorted(v.values(), key=lambda b:b['date']) for s,v in rows.items()}
