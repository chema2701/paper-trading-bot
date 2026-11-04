"""Official Alpaca Trading REST v2, exclusively paper. No SDK/dependencies.

No network or configuration access at import. Exceptions never include remote
bodies, headers, credentials or transport exception text.
"""
import http.client
import json
import re
import ssl
import uuid
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from pathlib import Path
from urllib.parse import urlencode, urlsplit

PAPER_URL = "https://paper-api.alpaca.markets"
MODE = "alpaca_paper"
ROOT = Path(__file__).absolute().parent.parent
CONFIG_PATH = ROOT / "config" / "alpaca-paper.local.json"


class PaperError(RuntimeError):
    pass


class UncertainResponse(PaperError):
    pass


class APIError(PaperError):
    def __init__(self, status):
        self.status = status
        super().__init__(f"Alpaca paper: HTTP {status}; detalles remotos ocultos")


def number(value):
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise PaperError("Valor monetario/cantidad inválido") from None
    if not result.is_finite():
        raise PaperError("Valor monetario/cantidad no finito")
    return result


def regular_path(path):
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, "is_junction") and part.is_junction()):
            raise PaperError("No se permiten enlaces/junctions en rutas paper")
    return path


@dataclass(frozen=True)
class Config:
    account_id: str
    key_id: str = field(default="", repr=False)
    secret: str = field(default="", repr=False)
    mode: str = MODE
    base_url: str = PAPER_URL
    root: Path = ROOT

    def __post_init__(self):
        if self.mode != MODE or self.base_url != PAPER_URL:
            raise PaperError("Solo alpaca_paper y el endpoint paper exacto están permitidos")
        try:
            if str(uuid.UUID(self.account_id)) != self.account_id:
                raise ValueError
        except (ValueError, AttributeError, TypeError):
            raise PaperError("Configure el UUID exacto de la cuenta PAPER esperada") from None
        regular_path(self.root)

    @property
    def database(self):
        # Cannot select a simulator database, another account, or active logs.
        return regular_path(self.root / "runtime" / "alpaca-paper" / self.account_id / "account.sqlite3")

    def require_credentials(self):
        if not all(isinstance(v, str) and v.strip() and "<" not in v
                   and "\r" not in v and "\n" not in v for v in (self.key_id, self.secret)):
            raise PaperError("Faltan credenciales paper locales válidas; ninguna solicitud realizada")


def load_config(path=CONFIG_PATH, credentials=True):
    path = regular_path(path)
    if not path.name.endswith(".local.json") or path.parent != ROOT / "config":
        raise PaperError("Use config/*.local.json, excluido de Git")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        raise PaperError("Falta configuración local válida; copie config/alpaca-paper.example.json") from None
    if not isinstance(data, dict) or set(data) != {"account_id", "key_id", "secret", "mode", "base_url"}:
        raise PaperError("Campos de configuración paper inválidos")
    config = Config(**data)
    if credentials:
        config.require_credentials()
    return config


class PaperHTTP:
    """Fixed HTTPS origin, system certificate validation, no proxies/redirects/retries."""
    def __init__(self, config):
        config.require_credentials()
        self.config = config

    def request(self, method, path, payload=None):
        if self.config.base_url != PAPER_URL or self.config.mode != MODE:
            raise PaperError("Destino de trading rechazado")
        parsed = urlsplit(path)
        allowed_get = ("/v2/account", "/v2/positions", "/v2/assets/SPY", "/v2/clock",
                       "/v2/orders", "/v2/orders:by_client_order_id", "/v2/account/activities")
        if parsed.scheme or parsed.netloc or parsed.fragment or "\\" in path or ".." in path:
            raise PaperError("Ruta de trading rechazada")
        if not ((method == "GET" and parsed.path in allowed_get) or
                (method == "POST" and path == "/v2/orders")):
            raise PaperError("Operación fuera del conector paper SPY")
        if method == "POST":
            validate_order(payload)
        connection = http.client.HTTPSConnection("paper-api.alpaca.markets", timeout=15,
                                                  context=ssl.create_default_context())
        try:
            body = None if payload is None else json.dumps(payload, allow_nan=False).encode()
            connection.request(method, path, body=body, headers={
                "APCA-API-KEY-ID": self.config.key_id,
                "APCA-API-SECRET-KEY": self.config.secret,
                "Accept": "application/json", "Content-Type": "application/json"})
            response = connection.getresponse()
            # Never follow Location, even on the same origin. Do not echo it.
            if not 200 <= response.status < 300:
                raise APIError(response.status)
            raw = response.read(4 * 1024 * 1024 + 1)
            if len(raw) > 4 * 1024 * 1024:
                raise UncertainResponse("Respuesta paper demasiado grande; consultar identidad")
            try:
                return json.loads(raw)
            except (ValueError, UnicodeError):
                raise UncertainResponse("Respuesta paper inválida; consultar identidad") from None
        except (OSError, http.client.HTTPException):
            raise UncertainResponse("Respuesta paper incierta; consultar la misma identidad") from None
        finally:
            connection.close()


