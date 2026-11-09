"""Small logistic/MLP probability models, separate chronological calibration."""
import warnings

import numpy as np
from sklearn.exceptions import ConvergenceWarning
from sklearn.linear_model import LogisticRegression
from sklearn.neural_network import MLPClassifier
from sklearn.preprocessing import StandardScaler

from .common import ResearchError
from .features import TARGETS, feature_matrix
from .metrics import probability_metrics
from .splits import expanding_folds

CANDIDATES = {'logistic': [{'C': .1}, {'C': 1.}],
              'mlp': [{'hidden': [16], 'alpha': .001, 'epochs': 25},
                      {'hidden': [16, 8], 'alpha': .01, 'epochs': 25}]}


def fit_family(frame, family, params, cfg):
    # Deterministic, temporally distributed cap for this CPU experiment; no random split.
    n = min(len(frame), cfg['max_fit_rows'])
    subset = frame.iloc[np.linspace(0, len(frame)-1, n, dtype=int)]
    x = feature_matrix(subset)
    scaler = StandardScaler().fit(x)
    x = scaler.transform(x)
    result = dict(family=family, params=params, scaler=scaler, models={}, prior={},
                  fit_rows=n, fit_first_signal=str(subset.signal_time.min()),
                  fit_last_target=str(subset.target_observed_time.max()), warnings=[])
    for target in TARGETS:
        y = subset[target].to_numpy()
        if len(np.unique(y)) != 2:
            raise ResearchError(f'Training target {target} has only one class.')
        result['prior'][target] = float(y.mean())
        if family == 'prior':
            continue
        if family == 'logistic':
            model = LogisticRegression(C=params['C'], max_iter=300, random_state=cfg['seed'])
        elif family == 'mlp':
            model = MLPClassifier(hidden_layer_sizes=tuple(params['hidden']), alpha=params['alpha'],
                                  max_iter=params['epochs'], batch_size=min(512, n), learning_rate_init=.001,
                                  shuffle=False, random_state=cfg['seed'], early_stopping=False,
                                  tol=0., n_iter_no_change=100000)
        else:
            raise ResearchError('Unknown model family.')
        with warnings.catch_warnings(record=True) as caught:
            warnings.simplefilter('always', ConvergenceWarning)
            model.fit(x, y)
        result['warnings'].extend([f'{target}: {w.category.__name__}: {w.message}' for w in caught])
        result['models'][target] = model
    return result


def raw_probabilities(bundle, frame):
    x = bundle['scaler'].transform(feature_matrix(frame))
    result = {}
    for target in TARGETS:
        result[target] = (np.full(len(x), bundle['prior'][target]) if bundle['family'] == 'prior'
                          else bundle['models'][target].predict_proba(x)[:, 1])
        if not np.isfinite(result[target]).all():
            raise ResearchError('Non-finite model probability; inference halted.')
    return result


def tune_on_training(train, family, cfg):
    experiments = []
    for params in CANDIDATES[family]:
        folds = []
        for i, (fit, valid) in enumerate(expanding_folds(train)):
            model = fit_family(fit, family, params, cfg)
            probabilities = raw_probabilities(model, valid)
            metrics = {t: probability_metrics(valid[t], probabilities[t]) for t in TARGETS}
            folds.append(dict(fold=i, fit_rows=model['fit_rows'], valid_rows=len(valid),
                              fit_last_target=str(fit.target_observed_time.max()),
                              valid_first_signal=str(valid.signal_time.min()), metrics=metrics,
                              warnings=model['warnings']))
        loss = float(np.mean([f['metrics'][t]['log_loss'] for f in folds for t in TARGETS]))
        experiments.append(dict(family=family, params=params, mean_expanding_log_loss=loss, folds=folds))
        print(f'Training folds {family} {params}: mean log loss {loss:.6f}', flush=True)
    chosen = min(experiments, key=lambda e: e['mean_expanding_log_loss'])
    return chosen['params'], experiments


def logit(p):
    p = np.clip(np.asarray(p), 1e-6, 1-1e-6)
    return np.log(p / (1-p)).reshape(-1, 1)


def calibrate(bundle, frame, cfg):
    raw = raw_probabilities(bundle, frame)
    bundle['calibrators'] = {}
    for target in TARGETS:
        if frame[target].nunique() < 2:
            raise ResearchError(f'Calibration target {target} needs both observed classes.')
        if bundle['family'] == 'prior':
            # Frozen training prevalence is the untouched probabilistic baseline.
            bundle['calibrators'][target] = None
        else:
            calibrator = LogisticRegression(C=1., max_iter=300, random_state=cfg['seed'])
            calibrator.fit(logit(raw[target]), frame[target].to_numpy())
            bundle['calibrators'][target] = calibrator
    probabilities = calibrated_probabilities(bundle, frame)
    bins = np.minimum((probabilities['net_positive'] * 10).astype(int), 9)
    summaries = {}
    for b in range(10):
        selected = frame.iloc[np.where(bins == b)[0]]
        if len(selected) < 200:
            selected = frame
            fallback = True
        else:
            fallback = False
        summaries[b] = dict(mean_net=float(selected.net_return.mean()),
                            q05=float(selected.net_return.quantile(.05)),
                            q50=float(selected.net_return.quantile(.5)),
                            q95=float(selected.net_return.quantile(.95)),
                            samples=len(selected), sessions=int(selected.session.nunique()),
                            global_fallback=fallback)
    bundle['return_bins'] = summaries
    return bundle


def calibrated_probabilities(bundle, frame):
    raw = raw_probabilities(bundle, frame)
    out = {}
    for t in TARGETS:
        cal = bundle['calibrators'][t]
        out[t] = raw[t] if cal is None else cal.predict_proba(logit(raw[t]))[:, 1]
    return out


def predict_frame(bundle, frame):
    p = calibrated_probabilities(bundle, frame)
    cols = ['symbol', 'timestamp', 'session', 'signal_time', 'available_time']
    for name in ['entry_time', 'forecast_end', 'target_observed_time', 'up_5m', 'net_positive', 'future_return_5m', 'net_return']:
        if name in frame:
            cols.append(name)
    out = frame[cols].copy()
    out['p_up_5m'] = p['up_5m']
    out['p_net'] = p['net_positive']
    bins = np.minimum((p['net_positive'] * 10).astype(int), 9)
    out['expected_net'] = [bundle['return_bins'][b]['mean_net'] for b in bins]
    for key in ['q05', 'q50', 'q95', 'samples', 'sessions', 'global_fallback']:
        out['calibration_bin_' + key] = [bundle['return_bins'][b][key] for b in bins]
    q = np.clip(p['net_positive'], 1e-12, 1-1e-12)
    out['predictive_entropy_nats'] = -q * np.log(q) - (1-q) * np.log(1-q)
    return out