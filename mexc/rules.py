"""Exchange rules parsed from official public endpoints, with exact Decimal checks.

Spot:    GET /api/v3/exchangeInfo  (baseSizePrecision = min quantity/step,
         quoteAmountPrecision = min order amount, quotePrecision = price decimals)
Futures: GET /api/v1/contract/detail (contractSize, priceUnit, volUnit, minVol,
         maxVol, min/maxLeverage, maintenance/initial margin, fees, state, apiAllowed)
"""
from dataclasses import dataclass
from decimal import Decimal, ROUND_DOWN, InvalidOperation


class RuleError(ValueError):
    """Order rejected locally before reaching the (simulated) venue."""


def D(value):
    try:
        number = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        raise RuleError(f'Valor numérico inválido: {value!r}') from None
    if not number.is_finite():
        raise RuleError('Valor numérico no finito')
    return number


def on_step(value, step):
    return step > 0 and (value / step) == (value / step).to_integral_value()


def floor_step(value, step):
    if step <= 0:     # MEXC publishes baseSizePrecision="0" on many spot pairs: no usable quantity step, never divide by it
        raise RuleError('MEXC no publica un paso de cantidad utilizable para este par (baseSizePrecision=0): no operable')
    return (value / step).to_integral_value(rounding=ROUND_DOWN) * step


@dataclass(frozen=True)
class SpotRules:
    symbol: str
    base: str
    quote: str
    online: bool
    trading_allowed: bool
    order_types: tuple
    side_type: int                 # 1 all, 2 buy only, 3 sell only, 4 close
    qty_step: Decimal              # quantity increment = 10^-baseAssetPrecision (decimals of the base asset)
    price_decimals: int            # quotePrecision
    min_quote: Decimal             # quoteAmountPrecision ("min order amount")
    min_quote_market: Decimal
    max_quote: Decimal
    maker_fee: Decimal
    taker_fee: Decimal
    min_qty: Decimal = D(0)        # baseSizePrecision = "min order quantity" (official docs); 0 = no minimum published

    @classmethod
    def parse(cls, item):
        """Official MEXC Spot v3 docs (Exchange Information): baseSizePrecision = "min order quantity",
        quoteAmountPrecision = "min order amount", baseAssetPrecision = "base Asset Precision" (decimals). No LOT_SIZE /
        stepSize is documented. Public trades (26/11/2026, 72 pairs) never show more decimals than baseAssetPrecision,
        so the quantity increment is 10^-baseAssetPrecision and baseSizePrecision is only a minimum (often "0")."""
        try:
            decimals = item['baseAssetPrecision']
            if decimals is None or int(decimals) < 0:
                raise RuleError('exchangeInfo sin baseAssetPrecision válido: no se conoce la precisión de cantidad')
            return cls(item['symbol'], item['baseAsset'], item['quoteAsset'], str(item['status']) == '1',
                bool(item['isSpotTradingAllowed']), tuple(item['orderTypes']), int(item.get('tradeSideType', 1)),
                D(1).scaleb(-int(decimals)), int(item['quotePrecision']), D(item['quoteAmountPrecision']),
                D(item.get('quoteAmountPrecisionMarket', item['quoteAmountPrecision'])), D(item['maxQuoteAmount']),
                D(item['makerCommission']), D(item['takerCommission']), D(item['baseSizePrecision']))
        except (KeyError, TypeError, ValueError) as error:
            raise RuleError(f'exchangeInfo incompleto: {error}') from None

    def check(self, side, kind, quantity=None, price=None, quote_qty=None, reference_price=None):
        if not (self.online and self.trading_allowed):
            raise RuleError(f'{self.symbol}: símbolo no operable en spot (status/isSpotTradingAllowed)')
        if kind not in self.order_types:
            raise RuleError(f'{self.symbol}: tipo {kind} no admitido; MEXC lista {list(self.order_types)}')
        if side not in ('BUY', 'SELL'):
            raise RuleError('Lado inválido')
        if (self.side_type == 2 and side == 'SELL') or (self.side_type == 3 and side == 'BUY') or self.side_type == 4:
            raise RuleError(f'{self.symbol}: tradeSideType={self.side_type} no permite {side}')
        if kind in ('LIMIT', 'LIMIT_MAKER'):
            if quantity is None or price is None:
                raise RuleError('LIMIT requiere cantidad y precio')
            quantity, price = D(quantity), D(price)
            if price <= 0 or -price.as_tuple().exponent > self.price_decimals:
                raise RuleError(f'Precio con más de {self.price_decimals} decimales o no positivo')
            notional, minimum = quantity * price, self.min_quote
        else:
            if (quantity is None) == (quote_qty is None):
                raise RuleError('MARKET requiere cantidad o importe en quote, no ambos')
            if quote_qty is not None:
                if side != 'BUY':
                    raise RuleError('Importe en quote solo para compra MARKET')
                notional = D(quote_qty)
                return dict(quote_qty=notional) if self._amount(notional, self.min_quote_market) else None
            quantity = D(quantity)
            if reference_price is None:
                raise RuleError('Sin cotización para validar importe mínimo')
            notional, minimum = quantity * D(reference_price), self.min_quote_market
        if quantity <= 0 or not on_step(quantity, self.qty_step):
            raise RuleError(f'Cantidad con más decimales de los que admite MEXC (incremento {self.qty_step})')
        if self.min_qty > 0 and quantity < self.min_qty:
            raise RuleError(f'Cantidad {quantity} < cantidad mínima de MEXC {self.min_qty} {self.base}')
        self._amount(notional, minimum)
        return dict(quantity=quantity, price=price, notional=notional)

    def _amount(self, notional, minimum):
        if notional < minimum:
            raise RuleError(f'Importe {notional} < mínimo {minimum} {self.quote}')
        if notional > self.max_quote:
            raise RuleError(f'Importe {notional} > máximo {self.max_quote} {self.quote}')
        return True


