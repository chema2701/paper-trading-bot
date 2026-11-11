"""One startup cache. Reads never infer, open journals, fetch market data or start workers."""
import copy

import numpy as np

from dashboard.service import AnalysisService
from dashboard.sources import empty_finance
from observation.common import ObservationError, instant, now
from observation.rules import Calendar, daily_score
from research.predictive.features import FEATURES, TARGETS
from .model import Inspector

PROBABILITY_FIELDS = {'up_5m':'p_up_5m', 'net_positive':'p_net'}
PREDICTION_FIELDS = ('symbol', 'session', 'timestamp', 'signal_time', 'issued_at', 'input_available_at',
    'valid_until', 'forecast_end', 'target_observed_time', 'model_version', 'horizon_minutes', 'p_up_5m', 'p_net')
OUTCOME_FIELDS = ('status', 'observed_at', 'up_5m', 'net_positive', 'net_return', 'future_return_5m', 'late')


class CacheSource:
    origin = 'historical'


class ConsultationService(AnalysisService):
    def __init__(self, settings, run, capture=None, clock=now):
        inspector = Inspector(capture.run if capture else run)
        frozen = inspector.frozen
        if list(settings.universe) != frozen['config']['universe']:
            raise ObservationError('universe_contract_mismatch')
        super().__init__(CacheSource(), settings, clock=clock)
        self.inspector = inspector
        self.capture = capture
        self.cut = capture.manifest['cut_recorded_at'] if capture else None
        self.neural = dict(model=inspector.metadata(), samples={}, alternatives={}, capture=dict(
            available=capture is not None, cut=self.cut,
            finished=capture.manifest['capture_finished_utc'] if capture else None,
            journal_head=capture.manifest['journal_head'] if capture else None,
            authentic=bool(capture and not capture.manifest.get('no_observation_source', False)),
            no_live_updates=True, verified=bool(capture),
            exploratory=bool(capture and capture.summary['sessions'] and all(s<'2026-11-10' for s in capture.summary['sessions']))),
            policy='NO OPERAR', market_requests=0)
        records = capture.records if capture else []
        predictions, outcomes, committed, invalid = {}, {}, set(), set()
        for row in records:
            p = row['payload']
            if row['kind']=='prediction':
                predictions[p['id']] = p
            elif row['kind']=='prediction_committed':
                committed.add(p['id'])
            elif row['kind']=='prediction_invalid':
                invalid.add(p['id'])
            elif row['kind']=='outcome':
                outcomes[p['id']] = p
        latest = {}
        for key, p in predictions.items():
            if p['symbol'] not in latest or p['signal_time'] >= latest[p['symbol']]['signal_time']:
                latest[p['symbol']] = p
        self.rows = []
        self.recent = []
        def build_sample(symbol, p):
            sample = dict(status='absent', reason=('SPY es referencia; no se emiten pronósticos para SPY.' if symbol=='SPY'
                else 'Activo no elegible en el artefacto congelado.' if symbol not in frozen['eligible_symbols']
                else 'No hay una predicción registrada para este activo en la captura.'),
                prediction=None, outcome=None, trace=None, stale=True)
            if p:
                key = p['id']
                valid = key in committed and key not in invalid
                sample['status'] = outcomes.get(key, {}).get('status', 'pending') if valid else 'invalid'
                sample['reason'] = ('Pronóstico y evidencia verificados en la captura.' if valid
                    else 'Registro inválido o sin confirmación durable; no se presenta una probabilidad válida.')
                sample['prediction'] = {k:p.get(k) for k in PREDICTION_FIELDS}
                sample['original'] = p['feature_values']
                if p['feature_names'] != FEATURES:
                    raise ObservationError('recorded_feature_order_mismatch')
                trace = inspector.trace(p['feature_values'])
                for target in TARGETS:
                    if not np.isclose(trace['targets'][target]['calibrated'], p[PROBABILITY_FIELDS[target]], rtol=0, atol=1e-12):
                        raise ObservationError('recorded_probability_mismatch')
                if valid:
                    sample['trace'] = trace
                    sample['outcome'] = {k:outcomes[key].get(k) for k in OUTCOME_FIELDS} if key in outcomes else None
                else:
                    for field in PROBABILITY_FIELDS.values():
                        sample['prediction'][field] = None
            return sample

        for symbol in settings.universe:
            p = latest.get(symbol)
            sample = build_sample(symbol, p)
            self.neural['samples'][symbol] = sample
            # Bounded exploration: latest forecast of each state, with the latest overall first.
            # Counts/metrics above still use ALL audited records, not this navigation subset.
            seen = {sample['status']}
            alternatives = []
            for older in sorted((x for x in predictions.values() if x['symbol']==symbol), key=lambda x:x['signal_time'], reverse=True):
                k = older['id']
                state = outcomes.get(k, {}).get('status', 'pending') if k in committed and k not in invalid else 'invalid'
                if state not in seen:
                    seen.add(state)
                    alternatives.append(build_sample(symbol, older))
            self.neural['alternatives'][symbol] = alternatives
            display = (dict(sample['prediction'], stale=True, outcome=sample['outcome'] or dict(status='pending'))
                if sample['trace'] else None)
            status = 'reference' if symbol=='SPY' else 'not_eligible' if symbol not in frozen['eligible_symbols'] else 'awaiting_closed_bars'
            self.rows.append(dict(symbol=symbol, status=status, prediction=display))
        for key, o in outcomes.items():
            if key in committed and key not in invalid:
                self.recent.append(dict(prediction={k:predictions[key].get(k) for k in PREDICTION_FIELDS},
                    outcome={k:o.get(k) for k in OUTCOME_FIELDS}))
        self.recent.sort(key=lambda r:r['outcome']['observed_at'], reverse=True)
        self.recent = self.recent[:40]
        self.summary = dict(loaded=capture is not None,
            **(capture.summary['counts'] if capture else dict(registered=None, evaluated=None, pending=None, missing=None, invalid=None)),
            scores={})
        if capture:
            self.summary['scores'] = {m['target']:dict(samples=m['n'], brier=m['brier'], log_loss=m['log_loss'])
                for m in capture.summary['metrics'] if m['model']=='mlp'}
        # Reuse the original rule function ONLY on archived daily bars. Unknown stays unknown.
        ranking, histories = [], {}
        daily = capture.daily_cache() if capture else {}
        if daily:
            calendar = Calendar(instant(self.cut))
            completed = calendar.completed_sessions(self.cut)
            for symbol in settings.universe:
                bars = [b for b in daily.get(symbol, []) if b['date'] in completed]
                score, metrics, reasons = daily_score(bars, settings.rules, completed)
                ranking.append(dict(symbol=symbol, score=score, score_calculated=score is not None,
                    decision='esperar', reasons=reasons, metrics=metrics))
                histories[symbol] = [dict(date=b['date'], close=b['close']) for b in bars[-500:]]
                self.neural['samples'][symbol]['rule_score'] = score
                self.neural['samples'][symbol]['rule_date'] = bars[-1]['date'] if bars else None
        self.data = dict(analysis=dict(observed_at=self.cut, ranking=ranking, market=None) if self.cut else {},
            histories=histories, origin='historical', source='Captura local verificada · IEX' if capture else 'Artefacto local · sin captura',
            note='Solo consulta. Sin observación de mercado ni actualización automática.', finance=empty_finance())

    def start_worker(self):
        raise ObservationError('consultation_has_no_worker')

    def start(self):
        raise ObservationError('consultation_cannot_start_market')

    def refresh_once(self):
        raise ObservationError('consultation_cannot_refresh_market')

    def state(self):
        result = super().state()
        result['neural_explorer'] = copy.deepcopy(self.neural)
        m = self.inspector.metadata()
        result['model_observation'] = dict(mode='verified_capture_consultation', model_family='mlp',
            model_version=m['version'], model_sha256=m['model_sha256'], costs=m['costs'],
            policy='no_operar', enabled=False, horizon_minutes=5, executor_connected=False,
            metadata=dict(market=dict(is_open=None),last_request_status=None,last_received_at=None,
                last_latency_ms=None,clock_offset_seconds=None,last_error=None),
            summary=copy.deepcopy(self.summary), rows=copy.deepcopy(self.rows), recent_outcomes=copy.deepcopy(self.recent),
            cadence='Captura inmutable; cerrar y abrir con otra captura verificada para actualizar')
        result['risk'].update(policy='no_operar', executor_connected=False)
        return result
