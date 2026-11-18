"""Predeclared paper experiment. A binary probability is not a payoff model.

Connected approval is a manually pinned, independent validation receipt, never a
boolean supplied by a signal. The original frozen model/policy is not promoted.
"""
import hashlib
import json
from pathlib import Path

from broker.alpaca_paper import PaperError, number

VERSION = 'paper-experiment-entries-exits-v2'
CRITERIA = dict(probability_net_min=.8, minimum_net_expectation_bps=5,
    fee_bps_per_side=1, slippage_bps_per_side=5, signal_max_age_seconds=90,
    stop_fraction=.02, take_fraction=.04, holding_minutes=60)


def validation_status(root, account_id=None):
    """Separate a user-authorized unvalidated trial from report-based validation."""
    from .trial import status as trial_status
    trial = trial_status(root, account_id)
    if trial is not None:
        return trial
    pin = Path(root)/'config/experimental-policy.local.json'
    if not pin.is_file():
        result=Path(root)/'docs/integrated/reports/strategy-v3.json'
        if result.is_file():
            try:
                report=json.loads(result.read_bytes())
                if report['policy_version']==VERSION and report['accepted'] is False:
                    return dict(authorized=False,version=VERSION,report_sha256=hashlib.sha256(result.read_bytes()).hexdigest(),model_sha256=report['model_sha256'],reason=f"Evaluación ejecutada: {report['diagnostic_rank_candidates']} señal(es) tras el ranking en {report['diagnostic_sessions']} sesiones retrospectivas; {report['eligible_forward_sessions']}/20 sesiones posteriores elegibles. Evidencia insuficiente; compras bloqueadas.")
            except (ValueError,KeyError,OSError):pass
        return dict(authorized=False, version=VERSION, reason='Falta validación independiente de expectativa y salidas 2%/4%/60m y autorización manual de la política')
    try:
        raw=json.loads(pin.read_text(encoding='utf-8'))
        path=Path(root)/raw['report']
        if not path.resolve().is_relative_to(Path(root).resolve()):raise ValueError
        content=path.read_bytes()
        if hashlib.sha256(content).hexdigest()!=raw['sha256'] or raw['manual_authorization'] is not True:raise ValueError
        report=json.loads(content)
        required=(report['policy_version']==VERSION and report['criteria']==CRITERIA
            and report['independent_unseen_data'] is True and report['protected_test_used'] is False
            and report['prospective_protocol_used'] is False and report['accepted'] is True
            and report['execution_payoffs_validated'] is True
            and number(report['net_expectation_lower_bound_bps'])>=5
            and number(report['sessions'])>=20 and report['model_sha256']
            and report['dataset_sha256'] and report['payoff_model_sha256'])
        if not required or not report.get('payoff_bins'):raise ValueError
        bins=report['payoff_bins']
        if hashlib.sha256(json.dumps(bins,sort_keys=True,separators=(',',':')).encode()).hexdigest()!=report['payoff_model_sha256']:raise ValueError
        for b in bins:
            if not (0<=number(b['probability_min'])<number(b['probability_max'])<=1
                and number(b['samples'])>=100 and number(b['gross_lower_bound_bps']).is_finite()):raise ValueError
        return dict(authorized=True, version=VERSION, reason='Validación independiente y autorización manual verificadas',
            report_sha256=raw['sha256'], model_sha256=report['model_sha256'],
            payoff_model_sha256=report['payoff_model_sha256'], payoff_bins=bins)
    except Exception:
        return dict(authorized=False, version=VERSION, reason='Autorización o informe de política inválido; revisar hash, datos independientes y criterios sin ajustar el test protegido')


def decide(signal, *, synthetic=False, authorization=None):
    if not synthetic and (authorization or {}).get('mode')=='experimental_paper':
        from .trial import decide as trial_decide
        return trial_decide(signal, authorization)
    checks=[]
    def test(name, good):checks.append(dict(name=name, ok=bool(good)))
    authorization=authorization or {}
    signal=dict(signal)
    if not synthetic and authorization.get('authorized'):
        # Expected payoffs must come from the pinned independent experiment,
        # never an HTTP signal's self-reported expected return/approval flag.
        signal.pop('expected_gross_bps',None);signal.pop('payoff_model_sha256',None)
        try:
            p=number(signal.get('probability_net'))
            bins=[b for b in authorization['payoff_bins'] if b['symbol']==signal.get('symbol')
                and number(b['probability_min'])<=p<=number(b['probability_max'])]
            if len(bins)==1:
                signal['expected_gross_bps']=bins[0]['gross_lower_bound_bps']
                signal['payoff_model_sha256']=authorization['payoff_model_sha256']
        except (KeyError,PaperError):pass
    test('validación y autorización de política',
        signal.get('accepted_validation') is True if synthetic else authorization.get('authorized') is True)
    try:
        p=number(signal.get('probability_net'))
        gross=number(signal.get('expected_gross_bps'))
        spread=number(signal.get('spread_bps'))
        net=gross-spread-2*(CRITERIA['fee_bps_per_side']+CRITERIA['slippage_bps_per_side'])
        test('probabilidad neta >= 0.80', number('.8')<=p<=1)
        test('expectativa neta >= 5 pb después de costos', spread>=0 and net>=5)
    except PaperError:
        net=None;test('probabilidad, expectativa y costos finitos disponibles', False)
    test('calidad de datos', signal.get('quality_ok') is True)
    if not synthetic:
        test('modelo y expectativa validados', authorization.get('model_sha256')==signal.get('model_sha256')
            and bool(signal.get('payoff_model_sha256'))
            and authorization.get('payoff_model_sha256')==signal.get('payoff_model_sha256'))
        test('antigüedad de datos <= 90 s', signal.get('fresh') is True)
    ok=all(c['ok'] for c in checks)
    reason='Criterios experimentales superados' if ok else '; '.join(c['name'] for c in checks if not c['ok'])
    return dict(allowed=ok, reason=reason, version=VERSION, checks=checks,
        net_expectation_bps=None if net is None else str(net))
