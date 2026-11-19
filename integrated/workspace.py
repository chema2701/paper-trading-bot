"""Bounded read-only dashboard inventory. No broker, journal writer or training on GET."""
import copy
import hashlib
import json
import re
import threading
import time
from pathlib import Path

from observation.common import digest

VERSION = re.compile(r'batch-[a-zA-Z0-9-]{3,60}')


def read_json(path, root, limit=4_000_000):
    path, root = Path(path).resolve(), Path(root).resolve()
    if not path.is_relative_to(root) or not path.is_file() or path.stat().st_size > limit:
        raise ValueError('Invalid dashboard inventory member')
    data=json.loads(path.read_text(encoding='utf-8-sig'),parse_constant=lambda value:(_ for _ in ()).throw(ValueError('Non-finite JSON')))
    if not isinstance(data,dict):
        raise ValueError('Object required')
    return data


class Workspace:
    def __init__(self, root, protocol_root=None):
        self.root = Path(root).resolve()
        self.protocol_root = Path(protocol_root).resolve() if protocol_root else None
        self.cache = None
        self.checked = 0
        self.lock = threading.RLock()

    def snapshot(self):
        with self.lock:
            if self.cache is not None and time.monotonic()-self.checked < 30:
                return copy.deepcopy(self.cache)
            result = dict(available=True, protocol=self.protocol(), learning=self.learning())
            report = self.root/'docs/integrated/reports/strategy-v3.json'
            try:
                r = read_json(report, self.root)
                keys = ['accepted','verdict','diagnostic_sessions','threshold_signals',
                        'independent_unseen_data','execution_payoffs_validated','eligible_forward_sessions',
                        'minimum_forward_sessions','model_sha256']
                result['validation'] = {k:r.get(k) for k in keys}
            except (OSError, ValueError):
                result['validation'] = None
            self.cache, self.checked = result, time.monotonic()
            return copy.deepcopy(result)

    def invalidate(self):
        with self.lock:
            self.cache = None

    def protocol(self):
        result = dict(available=False, read_only=True, live_process_verified=False,
                      reason='No hay un corte publicado verificable del protocolo independiente.')
        if self.protocol_root is None:
            return result
        cuts = self.protocol_root/'reports/cuts'
        try:
            folders = sorted((p for p in cuts.glob('cut-*') if p.is_dir()), reverse=True)[:100]
            folder = next((p for p in folders if (p/'MANIFEST.json').is_file() and (p/'publication.json').is_file()), None)
            if folder is None:
                return result
            envelope = read_json(folder/'registered_protocol.json', cuts)
            expected = read_json(self.root/'protocols/xnys-20261110-20261123-v1-r2.json',self.root)
            if envelope['sha256'] != expected['sha256'] or digest(expected['protocol']) != expected['sha256']:
                raise ValueError('Unexpected registered protocol')
            if digest(envelope['protocol']) != envelope['sha256']:
                raise ValueError('Protocol hash mismatch')
            manifest = read_json(folder/'MANIFEST.json', cuts)
            entry = next(e for e in manifest['files'] if e['path']=='publication.json')
            publication = folder/'publication.json'
            data = read_json(publication, cuts)
            if publication.stat().st_size != entry['bytes'] or hashlib.sha256(publication.read_bytes()).hexdigest()!=entry['sha256']:
                raise ValueError('Publication hash mismatch')
            if not data['protocol_sha256']==manifest['protocol_sha256']==envelope['sha256']:
                raise ValueError('Different protocol publication')
            cumulative = data['cumulative']
            allowed = ['as_of','counts','closed_sessions','qualified_sessions','total_sessions','sessions',
                       'metrics','window_complete','conclusion','policy','profitability_proven']
            return dict(result, available=True, reason='Último corte guardado, separado de la observación de la candidata.',
                        protocol_id=envelope['protocol']['protocol_id'], protocol_sha256=envelope['sha256'],
                        publication_sha256=entry['sha256'], snapshot={k:cumulative.get(k) for k in allowed})
        except (OSError, ValueError, KeyError, StopIteration, TypeError):
            result['reason']='Corte ausente, incompleto o con verificación fallida; no se presentan métricas válidas.'
            return result

    def learning(self):
        directory = self.root/'runtime/learning'
        versions=[]
        for folder in sorted(directory.glob('batch-*'))[:100]:
            if not folder.is_dir() or not VERSION.fullmatch(folder.name):
                continue
            try:
                report=read_json(folder/'report.json', directory)
                versions.append({k:report.get(k) for k in ['version','accepted','synthetic','metrics','reasons','artifact_sha256','trading_policy_promoted']})
            except (OSError, ValueError):
                versions.append(dict(version=folder.name,accepted=False,reason='Informe no disponible'))
        manifests=[]
        directory=self.root/'config/training-manifests'
        for path in sorted(directory.glob('*.json'))[:100]:
            if not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}\.json',path.name):
                continue
            try:
                data=read_json(path,directory)
                if data.get('source_kind')=='eligible_historical_training' and isinstance(data.get('version'),str) and VERSION.fullmatch(data['version']):
                    manifests.append(dict(id=path.stem,version=data['version']))
            except (OSError, ValueError):
                pass
        try:
            active=read_json(self.root/'runtime/learning/active.json',self.root/'runtime/learning')
            rollback_available=bool(active.get('history'))
        except (OSError,ValueError):
            rollback_available=False
        return dict(versions=versions,manifests=manifests,rollback_available=rollback_available,automatic_training=False,automatic_promotion=False)

    def manifest(self, identity):
        if not isinstance(identity,str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,80}',identity):
            raise ValueError('Invalid manifest identity')
        path=self.root/'config/training-manifests'/(identity+'.json')
        data=read_json(path,self.root/'config/training-manifests')
        if data.get('source_kind')!='eligible_historical_training':
            raise ValueError('Eligible historical training manifest required')
        return path
