"""Versioned experimental execution profile; the frozen model is never edited."""
from dataclasses import dataclass

from broker.alpaca_paper import PaperError
from multiasset.settings import Settings, RULES, UNIVERSE

PROFILE = dict(version='paper-cash-10-v1', currency='USD', budget='available_cash',
    margin=False, per_entry_usd='10', max_positions=10, one_position_per_symbol=True,
    new_spy_purchases=False, stop_trigger_fraction='0.02', take_profit_fraction='0.04',
    daily_cutoff=None, protection='native_bracket_whole_single_share',
    quote_max_age_seconds=30, monitor_seconds=60, max_holding_minutes=60,
    deteriorated_observations=2, signal_max_age_seconds=90,
    execution_policy='frozen-no-trade-1.01', expected_return_required=True,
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


def entry_decision(signal, *, synthetic=False):
    """There is no approved connected buying policy. Fixtures exercise the plumbing."""
    if not synthetic:
        return False, 'Modelo congelado NO OPERAR (1.01); ninguna política experimental promovida'
    required = ('probability_net', 'expected_gross_bps', 'spread_bps', 'quality_ok', 'accepted_validation')
    if any(k not in signal for k in required):
        return False, 'Falta evidencia de probabilidad, expectativa, costos, calidad o validación'
    net = signal['expected_gross_bps'] - signal['spread_bps'] - 2 * (1 + 5)
    good = (signal['quality_ok'] is True and signal['accepted_validation'] is True
            and 0.8 <= signal['probability_net'] <= 1 and net >= 5)
    return good, 'Fixture sintético validado; expectativa neta >=5 pb' if good else 'Criterios experimentales no superados'
