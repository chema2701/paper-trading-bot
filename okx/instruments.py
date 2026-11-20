"""OKX instrument specifications and order sizing for the per-entry budget.

Sizing rule (same as the MEXC profile, applied with OKX's REAL specs):
  nominal exposure + estimated entry fee <= per_entry_usd   (default 10 USDT)
  SPOT: sz is base currency (multiple of lotSz, >= minSz).
  SWAP (linear, USDT-settled): sz is contracts (multiple of lotSz, >= minSz); nominal = sz * ctVal * price.
  Leverage only sets the margin (nominal / leverage); it never multiplies the budget.
If the smallest valid order does not fit, the entry is discarded with the reason (never rounded up).
"""
from dataclasses import dataclass
from decimal import ROUND_DOWN, ROUND_UP, Decimal

D = Decimal
SLIPPAGE = D('0.0015')     # marketable IOC limit: at most 0.15 % beyond the touch (price protection, not a guarantee)
EXIT_SLIPPAGE = D('0.003')
DEFAULT_FEES = dict(SPOT=D('0.002'), SWAP=D('0.001'))   # conservative fallback if OKX did not report the rate
STABLES = {'USDC', 'USD1', 'FDUSD', 'TUSD', 'DAI', 'USDE', 'PYUSD', 'USDP', 'USDD', 'BUSD', 'USDT', 'USDG', 'RLUSD', 'EUR', 'EURT'}


class SizingError(ValueError):
    pass


@dataclass(frozen=True)
class Instrument:
    inst_id: str
    inst_type: str            # SPOT | SWAP
    base: str
    quote: str
    settle: str
    tick: Decimal
    lot: Decimal
    min_sz: Decimal
    ct_val: Decimal           # base units per contract (1 for spot)
    ct_type: str
    state: str
    max_mkt_sz: Decimal | None
    max_lmt_sz: Decimal | None

    @property
    def market(self):
        return 'spot' if self.inst_type == 'SPOT' else 'futures'

    @property
    def tradable(self):
        return self.state == 'live'

    def to_dict(self):
        return dict(inst_id=self.inst_id, inst_type=self.inst_type, base=self.base, quote=self.quote, settle=self.settle,
                    tick=str(self.tick), lot=str(self.lot), min_sz=str(self.min_sz), ct_val=str(self.ct_val), state=self.state)


def _d(value, default=None):
    try:
        return D(str(value)) if value not in (None, '') else default
    except ArithmeticError:
        return default


def parse(item):
    """Instrument from /api/v5/public/instruments; None when not supported by this integration."""
    kind = item.get('instType')
    if kind == 'SPOT':
        base, quote = item.get('baseCcy'), item.get('quoteCcy')
        if quote != 'USDT' or base in STABLES:
            return None
        return Instrument(item['instId'], 'SPOT', base, quote, quote, _d(item['tickSz']), _d(item['lotSz']), _d(item['minSz']),
                          D(1), '', item.get('state', ''), _d(item.get('maxMktSz')), _d(item.get('maxLmtSz')))
    if kind == 'SWAP':
        if item.get('ctType') != 'linear' or item.get('settleCcy') != 'USDT':
            return None
        base = item.get('ctValCcy') or item['instId'].split('-')[0]
        if base in STABLES:
            return None
        return Instrument(item['instId'], 'SWAP', base, 'USDT', 'USDT', _d(item['tickSz']), _d(item['lotSz']), _d(item['minSz']),
                          _d(item['ctVal']), 'linear', item.get('state', ''), _d(item.get('maxMktSz')), _d(item.get('maxLmtSz')))
    return None


def floor_to(value, step):
    return (value / step).to_integral_value(ROUND_DOWN) * step


def ceil_to(value, step):
    return (value / step).to_integral_value(ROUND_UP) * step


def limit_price(inst, side, bid, ask, slippage=SLIPPAGE):
    """Marketable IOC price: buy at most ask*(1+s) (rounded down), sell at least bid*(1-s) (rounded up)."""
    if side == 'buy':
        return floor_to(ask * (1 + slippage), inst.tick)
    return ceil_to(bid * (1 - slippage), inst.tick)


def entry_size(inst, price, budget, fee_rate):
    """(sz, nominal, fee). `price` must be the worst price the order may fill at (the IOC limit)."""
    if price <= 0:
        raise SizingError('Precio no válido')
    unit = inst.ct_val
    raw = budget / (price * unit * (1 + fee_rate))
    sz = floor_to(raw, inst.lot)
    smallest = max(inst.min_sz, inst.lot)
    if sz < smallest:
        need = smallest * unit * price * (1 + fee_rate)
        what = f'{smallest} contratos (ctVal {inst.ct_val} {inst.base})' if inst.inst_type == 'SWAP' else f'{smallest} {inst.base}'
        raise SizingError(f'La orden mínima de {inst.inst_id} ({what}) cuesta {need:.4f} USDT con comisión: '
                          f'no cabe en {budget} USDT. Entrada descartada.')
    limit = inst.max_lmt_sz
    if limit is not None and limit > 0 and sz > limit:
        sz = floor_to(limit, inst.lot)
    nominal = sz * unit * price
    fee = nominal * fee_rate
    if nominal + fee > budget:
        raise SizingError('Error de redondeo: la orden excedería el presupuesto')
    return sz, nominal, fee


def levels(direction, price, stop_pct, take_pct, tick):
    """Stop and take-profit rounded toward the entry (loss never above stop_pct)."""
    if direction == 'long':
        return ceil_to(price * (1 - stop_pct), tick), floor_to(price * (1 + take_pct), tick)
    return floor_to(price * (1 + stop_pct), tick), ceil_to(price * (1 - take_pct), tick)
