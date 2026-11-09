"""Causal variables shared verbatim by training and inference; no gap filling."""
import numpy as np
import pandas as pd

from .common import ResearchError, VERSION, cost_rates, digest

FEATURES = ['return_1', 'return_5', 'return_20', 'volatility_20', 'range_20',
            'sma_distance_20', 'log_dollar_volume', 'relative_volume_20', 'log_trades',
            'spy_return_1', 'spy_return_5', 'spy_volatility_20', 'relative_return_5',
            'time_sin', 'time_cos']
TARGETS = ['up_5m', 'net_positive']


def contract(cfg):
    obj = dict(version=VERSION, names=FEATURES, dtype='float64', bar_minutes=1, horizon_minutes=5,
               reference='SPY', tradable_exclusions=['SPY'], feed=cfg['feed'], adjustment='raw',
               warmup='21 consecutive regular-session bars for asset and SPY; reset at gaps/session boundaries',
               source_timestamp='bar_start_UTC', signal_time='bar_start + 1 minute (closed bar)',
               available_time='signal_time + 1 second', entry_time='signal_time + 1 minute',
               forecast_end='signal_time + 5 minutes', target_observed_time='forecast_end + 1 minute',
               up_5m='close[t+5] > close[t]; zero return is class 0',
               net_positive='net executable return open[t+6]/open[t+2] after configured round-trip costs > 0',
               holding_minutes=4, costs=cfg['costs'],
               formulas={
                   'return_1': 'log(close[t]/close[t-1])', 'return_5': 'log(close[t]/close[t-5])',
                   'return_20': 'log(close[t]/close[t-20])',
                   'volatility_20': 'sample std(ddof=1) of last 20 one-minute log returns',
                   'range_20': 'mean((high-low)/close) over last 20 bars; not quoted spread',
                   'sma_distance_20': 'close / mean(last 20 closes) - 1',
                   'log_dollar_volume': 'log1p(close*volume) for current closed bar',
                   'relative_volume_20': 'volume / mean(last 20 volumes)', 'log_trades': 'log1p(trade_count)',
                   'spy_return_1': 'SPY return_1 at identical timestamp',
                   'spy_return_5': 'SPY return_5 at identical timestamp',
                   'spy_volatility_20': 'SPY volatility_20 at identical timestamp',
                   'relative_return_5': 'return_5 - spy_return_5',
                   'time_sin': 'sin(2*pi*minute_from_session_open/390)',
                   'time_cos': 'cos(2*pi*minute_from_session_open/390)'})
    obj['sha256'] = digest(obj)
    return obj


def _asset_variables(bars):
    df = bars.sort_values(['symbol', 'timestamp']).copy()
    reset = ((df.symbol != df.symbol.shift()) | (df.session != df.session.shift()) |
             (df.timestamp.diff() != pd.Timedelta(minutes=1)))
    df['_segment'] = reset.cumsum()
    g = df.groupby('_segment', sort=False)
    for lag in [1, 5, 20]:
        df[f'return_{lag}'] = np.log(df.close / g.close.shift(lag))
    r = df.groupby('_segment', sort=False)['return_1']
    df['volatility_20'] = r.rolling(20, min_periods=20).std(ddof=1).reset_index(level=0, drop=True)
    df['range_20'] = ((df.high - df.low) / df.close).groupby(df['_segment'], sort=False).rolling(20, min_periods=20).mean().reset_index(level=0, drop=True)
    df['sma_distance_20'] = df.close / g.close.rolling(20, min_periods=20).mean().reset_index(level=0, drop=True) - 1
    df['log_dollar_volume'] = np.log1p(df.close * df.volume)
    df['relative_volume_20'] = df.volume / g.volume.rolling(20, min_periods=20).mean().reset_index(level=0, drop=True)
    df['log_trades'] = np.log1p(df.trade_count)
    df['time_sin'] = np.sin(2 * np.pi * df.minute / 390)
    df['time_cos'] = np.cos(2 * np.pi * df.minute / 390)
    df['signal_time'] = df.timestamp + pd.Timedelta(minutes=1)
    df['available_time'] = df.signal_time + pd.Timedelta(seconds=1)
    return df


def variables(bars):
    df = _asset_variables(bars)
    spy = df[df.symbol == 'SPY'][['timestamp', 'return_1', 'return_5', 'volatility_20']].rename(
        columns={'return_1': 'spy_return_1', 'return_5': 'spy_return_5', 'volatility_20': 'spy_volatility_20'})
    if spy.empty:
        raise ResearchError('SPY market reference missing; no predictions generated.')
    df = df.merge(spy, on='timestamp', how='left', validate='many_to_one')
    df['relative_return_5'] = df.return_5 - df.spy_return_5
    return df


def labeled(bars, cfg):
    df = variables(bars)
    g = df.groupby('_segment', sort=False)
    # Shifts stay strictly within each uninterrupted symbol/session segment.
    df['entry_price_proxy'] = g.open.shift(-2)
    df['exit_price_proxy'] = g.open.shift(-6)
    df['future_close'] = g.close.shift(-5)
    df['entry_time'] = df.signal_time + pd.Timedelta(minutes=1)
    df['forecast_end'] = df.signal_time + pd.Timedelta(minutes=5)
    df['target_observed_time'] = df.forecast_end + pd.Timedelta(minutes=1)
    df['future_return_5m'] = df.future_close / df.close - 1
    impact, fee = cost_rates(cfg)
    df['net_return'] = (df.exit_price_proxy * (1 - impact) * (1 - fee) /
                        (df.entry_price_proxy * (1 + impact) * (1 + fee)) - 1)
    cols = FEATURES + ['entry_price_proxy', 'exit_price_proxy', 'future_close', 'net_return', 'future_return_5m']
    valid = np.isfinite(df[cols].to_numpy()).all(axis=1)
    out = df[valid].copy()
    out['up_5m'] = (out.future_return_5m > 0).astype(int)
    out['net_positive'] = (out.net_return > 0).astype(int)
    return out.sort_values(['signal_time', 'symbol']).reset_index(drop=True)


def feature_matrix(frame, names=FEATURES):
    if list(names) != FEATURES or not set(FEATURES).issubset(frame.columns):
        raise ResearchError('Feature contract/order mismatch.')
    x = frame[FEATURES].to_numpy(dtype='float64')
    if x.ndim != 2 or x.shape[1] != len(FEATURES) or not len(x) or not np.isfinite(x).all():
        raise ResearchError('Expected nonempty finite 2D matrix matching feature contract.')
    return x