"""Event-time long-only replay. No ideal stop fills and no broker/state access."""
from collections import Counter

import numpy as np
import pandas as pd

from .common import ResearchError, cost_rates


def equity_metrics(equity, initial):
    if equity.empty:
        return dict(net_pnl_usd=0., net_return=0., max_drawdown=0., daily_var95=None, daily_es95=None)
    e = equity.equity.to_numpy(float)
    peak = np.maximum.accumulate(np.r_[initial, e])[1:]
    daily = equity.groupby('session').equity.last()
    returns = np.diff(np.r_[initial, daily.to_numpy()]) / np.r_[initial, daily.to_numpy()[:-1]]
    q = float(np.quantile(returns, .05))
    return dict(net_pnl_usd=float(e[-1] - initial), net_return=float(e[-1] / initial - 1),
                max_drawdown=float(np.max(1 - e / peak)),
                daily_var95=float(max(0., -q)), daily_es95=float(max(0., -returns[returns <= q].mean())),
                tail_estimation_sessions=len(returns), annualized=False)


def replay(predictions, bars, calendar, cfg, threshold, cost_multiplier=1.):
    """Signal variables only select orders; future label/return columns are never read.

    At minute m: process due exits, due entries, marks, and closed-bar stop
    observations; signals based on bar m-1 become available at m+1s, scheduled
    entry at m+1min. All reservations consume cash and slots immediately.
    """
    sim = cfg['simulation']
    initial, cash = float(sim['initial_cash_usd']), float(sim['initial_cash_usd'])
    impact, fee = cost_rates(cfg, cost_multiplier)
    if not 0 <= threshold <= 1.01 or predictions.empty:
        raise ResearchError('Replay requires finite threshold and nonempty predictions/calendar.')
    sessions = sorted(calendar.session.unique())
    grid = calendar[calendar.session.isin(sessions)].sort_values('timestamp')
    market = bars[bars.session.isin(sessions)]
    prices = {(r.symbol, r.timestamp): (r.open, r.low) for r in market.itertuples(index=False)}
    signals = {t: g.sort_values(['expected_net', 'p_net', 'symbol'], ascending=[False, False, True])
               for t, g in predictions.groupby('signal_time', sort=False)}
    positions, pending, cooldown, last = {}, {}, {}, {}
    events, equity, trades = [], [], []
    rejected, max_used, max_reserved, stale_marks = Counter(), 0, 0., 0

    def sale(symbol, position, now, price, reason):
        nonlocal cash
        sell = price * (1 - impact)
        gross = position['qty'] * sell
        sell_fee = gross * fee
        proceeds = gross - sell_fee
        cash += proceeds
        pnl = proceeds - position['budget']
        trade = dict(symbol=symbol, signal_time=position['signal_time'], entry_time=position['entry_time'],
                     exit_time=now, entry=position['fill'], exit=sell, qty=position['qty'],
                     budget_usd=position['budget'], pnl_usd=pnl, net_return=pnl / position['budget'],
                     total_fees_usd=position['entry_fee'] + sell_fee,
                     total_impact_usd=position['entry_impact'] + position['qty'] * price * impact,
                     reason=reason, p_net=position['p_net'])
        trades.append(trade)
        events.append(dict(timestamp=now, symbol=symbol, event='sell', reason=reason,
                           qty=position['qty'], price=sell, fees_usd=sell_fee, cash=cash))
        cooldown[symbol] = now + pd.Timedelta(minutes=1)

    for row in grid.itertuples(index=False):
        now = row.timestamp
        # Only prices at this timestamp are used to execute previously scheduled events.
        for symbol, p in list(positions.items()):
            quote = prices.get((symbol, now))
            if now >= p['exit_due'] and quote:
                sale(symbol, p, now, quote[0], p['exit_reason'])
                del positions[symbol]
        for symbol, p in list(pending.items()):
            if p['entry_time'] <= now:
                quote = prices.get((symbol, now))
                if not quote or now != p['entry_time'] or p['forecast_end'] <= now:
                    rejected['missing_or_late_entry_price'] += 1
                    del pending[symbol]
                    continue
                budget = p['budget']
                fill = quote[0] * (1 + impact)
                qty = budget / (fill * (1 + fee))
                entry_fee = qty * fill * fee
                cash -= budget
                if cash < -1e-8:
                    raise ResearchError('Replay attempted margin use.')
                positions[symbol] = dict(p, qty=qty, fill=fill, entry_fee=entry_fee,
                                         entry_impact=qty * quote[0] * impact,
                                         exit_due=p['forecast_end'], exit_reason='horizon')
                events.append(dict(timestamp=now, symbol=symbol, event='buy', reason='frozen_signal',
                                   qty=qty, price=fill, fees_usd=entry_fee, cash=cash))
                del pending[symbol]
        # An OHLC low is observable only after the entire preceding bar has closed.
        previous = now - pd.Timedelta(minutes=1)
        for symbol, p in positions.items():
            quote = prices.get((symbol, now))
            if quote:
                last[symbol] = quote[0]
            else:
                stale_marks += 1
            prior = prices.get((symbol, previous))
            if prior and previous >= p['entry_time']:
                approximate_liquidation = prior[1] * (1 - impact) * (1 - fee) * p['qty']
                if approximate_liquidation <= p['budget'] * (1 - sim['stop_fraction']):
                    due = now + pd.Timedelta(minutes=1)
                    if due < p['exit_due']:
                        p.update(exit_due=due, exit_reason='closed_bar_loss_trigger')
        group = signals.get(now)
        if group is not None:
            for s in group.itertuples(index=False):
                if s.symbol == 'SPY':
                    rejected['SPY_reference_only'] += 1
                    continue
                if s.p_net < threshold or s.expected_net <= 0:
                    rejected['probability_or_expectation'] += 1
                    continue
                if s.symbol in positions or s.symbol in pending or cooldown.get(s.symbol, now) > now:
                    rejected['existing_pending_or_cooldown'] += 1
                    continue
                used = len(positions) + len(pending) + sim['existing_position_slots']
                if used >= sim['max_positions']:
                    rejected['position_slots'] += 1
                    continue
                free = cash - sum(p['budget'] for p in pending.values())
                budget = min(float(sim['entry_usd']), free)
                if budget < 1.:
                    rejected['unreserved_cash'] += 1
                    continue
                pending[s.symbol] = dict(signal_time=s.signal_time, entry_time=s.entry_time,
                                          forecast_end=s.forecast_end, p_net=float(s.p_net), budget=budget)
                events.append(dict(timestamp=s.available_time, symbol=s.symbol, event='reserve',
                                   reason='signal_available', qty=None, price=None, fees_usd=0., cash=cash))
        reserved = sum(p['budget'] for p in pending.values())
        used = len(positions) + len(pending) + sim['existing_position_slots']
        max_used, max_reserved = max(max_used, used), max(max_reserved, reserved)
        if reserved > cash + 1e-8 or used > sim['max_positions']:
            raise ResearchError('Replay violated shared cash/position reservations.')
        marked = sum(p['qty'] * last.get(s, p['fill']) for s, p in positions.items())
        equity.append(dict(timestamp=now, session=row.session, cash=cash, reserved_cash=reserved,
                           open_positions=len(positions), pending=len(pending), equity=cash + marked))
    if positions or pending:
        raise ResearchError('Unresolved simulated positions/pending entries at replay end; no fabricated liquidation.')
    eq, fills, closed = pd.DataFrame(equity), pd.DataFrame(events), pd.DataFrame(trades)
    report = equity_metrics(eq, initial)
    report.update(trades=len(closed), win_rate=float((closed.pnl_usd > 0).mean()) if len(closed) else None,
                  turnover_notional_usd=float(closed.budget_usd.sum() * 2) if len(closed) else 0.,
                  fees_usd=float(closed.total_fees_usd.sum()) if len(closed) else 0.,
                  spread_slippage_impact_usd=float(closed.total_impact_usd.sum()) if len(closed) else 0.,
                  worst_trade_usd=float(closed.pnl_usd.min()) if len(closed) else None,
                  max_slots_including_inherited_and_pending=max_used, max_reserved_cash=max_reserved,
                  stale_mark_observations=stale_marks, rejected=dict(rejected), threshold=threshold,
                  cost_multiplier=cost_multiplier, initial_cash_usd=initial,
                  inherited_slots=sim['existing_position_slots'],
                  equity_basis='minute-open marks; intraminute extrema not a continuous-time drawdown',
                  stop_basis='closed-bar low triggers later market exit; not a guaranteed maximum loss')
    return report, closed, eq, fills


