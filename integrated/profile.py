"""Versioned experimental execution profile; the frozen model is never edited."""
from dataclasses import dataclass

from broker.alpaca_paper import PaperError
from multiasset.settings import Settings, RULES, UNIVERSE
from .policy import VERSION, decide

PROFILE = dict(version='paper-cash-10-v1', currency='USD', budget='available_cash',
    margin=False, per_entry_usd='10', max_positions=10, one_position_per_symbol=True,
    new_spy_purchases=False, stop_trigger_fraction='0.02', take_profit_fraction='0.04',
    daily_cutoff=None, protection='whole_bracket_or_fractional_day_stop_local_exits',
    quote_max_age_seconds=30, monitor_seconds=60, max_holding_minutes=60,
    deteriorated_observations=2, signal_max_age_seconds=90,
    execution_policy=VERSION, expected_return_required=True,
    minimum_net_expectation_bps=5, fee_bps_per_side=1, slippage_bps_per_side=5,
    stop_is_guaranteed_loss_cap=False, fractional_protection_verified=False,
    activation='manual_authenticated_session_only', promotion='manual_only')


@dataclass(frozen=True)
class CandidateSettings(Settings):
    def validate(self):
        if (tuple(self.universe) != tuple(UNIVERSE) or self.rules != RULES
                or self.environment not in {'paper', 'synthetic'} or self.feed != 'iex'
                or self.interval != 60 or self.quote_max_age != 30
                or self.limits != dict(total_capital=None, per_trade=10, max_positions=10,
                    max_exposure=1, daily_loss=None, stop_loss=.02, take_profit=.04)
                or self.protection != 'native_bracket' or not self.reviewed):
            raise PaperError('Perfil paper-cash-10-v1 alterado; requiere una nueva versión explícita')

    @property
    def pending(self):
        return []

    def require_ready(self):
        self.validate()


def settings(synthetic=False):
    obj = CandidateSettings(tuple(UNIVERSE), dict(RULES),
        dict(total_capital=None, per_trade=10, max_positions=10, max_exposure=1,
            daily_loss=None, stop_loss=.02, take_profit=.04),
        environment='synthetic' if synthetic else 'paper', reviewed=True, interval=60, quote_max_age=30)
    obj.validate()
    return obj


def entry_decision(signal, *, synthetic=False, authorization=None):
    result=decide(signal, synthetic=synthetic, authorization=authorization)
    return result['allowed'], result['reason']


def session_profile(policy):
    profile = dict(PROFILE)
    if policy.get('mode')=='experimental_paper':
        profile.update(version='paper-trial-cash-10-v1', execution_policy=policy['version'],
            expected_return_required=False, minimum_net_expectation_bps=None,
            strategy_validated=False, spy_reference_only=True, new_spy_sales=False,
            probability_net_min=.8)
    return profile
