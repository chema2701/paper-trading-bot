"""Inference only, using the original unmodified 47f3f93 research artifacts."""
from pathlib import Path

import numpy as np
import pandas as pd
from threadpoolctl import threadpool_limits

from research.predictive.experiment import load_run
from research.predictive.features import FEATURES, variables
from research.predictive.model import predict_frame

from .common import EXPECTED_FROZEN_SHA, EXPECTED_MODEL_SHA, ObservationError, read_json, sha


def inspect_model(run_root):
    run = Path(run_root)
    if sha(run/'frozen.json') != EXPECTED_FROZEN_SHA or sha(run/'bundle.joblib') != EXPECTED_MODEL_SHA:
        raise ObservationError('frozen_artifact_changed', 'No coincide el artefacto congelado de 47f3f93.')
    frozen = read_json(run/'frozen.json')
    if frozen['config']['feed'] != 'iex' or any(v != 1.01 for v in frozen['thresholds'].values()):
        raise ObservationError('frozen_policy_changed')
    return frozen


class FrozenPredictor:
    def __init__(self, run_root):
        self.run_root = Path(run_root)
        inspect_model(self.run_root)
        self.frozen, models = load_run(self.run_root)
        self.family = self.frozen['champion']
        self.model = models[self.family]

    def infer(self, regular, at):
        inspect_model(self.run_root)
        if regular.empty:
            return [], {}
        frame = variables(regular)
        frame = frame.sort_values(['timestamp','symbol']).groupby('symbol',as_index=False).tail(1).copy()
        finite = pd.Series(np.isfinite(frame[FEATURES].to_numpy()).all(axis=1), index=frame.index)
        eligible = frame.symbol.isin(self.frozen['eligible_symbols'])
        at = pd.Timestamp(at)
        frame['entry_time'] = frame.signal_time + pd.Timedelta(minutes=1)
        frame['forecast_end'] = frame.signal_time + pd.Timedelta(minutes=5)
        frame['target_observed_time'] = frame.forecast_end + pd.Timedelta(minutes=1)
        fresh = (frame.available_time <= at) & (at + pd.Timedelta(seconds=2) < frame.entry_time)
        inside = frame.minute+6 < frame.session_minutes
        ready = finite & eligible & fresh & inside
        states = {}
        for i,row in frame.iterrows():
            states[row.symbol] = ('ready' if ready.loc[i] else 'reference' if row.symbol=='SPY'
                                 else 'not_eligible' if not eligible.loc[i]
                                 else 'insufficient_consecutive_bars' if not finite.loc[i]
                                 else 'outside_session_horizon' if not inside.loc[i]
                                 else 'stale_or_late_bar')
        selected = frame[ready].copy()
        if selected.empty:
            return [],states
        with threadpool_limits(limits=1):
            predictions = predict_frame(self.model,selected)
        out = []
        for (_,row),(_,p) in zip(selected.iterrows(),predictions.iterrows()):
            out.append(dict(symbol=row.symbol, session=row.session, timestamp=row.timestamp.isoformat(),
                signal_time=row.signal_time.isoformat(), assumed_available_time=row.available_time.isoformat(),
                entry_time=row.entry_time.isoformat(), forecast_end=row.forecast_end.isoformat(),
                target_observed_time=row.target_observed_time.isoformat(), valid_until=row.entry_time.isoformat(),
                p_up_5m=float(p.p_up_5m), p_net=float(p.p_net), expected_net=float(p.expected_net),
                predictive_entropy_nats=float(p.predictive_entropy_nats),
                return_q05=float(p.calibration_bin_q05),return_q50=float(p.calibration_bin_q50),return_q95=float(p.calibration_bin_q95),
                calibration_bin_samples=int(p.calibration_bin_samples),calibration_bin_fallback=bool(p.calibration_bin_global_fallback),
                feature_names=list(FEATURES),feature_values=[float(v) for v in row[FEATURES]],
                observed_close=float(row.close), model_family=self.family, model_version=self.frozen['version'],
                model_sha256=self.frozen['bundle_sha256'], feature_contract_sha256=self.frozen['feature_contract']['sha256'],
                horizon_minutes=5, policy='no_operar', threshold=1.01,
                costs=self.frozen['config']['costs'], executor_connected=False, historical_test=False))
        return out,states