# Fees announced for API futures trading (announcement of 2026-03-31) override
# web/app rates; the per-contract detail may show a different value. The
# simulation charges the HIGHER of both so results are not flattered.
API_FUTURES_MAKER = Decimal('0.0001')
API_FUTURES_TAKER = Decimal('0.0005')


@dataclass(frozen=True)
class FuturesRules:
    symbol: str
    settle: str
    base: str
    contract_size: Decimal
    price_unit: Decimal
    vol_unit: Decimal
    min_vol: Decimal
    max_vol: Decimal
    min_leverage: int
    max_leverage: int
    mmr: Decimal
    imr: Decimal
    maker_fee: Decimal
    taker_fee: Decimal
    detail_maker_fee: Decimal
    detail_taker_fee: Decimal
    enabled: bool                  # state == 0
    api_allowed: bool
    open_types: int                # 1 isolated, 2 cross, 3 both
    perpetual: bool

    @classmethod
    def parse(cls, data):
        try:
            maker, taker = D(data['makerFeeRate']), D(data['takerFeeRate'])
            return cls(data['symbol'], data['settleCoin'], data['baseCoin'], D(data['contractSize']), D(data['priceUnit']),
                D(data['volUnit']), D(data['minVol']), D(data['maxVol']), int(data['minLeverage']),
                int(data['maxLeverage']), D(data['maintenanceMarginRate']), D(data['initialMarginRate']),
                max(maker, API_FUTURES_MAKER), max(taker, API_FUTURES_TAKER), maker, taker,
                int(data['state']) == 0, bool(data.get('apiAllowed', False)), int(data['positionOpenType']),
                int(data.get('futureType', 1)) == 1)
        except (KeyError, TypeError) as error:
            raise RuleError(f'contract/detail incompleto: {error}') from None

    def check(self, vol, price, leverage, open_type, opening):
        if not self.enabled:
            raise RuleError(f'{self.symbol}: contrato no habilitado (state)')
        if not self.api_allowed:
            raise RuleError(f'{self.symbol}: apiAllowed=false; MEXC no admite este contrato por API')
        vol, price = D(vol), D(price)
        if vol < self.min_vol or vol > self.max_vol or not on_step(vol, self.vol_unit):
            raise RuleError(f'Volumen debe estar entre {self.min_vol} y {self.max_vol}, múltiplo de {self.vol_unit} contratos')
        if price <= 0 or not on_step(price, self.price_unit):
            raise RuleError(f'Precio debe ser múltiplo de {self.price_unit}')
        if open_type != 1:
            raise RuleError('Solo margen aislado (openType=1) está simulado; margen cruzado pendiente')
        if self.open_types == 2:
            raise RuleError(f'{self.symbol}: el contrato no admite margen aislado')
        if opening and not (self.min_leverage <= int(leverage) <= self.max_leverage):
            raise RuleError(f'Apalancamiento fuera de [{self.min_leverage}, {self.max_leverage}] del contrato')
        return vol, price

    def notional(self, vol, price):
        return D(vol) * self.contract_size * D(price)