def benchmarks(bars, calendar, sessions, cfg):
    spy = bars[(bars.symbol == 'SPY') & bars.session.isin(sessions)].sort_values('timestamp')
    initial = cfg['simulation']['initial_cash_usd']
    if spy.empty:
        return dict(no_trade=dict(net_return=0., net_pnl_usd=0.), spy_buy_hold=dict(available=False))
    impact, fee = cost_rates(cfg)
    first, final = spy.iloc[0], spy.iloc[-1]
    qty = initial / (first.open * (1 + impact) * (1 + fee))
    values = qty * spy.close.to_numpy(float)
    values[-1] *= (1 - impact) * (1 - fee)
    eq = pd.DataFrame(dict(equity=values, session=spy.session, timestamp=spy.timestamp))
    report = equity_metrics(eq, initial)
    report.update(available=True, entry_time=str(first.timestamp), exit_time=str(final.timestamp + pd.Timedelta(minutes=1)),
                  price_only_no_dividends=True, diagnostic_benchmark_only_SPY_not_a_strategy_purchase=True,
                  fees_usd=float(qty * first.open * (1 + impact) * fee + qty * final.close * (1 - impact) * fee),
                  spread_slippage_impact_usd=float(qty * (first.open + final.close) * impact))
    return dict(no_trade=dict(net_return=0., net_pnl_usd=0., max_drawdown=0., trades=0),
                spy_buy_hold=report,
                legacy_rules=dict(available=False,
                    reason='Original daily SMA200/rules require at least 200 prior full daily bars and their own holding/execution policy. This minute dataset has fewer prior sessions. No intraday surrogate of the rule score is presented.'))