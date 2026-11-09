"""Append-only hash-chained records, fsync and a single cross-process writer.

These files never contain a portfolio, credentials, orders or cash balances.
Hashes detect corruption, not a malicious editor with control of all files.
"""
import copy
import json
import math
import os
import threading
from collections import Counter, deque
from pathlib import Path

from .common import SCHEMA, ObservationError, canonical, digest, instant, now, read_json, safe_path, stamp, finite

ZERO = '0' * 64


def read_records(path):
    previous, seq = ZERO, 0
    path = Path(path)
    if not path.exists():
        return
    with path.open('rb') as f:
        for line in f:
            if not line.endswith(b'\n'):
                raise ObservationError('journal_incomplete_tail', 'Registro incompleto: conservarlo y revisar, sin truncar automáticamente.')
            try:
                row = json.loads(line)
                check = dict(row)
                found = check.pop('sha256')
            except (ValueError, KeyError, TypeError):
                raise ObservationError('journal_invalid_record') from None
            if row.get('seq') != seq + 1 or row.get('previous') != previous or digest(check) != found:
                raise ObservationError('journal_hash_mismatch')
            previous, seq = found, row['seq']
            yield row


class Journal:
    def __init__(self, root, model_sha, frozen_sha, clock=now, read_only=False, authenticity=None):
        self.root = safe_path(root)
        self.clock, self.read_only = clock, read_only
        self.authenticity=authenticity
        self.lock = threading.RLock()
        self.fd = self.process_lock = None
        self.seq, self.previous = 0, ZERO
        self.predictions, self.outcomes = {}, {}
        self.committed, self.invalid = set(), {}
        self.requests, self.errors = [], deque(maxlen=30)
        marker = self.root / 'observer.json'
        if read_only:
            if not marker.exists():
                raise ObservationError('no_observation_journal')
        else:
            if self.root.exists() and any(self.root.iterdir()) and not marker.exists():
                raise ObservationError('non_observation_directory', 'No escribir en una carpeta existente que no sea de observación.')
            self.root.mkdir(parents=True, exist_ok=True)
            self.process_lock = (self.root/'writer.lock').open('a+b')
            try:
                self.process_lock.seek(0, os.SEEK_END)
                if self.process_lock.tell() == 0:
                    self.process_lock.write(b'0'); self.process_lock.flush()
                self.process_lock.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(self.process_lock.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(self.process_lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                self.process_lock.close(); self.process_lock = None
                raise ObservationError('observer_already_running', 'Otra instancia está usando este registro de observación.') from None
        try:
            expected = dict(schema=SCHEMA, mode='prospective_connected_observation', model_sha256=model_sha,
                            frozen_sha256=frozen_sha, historical_test=False, executor_connected=False)
            if marker.exists():
                loaded = read_json(marker)
                if any(loaded.get(k) != v for k,v in expected.items()):
                    raise ObservationError('observation_identity_mismatch')
                if authenticity is not None and loaded.get("data_authenticity",authenticity)!=authenticity:
                    raise ObservationError("observation_data_kind_mismatch")
                self.authenticity=authenticity or loaded.get("data_authenticity")
                self.marker = loaded
            else:
                self.marker = dict(expected, created_at=stamp(clock()), data_authenticity=authenticity)
                with marker.open('xb') as f:
                    f.write(canonical(self.marker)+b'\n'); f.flush(); os.fsync(f.fileno())
            for row in read_records(self.root/'journal.jsonl'):
                self.seq, self.previous = row['seq'], row['sha256']
                self._apply(row)
            if not read_only:
                self.fd = (self.root/'journal.jsonl').open('ab', buffering=0)
                (self.root/'raw').mkdir(exist_ok=True)
        except BaseException:
            self.close()
            raise

    def _apply(self, row):
        kind, payload = row['kind'], row['payload']
        if kind in ['prediction','market_response']:
            found=payload.get('data_authenticity') if kind=='prediction' else payload.get('authenticity')
            if self.authenticity is None and found is not None:
                self.authenticity=found
            if self.authenticity is not None and found!=self.authenticity:
                raise ObservationError('observation_data_kind_mismatch')
        if kind == 'prediction':
            key = payload['id']
            if key in self.predictions:
                raise ObservationError('duplicate_prediction_record')
            self.predictions[key] = dict(payload, journal_seq=row['seq'], record_sha256=row['sha256'])
        elif kind == 'prediction_committed':
            key = payload['id']
            if key not in self.predictions or instant(payload['committed_at']) >= instant(self.predictions[key].get('registration_deadline',self.predictions[key]['entry_time'])):
                raise ObservationError('nonprospective_commit')
            self.committed.add(key)
        elif kind == 'prediction_invalid':
            self.invalid[payload['id']] = payload['reason']
        elif kind == 'outcome':
            key = payload['id']
            if key not in self.committed or key in self.invalid:
                raise ObservationError('outcome_without_prospective_prediction')
            old = self.outcomes.get(key)
            if old and old['status'] == 'evaluated':
                raise ObservationError('immutable_outcome')
            self.outcomes[key] = dict(payload, journal_seq=row['seq'])
        elif kind == 'market_response':
            self.requests.append(payload)
        elif kind == 'error':
            self.errors.append(payload)

    def _preflight(self, kind, payload):
        key=payload.get('id')
        if kind in ['prediction','market_response']:
            found=payload.get('data_authenticity') if kind=='prediction' else payload.get('authenticity')
            if self.authenticity is not None and found!=self.authenticity:
                raise ObservationError('observation_data_kind_mismatch')
        if kind=='prediction':
            if key in self.predictions:
                raise ObservationError('duplicate_prediction_record')
            if (payload.get('model_sha256')!=self.marker['model_sha256']
                    or payload.get('policy')!='no_operar' or payload.get('historical_test') is not False
                    or instant(payload['issued_at'])>=instant(payload.get('registration_deadline',payload['entry_time']))
                    or any(not finite(payload.get(k)) or not 0<=payload[k]<=1 for k in ['p_up_5m','p_net'])):
                raise ObservationError('invalid_prospective_prediction')
        elif kind=='prediction_committed':
            if (key not in self.predictions or key in self.committed
                    or instant(payload['committed_at'])>=instant(self.predictions[key].get('registration_deadline',self.predictions[key]['entry_time']))):
                raise ObservationError('nonprospective_commit')
        elif kind=='outcome':
            if key not in self.committed or key in self.invalid:
                raise ObservationError('outcome_without_prospective_prediction')
            if self.outcomes.get(key,{}).get('status')=='evaluated':
                raise ObservationError('immutable_outcome')
            if payload.get('status') not in ['evaluated','missing']:
                raise ObservationError('invalid_outcome_status')
            if instant(payload['observed_at'])<instant(self.predictions[key]['target_observed_time']):
                raise ObservationError('outcome_observed_too_early')

    def append(self, kind, payload):
        if self.read_only or self.fd is None:
            raise ObservationError('read_only_journal')
        with self.lock:
            self._preflight(kind,payload)
            row = dict(seq=self.seq+1, previous=self.previous, recorded_at=stamp(self.clock()),
                       kind=kind, payload=payload)
            row['sha256'] = digest(row)
            line = canonical(row)+b'\n'
            written = self.fd.write(line)
            if written != len(line):
                raise ObservationError('journal_write_incomplete')
            os.fsync(self.fd.fileno())
            self.seq, self.previous = row['seq'], row['sha256']
            self._apply(row)
            return row

    def register(self, payload, cancelled=lambda: False):
        key = payload['id']
        with self.lock:
            if key in self.predictions:
                return False
        if cancelled() or instant(self.clock()) >= instant(payload.get('registration_deadline',payload['entry_time'])):
            return False
        with self.lock:
            if key in self.predictions:
                return False
            self.append('prediction', payload)
        after = self.clock()
        if cancelled() or instant(after) >= instant(payload.get('registration_deadline',payload['entry_time'])):
            self.append('prediction_invalid', dict(id=key, reason='registration_cancelled_or_late'))
            return False
        self.append('prediction_committed', dict(id=key, committed_at=stamp(after)))
        if cancelled() or instant(self.clock()) >= instant(payload.get('registration_deadline',payload['entry_time'])):
            self.append('prediction_invalid', dict(id=key, reason='commit_persisted_after_deadline'))
            return False
        return True

    def pending(self):
        with self.lock:
            return [copy.deepcopy(p) for key,p in self.predictions.items()
                    if key in self.committed and key not in self.invalid
                    and self.outcomes.get(key, {}).get('status') != 'evaluated']

    def summary(self):
        with self.lock:
            valid = {k:p for k,p in self.predictions.items() if k in self.committed and k not in self.invalid}
            counts = Counter(self.outcomes.get(k, {}).get('status', 'pending') for k in valid)
            evaluated = [(p,self.outcomes[k]) for k,p in valid.items() if self.outcomes.get(k,{}).get('status') == 'evaluated']
            scores = {}
            for label,field in [('up_5m','p_up_5m'),('net_positive','p_net')]:
                n = len(evaluated)
                if n:
                    prob = [max(1e-12,min(1-1e-12,p[field])) for p,_ in evaluated]
                    y = [o[label] for _,o in evaluated]
                    scores[label] = dict(samples=n, brier=sum((a-b)**2 for a,b in zip(prob,y))/n,
                        log_loss=-sum(b*math.log(a)+(1-b)*math.log(1-a) for a,b in zip(prob,y))/n,
                        event_frequency=sum(y)/n)
                else:
                    scores[label] = dict(samples=0,brier=None,log_loss=None,event_frequency=None)
            return dict(loaded=True, registered=len(valid), pending=counts['pending'], evaluated=counts['evaluated'],
                        missing=counts['missing'], invalid=len(self.predictions)-len(valid),
                        scores=scores, first_recorded_at=self.marker['created_at'], journal_records=self.seq,
                        journal_head=self.previous, data_authenticity=self.authenticity, session_days=len({p['session'] for p in valid.values()}),
                        no_orders=True, policy='no_operar', realized_trading_profit=None,
                        note='Evaluación prospectiva; muestras solapadas, sin evidencia de rentabilidad por no operar.')

    def display(self):
        with self.lock:
            latest = {}
            for key,p in self.predictions.items():
                if key not in self.committed or key in self.invalid:
                    continue
                row = dict(p, outcome=self.outcomes.get(key, dict(status='pending', id=key)))
                if p['symbol'] not in latest or p['signal_time'] > latest[p['symbol']]['signal_time']:
                    latest[p['symbol']] = row
            recent = [dict(prediction=self.predictions[k], outcome=v) for k,v in self.outcomes.items() if v['status'] != 'pending']
            recent.sort(key=lambda x:x['outcome']['observed_at'], reverse=True)
            return copy.deepcopy(latest), copy.deepcopy(recent[:40])

    def close(self):
        with self.lock:
            if self.fd:
                self.fd.close(); self.fd = None
            if self.process_lock:
                try:
                    self.process_lock.seek(0)
                    if os.name == 'nt':
                        import msvcrt
                        msvcrt.locking(self.process_lock.fileno(), msvcrt.LK_UNLCK, 1)
                    else:
                        import fcntl
                        fcntl.flock(self.process_lock.fileno(), fcntl.LOCK_UN)
                finally:
                    self.process_lock.close(); self.process_lock = None