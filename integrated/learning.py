"""Explicit offline batch workflow, using ONLY eligible pre-test partitions.

No scheduler and no change to the original frozen model/protocol. Promotion
changes the candidate analysis registry, never the permission to buy.
"""
import hashlib
import json
import os
import re
from pathlib import Path

from broker.alpaca_paper import PaperError, regular_path
from execution.accounting_lock import contexto_datos
from .lease import Lease

STAGES = ('train','validation_select','validation_calibrate','validation_policy')


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def save(path, value):
    path=Path(path);path.parent.mkdir(parents=True,exist_ok=True)
    temp=path.with_suffix('.tmp')
    with temp.open('w',encoding='utf-8') as f:
        json.dump(value,f,ensure_ascii=False,sort_keys=True,allow_nan=False)
        f.flush();os.fsync(f.fileno())
    os.replace(temp,path)


class BatchRegistry:
    def __init__(self, root, frozen_run):
        self.root=regular_path(root);self.frozen_run=Path(frozen_run)
        self.directory=self.root/'runtime/learning'
        self._model=None;self._version=None

    def state(self):
        status=self.directory/'status.json';active=self.directory/'active.json'
        result=json.loads(status.read_text(encoding='utf-8')) if status.exists() else dict(state='recopilando')
        current=json.loads(active.read_text(encoding='utf-8')) if active.exists() else dict(version='frozen',history=[])
        return dict(result, active_model=current['version'], execution_policy='frozen-no-trade-1.01',
            active_scope='candidate_analysis_only', automatic_training=False, automatic_promotion=False)

    def _lock(self):
        return Lease(self.root/'runtime/model-session-owner')

    def train(self, manifest_file):
        with self._lock():
            return self._train(manifest_file)

    def _train(self, manifest_file):
        import joblib
        import numpy as np
        import pandas as pd
        from threadpoolctl import threadpool_limits
        from research.predictive.features import FEATURES,TARGETS
        from research.predictive.model import fit_family,calibrate,calibrated_probabilities
        from research.predictive.metrics import probability_metrics
        manifest_path=regular_path(manifest_file)
        manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
        required={'version','source_kind','csv','csv_sha256','feature_contract_sha256','source_receipts'}
        if set(manifest)!=required or manifest['source_kind'] not in {'synthetic_fixture','eligible_historical_training'}:
            raise PaperError('Manifiesto de entrenamiento elegible requerido')
        version=manifest['version']
        if not isinstance(version,str) or not re.fullmatch(r'batch-[a-zA-Z0-9-]{3,60}',version):
            raise PaperError('Versión candidata inválida')
        csv=regular_path(manifest_path.parent/manifest['csv'])
        if not csv.is_relative_to(manifest_path.parent) or sha(csv)!=manifest['csv_sha256'] or not manifest['source_receipts']:
            raise PaperError('Origen de entrenamiento sin recibos/hash verificado')
        frozen=json.loads((self.frozen_run/'frozen.json').read_text(encoding='utf-8'))
        if manifest['feature_contract_sha256']!=frozen['feature_contract']['sha256']:
            raise PaperError('Contrato de variables incompatible')
        for receipt in manifest['source_receipts']:
            p=regular_path(manifest_path.parent/receipt['path'])
            if not p.is_relative_to(manifest_path.parent) or sha(p)!=receipt['sha256']:
                raise PaperError('Recibo de procedencia cambiado o ruta ajena')
        f=pd.read_csv(csv)
        columns=set(FEATURES+TARGETS+['stage','symbol','signal_time','target_observed_time','session','net_return'])
        if not columns <= set(f.columns) or set(f.stage)!=set(STAGES):
            raise PaperError('Faltan variables, resultados o cuatro particiones permitidas')
        f['signal_time']=pd.to_datetime(f.signal_time,utc=True)
        f['target_observed_time']=pd.to_datetime(f.target_observed_time,utc=True)
        forbidden=pd.Timestamp(frozen['split_plan']['test']['start'])
        if (not np.isfinite(f[FEATURES+TARGETS+['net_return']].to_numpy()).all()
                or any(not set(f[t]).issubset({0,1}) for t in TARGETS)
                or f.duplicated(['symbol','signal_time']).any() or (f.symbol=='SPY').any()
                or (f.target_observed_time <= f.signal_time).any()
                or (f.signal_time >= forbidden).any() or (f.target_observed_time >= forbidden).any()
                or f.signal_time.isna().any() or f.target_observed_time.isna().any()):
            raise PaperError('Datos inválidos, duplicados, test consultado o ventana prospectiva prohibida')
        parts={s:f[f.stage==s].sort_values(['signal_time','symbol']) for s in STAGES}
        minimum=20 if manifest['source_kind']=='synthetic_fixture' else 2000
        if any(len(p)<minimum or p.session.nunique()<2 for p in parts.values()):
            raise PaperError('Muestras/sesiones insuficientes; no entrenar')
        for left,right in zip(STAGES,STAGES[1:]):
            if parts[left].target_observed_time.max()>=parts[right].signal_time.min():
                raise PaperError('Fuga temporal entre particiones; purgar objetivos')
        output=self.directory/version
        if output.exists():
            raise PaperError('Versión ya entrenada; reutilizar informe, no repetir')
        output.mkdir(parents=True)
        save(output/'manifest.json',manifest)
        save(self.directory/'status.json',dict(state='entrenando candidato',version=version))
        try:
            cfg=dict(seed=20261115,max_fit_rows=100000)
            with threadpool_limits(limits=1):
                prior=calibrate(fit_family(parts['train'],'prior',{},cfg),parts['validation_calibrate'],cfg)
                candidates=[fit_family(parts['train'],'logistic',{'C':c},cfg) for c in [.1,1.]]
                selected=min(candidates,key=lambda m:probability_metrics(parts['validation_select'].net_positive,
                    __import__('research.predictive.model',fromlist=['raw_probabilities']).raw_probabilities(m,parts['validation_select'])['net_positive'])['log_loss'])
                model=calibrate(selected,parts['validation_calibrate'],cfg)
                save(self.directory/'status.json',dict(state='validando',version=version))
                hold=parts['validation_policy'];p=calibrated_probabilities(model,hold);base=calibrated_probabilities(prior,hold)
                original=joblib.load(self.frozen_run/'bundle.joblib')['models'][frozen['champion']]
                old=calibrated_probabilities(original,hold)
                metrics={t:probability_metrics(hold[t],p[t],hold.session) for t in TARGETS}
                references={name:{t:probability_metrics(hold[t],v[t],hold.session) for t in TARGETS}
                    for name,v in [('training_prior',base),('frozen_model',old)]}
                choices=[]
                for threshold in [.8,.9]:
                    rows=hold[p['net_positive']>=threshold]
                    # net_return must already include the documented research costs;
                    # require an additional 5bp operational safety allowance.
                    choices.append(dict(threshold=threshold,samples=len(rows),
                        net_bps=float(rows.net_return.mean()*10000-5) if len(rows) else None))
                valid=[x for x in choices if x['samples']>=25 and x['net_bps'] is not None and x['net_bps']>=5]
                accepted=(bool(valid) and all(metrics['net_positive']['brier']<r['net_positive']['brier']
                    and metrics['net_positive']['log_loss']<=r['net_positive']['log_loss'] for r in references.values()))
                artifact=output/'model.joblib';joblib.dump(model,artifact,compress=3)
                report=dict(version=version,accepted=accepted,synthetic=manifest['source_kind']=='synthetic_fixture',
                    artifact_sha256=sha(artifact),manifest_sha256=sha(output/'manifest.json'),
                    metrics=metrics,references=references,policy_trials=choices,
                    selected_threshold=max(valid,key=lambda x:x['net_bps'])['threshold'] if accepted else 1.01,
                    used_historical_test=False,used_prospective_window=False,
                    trading_policy_promoted=False,method='temporal train/select/calibrate/policy; logistic candidate',
                    reasons=[] if accepted else ['No supera calidad probabilística y/o expectativa neta mínima con >=25 señales'])
                save(output/'report.json',report)
                save(self.directory/'status.json',dict(state='recopilando',last_candidate=version,accepted=accepted))
                return report
        except Exception:
            save(self.directory/'status.json',dict(state='fallo de candidato',version=version,active_unchanged=True))
            raise

    def promote(self,version):
        with self._lock():
            if version!='frozen':
                if not re.fullmatch(r'batch-[a-zA-Z0-9-]{3,60}',version):raise PaperError('Versión inválida')
                folder=self.directory/version
                report=json.loads((folder/'report.json').read_text(encoding='utf-8'))
                if not report['accepted'] or report['synthetic'] or sha(folder/'model.joblib')!=report['artifact_sha256']:
                    raise PaperError('Solo candidato histórico aceptado y verificado puede promoverse')
            path=self.directory/'active.json'
            old=json.loads(path.read_text(encoding='utf-8')) if path.exists() else dict(version='frozen',history=[])
            save(path,dict(version=version,history=old['history']+[old['version']],scope='candidate_analysis_only',manual=True))
            self._model=None;self._version=None
            return self.state()

    def rollback(self):
        path=self.directory/'active.json'
        old=json.loads(path.read_text(encoding='utf-8'))
        if not old['history']:raise PaperError('No existe promoción anterior para revertir')
        return self.promote(old['history'][-1])

    def infer(self, values):
        """Candidate analysis only; never changes the frozen observer's predictions."""
        import joblib
        import pandas as pd
        from research.predictive.features import FEATURES
        from research.predictive.model import calibrated_probabilities
        version=self.state()['active_model']
        if version=='frozen':return None
        folder=self.directory/version
        report=json.loads((folder/'report.json').read_text(encoding='utf-8'))
        if sha(folder/'model.joblib')!=report['artifact_sha256']:raise PaperError('Modelo activo cambió de hash')
        if self._version!=version:
            self._model=joblib.load(folder/'model.joblib');self._version=version
        p=calibrated_probabilities(self._model,pd.DataFrame([values],columns=FEATURES))
        return dict(version=version,p_up_5m=float(p['up_5m'][0]),p_net=float(p['net_positive'][0]),
            execution_policy='NO OPERAR',scope='candidate_analysis_only')
