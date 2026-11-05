"""Versioned rules and explicit, fail-closed financial configuration."""
import hashlib
import json
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from broker.alpaca_paper import PaperError, number, regular_path

UNIVERSE = 'SPY QQQ DIA IWM VTI VOO IVV RSP XLK XLF XLE XLV XLI XLP XLY XLU XLB XLRE XLC TLT IEF SHY BND GLD IAU SLV USO AAPL MSFT NVDA AMZN GOOGL META BRK.B JPM V MA UNH JNJ PG HD COST WMT KO PEP'.split()
RULES = dict(version='trend-momentum-v1', fast=50, slow=200, momentum=20,
             min_momentum=0.01, max_volatility=0.45, min_dollar_volume=500000,
             min_price=5, max_spread_bps=30, min_score=60)
LIMIT_NAMES = ('total_capital', 'per_trade', 'max_positions', 'max_exposure',
               'daily_loss', 'stop_loss', 'take_profit')


def encoded(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), allow_nan=False)


@dataclass(frozen=True)
class Settings:
    universe: tuple
    rules: dict
    limits: dict
    environment: str = 'paper'
    reviewed: bool = False
    feed: str = 'iex'
    interval: int = 120
    quote_max_age: int = 60
    requests_per_minute: int = 150
    protection: str = 'native_bracket'

    @classmethod
    def parse(cls, data):
        required = {'version', 'universe', 'rules', 'limits', 'environment', 'reviewed',
                    'feed', 'interval', 'quote_max_age', 'requests_per_minute', 'protection'}
        if not isinstance(data, dict) or set(data) != required or data['version'] != 1:
            raise PaperError('Configuración multiactivo v1 inválida')
        obj = cls(**{k: v for k, v in data.items() if k != 'version'})
        obj.validate()
        return obj

    def validate(self):
        if (not isinstance(self.universe, (list, tuple)) or not 40 <= len(self.universe) <= 100
                or len(set(self.universe)) != len(self.universe) or 'SPY' not in self.universe
                or any(not isinstance(s, str) or not re.fullmatch(r'[A-Z]{1,5}(?:\.[A-Z])?', s) for s in self.universe)):
            raise PaperError('Universo: 40..100 símbolos únicos de EE. UU., incluyendo SPY')
        if (self.environment not in {'paper', 'synthetic'} or type(self.reviewed) is not bool
                or self.feed not in {'iex', 'sip'} or self.protection != 'native_bracket'):
            raise PaperError('Entorno, feed o protección no admitidos')
        for name, value, low, high in [('interval', self.interval, 60, 3600),
                ('quote_max_age', self.quote_max_age, 5, 120),
                ('requests_per_minute', self.requests_per_minute, 1, 150)]:
            if type(value) is not int or not low <= value <= high:
                raise PaperError('Parámetro técnico inválido: ' + name)
        if not isinstance(self.rules, dict) or set(self.rules) != set(RULES) or self.rules['version'] != RULES['version']:
            raise PaperError('Reglas/version no admitidas')
        r = self.rules
        if any(type(r[k]) is not int for k in ['fast', 'slow', 'momentum']):
            raise PaperError('Ventanas de estrategia inválidas')
        if not 2 <= r['momentum'] <= r['fast'] < r['slow'] <= 250:
            raise PaperError('Ventanas de estrategia fuera de rango')
        ranges = {'min_momentum': (0, 1), 'max_volatility': (0.01, 2), 'min_dollar_volume': (1, 1e12),
                  'min_price': (1, 10000), 'max_spread_bps': (1, 100), 'min_score': (0, 100)}
        for k, (low, high) in ranges.items():
            if type(r[k]) not in (int, float) or not number(low) <= number(r[k]) <= number(high):
                raise PaperError('Regla fuera de rango: ' + k)
        if not isinstance(self.limits, dict) or set(self.limits) != set(LIMIT_NAMES):
            raise PaperError('Deben declararse todos los límites financieros, aun si están pendientes')
        # Validate specified values even before the full set is configured.
        for k in LIMIT_NAMES:
            if self.limits[k] is not None and number(self.limits[k]) <= 0:
                raise PaperError('Límite debe ser positivo: ' + k)
        if self.limits['max_positions'] is not None and (type(self.limits['max_positions']) is not int
                or not 1 <= self.limits['max_positions'] <= len(self.universe)):
            raise PaperError('max_positions debe ser un entero válido')
        for k in ['max_exposure', 'stop_loss', 'take_profit']:
            if self.limits[k] is not None and number(self.limits[k]) >= 1:
                raise PaperError(k + ' debe ser una fracción menor que 1')
        if not self.pending:
            if number(self.limits['per_trade']) > number(self.limits['total_capital']):
                raise PaperError('Importe por operación excede capital total')
            if number(self.limits['daily_loss']) >= number(self.limits['total_capital']):
                raise PaperError('Pérdida diaria debe ser menor que capital total')

    @property
    def pending(self):
        return [k for k in LIMIT_NAMES if self.limits[k] is None]

    @property
    def fingerprint(self):
        return hashlib.sha256(encoded(self.__dict__).encode()).hexdigest()

    def require_ready(self):
        self.validate()
        if self.pending or not self.reviewed:
            raise PaperError('Operativa bloqueada: configure todos los límites y reviewed=true tras revisarlos')


def load_settings(path):
    path = regular_path(path)
    try:
        return Settings.parse(json.loads(path.read_text(encoding='utf-8-sig')))
    except (OSError, ValueError, TypeError):
        raise PaperError('Falta configuración multiactivo válida; use el ejemplo sin credenciales') from None


def example():
    return dict(version=1, universe=UNIVERSE, rules=RULES, limits=dict.fromkeys(LIMIT_NAMES),
                environment='paper', reviewed=False, feed='iex', interval=120,
                quote_max_age=60, requests_per_minute=150, protection='native_bracket')