def client_id(account_id, intent_key):
    if not isinstance(intent_key, str) or not re.fullmatch(r"[a-zA-Z0-9_.:-]{1,100}", intent_key):
        raise PaperError("Identidad de intención inválida")
    return "tb-" + uuid.uuid5(uuid.NAMESPACE_URL, MODE + ":" + account_id + ":" + intent_key).hex


def validate_order(payload):
    if not isinstance(payload, dict):
        raise PaperError("Orden inválida")
    required = {"symbol", "side", "type", "time_in_force", "extended_hours", "client_order_id"}
    if (payload.get("symbol") != "SPY" or payload.get("side") not in {"buy", "sell"}
            or payload.get("type") != "market" or payload.get("time_in_force") != "day"
            or payload.get("extended_hours") is not False
            or not re.fullmatch(r"tb-[0-9a-f]{32}", str(payload.get("client_order_id")))):
        raise PaperError("Solo órdenes simples paper SPY market/day, sesión regular")
    amount_fields = set(payload) - required
    if amount_fields not in ({"qty"}, {"notional"}):
        raise PaperError("Indique exclusivamente qty o notional")
    value = number(payload[next(iter(amount_fields))])
    if value <= 0 or value.as_tuple().exponent < -9:
        raise PaperError("Importe/cantidad positivo de hasta 9 decimales requerido")
    if "notional" in payload and payload["side"] != "buy":
        raise PaperError("Ventas exclusivamente por cantidad larga disponible")


def order_payload(account_id, key, side="buy", notional=None, qty=None):
    result = dict(symbol="SPY", side=side, type="market", time_in_force="day",
                  extended_hours=False, client_order_id=client_id(account_id, key))
    if notional is not None:
        result["notional"] = str(number(notional))
    if qty is not None:
        result["qty"] = str(number(qty))
    validate_order(result)
    return result


class AlpacaPaper:
    def __init__(self, config, transport=None):
        config.require_credentials()
        self.config = config
        self.transport = transport if transport is not None else PaperHTTP(config)

    def _get(self, path, **params):
        return self.transport.request("GET", path + ("?" + urlencode(params) if params else ""))

    def account(self):
        account = self._get("/v2/account")
        if account.get("id") != self.config.account_id:
            raise PaperError("Cuenta paper equivocada; operación bloqueada")
        if (account.get("status") != "ACTIVE" or account.get("currency") != "USD"
                or any(account.get(k) is not False for k in ("trading_blocked", "account_blocked", "trade_suspended_by_user"))):
            raise PaperError("Cuenta paper no habilitada para operar")
        if (number(account["cash"]) < 0 or number(account["short_market_value"]) != 0
                or number(account["long_market_value"]) > number(account["equity"]) + Decimal("0.01")):
            raise PaperError("Cuenta apalancada o corta; solo posiciones largas sin deuda")
        return account

    def positions(self):
        result = self._get("/v2/positions")
        if not isinstance(result, list):
            raise PaperError("Respuesta de posiciones inválida")
        if any(p.get("symbol") != "SPY" or p.get("side") != "long" or number(p["qty"]) < 0
               for p in result) or len(result) > 1:
            raise PaperError("Posiciones ajenas/cortas: revisión manual requerida")
        return result

    def asset(self):
        result = self._get("/v2/assets/SPY")
        if (result.get("symbol") != "SPY" or result.get("class") != "us_equity"
                or result.get("status") != "active" or result.get("tradable") is not True):
            raise PaperError("SPY no está disponible para trading")
        return result

    def clock(self):
        return self._get("/v2/clock")

    def open_orders(self):
        # A full page is blocked rather than risking an incomplete foreign-order check.
        result = self._get("/v2/orders", status="open", limit=500, nested="false")
        if not isinstance(result, list) or len(result) >= 500:
            raise PaperError("Lista de órdenes abierta incompleta; revisión requerida")
        return result

    def find(self, identity):
        try:
            return self._get("/v2/orders:by_client_order_id", client_order_id=identity)
        except APIError as error:
            if error.status == 404:
                return None
            raise

    def fills(self, order_id):
        result, token = [], None
        for _ in range(1000):
            params = dict(activity_types="FILL", order_id=order_id, direction="asc", page_size=100)
            if token:
                params["page_token"] = token
            page = self._get("/v2/account/activities", **params)
            if not isinstance(page, list):
                raise PaperError("Actividades inválidas")
            result.extend(page)
            if len(page) < 100:
                return result
            next_token = page[-1]["id"]
            if next_token == token:
                break
            token = next_token
        raise PaperError("Paginación de ejecuciones incompleta")

    def submit(self, payload):
        validate_order(payload)
        return self.transport.request("POST", "/v2/orders", payload)

    def snapshot(self):
        account = self.account()
        positions = self.positions()
        return dict(account=account, positions=positions, asset=self.asset(),
                    clock=self.clock(), open_orders=self.open_orders())
