"""Signal -> persisted intention -> paper POST -> authoritative fills -> report.

This path never imports paper_engine, never applies simulated interest/fees, and
never touches historical simulator files. No background loop is started here.
"""
import json
from decimal import Decimal, ROUND_DOWN

from broker.alpaca_paper import (APIError, MODE, PAPER_URL, PaperError, UncertainResponse,
                                client_id, number, order_payload)
from execution.accounting_lock import contexto_datos
from execution.alpaca_ledger import PaperLedger, TERMINAL


def preview(config, key="demo-spy-10-20261104"):
    """Offline and read-only; credentials are neither required nor displayed."""
    payload = order_payload(config.account_id, key, notional="10.00")
    return dict(mode=MODE, endpoint=PAPER_URL, account_id=config.account_id,
                database=str(config.database), intent_key=key, parameters=payload,
                credentials="[OCULTAS]", network_performed=False, order_sent=False,
                requires="Revisar cuenta, vincular base nueva y autorizar explícitamente el envío paper")


class PaperExecution:
    def __init__(self, api):
        self.api = api
        self.config = api.config
        self.book = PaperLedger(self.config)

    def check(self):
        """Only remote GETs; does not initialize a DB or write a local lock."""
        snap = self.api.snapshot()
        return dict(mode=MODE, endpoint=PAPER_URL, account_id=snap["account"]["id"],
                    status=snap["account"]["status"], cash=snap["account"]["cash"],
                    positions=[dict(symbol=p["symbol"], qty=p["qty"], side=p["side"]) for p in snap["positions"]],
                    spy_tradable=snap["asset"]["tradable"], spy_fractionable=snap["asset"].get("fractionable") is True,
                    market_open=snap["clock"].get("is_open"), next_open=snap["clock"].get("next_open"),
                    open_order_count=len(snap["open_orders"]), order_sent=False)

    def bind(self, authorized_account):
        self._authorize(authorized_account)
        with contexto_datos(self.book.path.parent):
            if self.book.path.exists():
                raise PaperError("La base ya existe; no se reinicia ni se vuelve a vincular")
            self.book.bind(self.api.snapshot())
            return self.book.report()

    def _authorize(self, account):
        if account != self.config.account_id:
            raise PaperError("Indique explícitamente el UUID paper revisado para autorizar esta acción")

    def _sync(self):
        # Check key/account identity BEFORE accepting any order/fill response.
        self.api.account()
        for row in self.book.intents():
            order = self.api.find(row["client_order_id"])
            if order is None:
                if row["status"] == "prepared":
                    continue
                if row["status"] in {"submitting", "uncertain"}:
                    raise UncertainResponse("Orden enviada/incierta aún no localizada; conservar identidad, no reenviar")
                self.book.block("Una orden previamente visible ya no se localiza")
                raise PaperError("Orden externa desaparecida; revisión requerida")
            try:
                self.book.record(row["client_order_id"], order, self.api.fills(order["id"]))
            except PaperError:
                self.book.block("Evidencia externa de orden/ejecuciones inconsistente; revisar reporte")
                raise
        snap = self.api.snapshot()
        self.book.reconcile(snap)
        return snap

    def synchronize(self):
        with contexto_datos(self.book.path.parent):
            self._sync()
            return self.book.report()

    def report(self):
        with contexto_datos(self.book.path.parent):
            return self.book.report()

    def _validate_funding(self, payload, snapshot):
        asset = snapshot["asset"]
        fractional = "notional" in payload or number(payload["qty"]) % 1 != 0
        if fractional and asset.get("fractionable") is not True:
            raise PaperError("SPY no admite fracciones en esta cuenta")
        if snapshot["clock"].get("is_open") is not True:
            raise PaperError("Mercado cerrado; no se envían órdenes ni se encolan para otra sesión")
        if payload["side"] == "buy":
            # Buy notional caps spending and prevents using margin buying_power.
            if "notional" not in payload or number(payload["notional"]) > number(snapshot["account"]["cash"]):
                raise PaperError("Compra excede el efectivo disponible sin apalancamiento")
        else:
            available = sum((number(p.get("qty_available", p["qty"])) for p in snapshot["positions"]), Decimal(0))
            if number(payload["qty"]) > available:
                raise PaperError("Venta excede la posición larga disponible")

    def prepare(self, key, payload, signal=None):
        with contexto_datos(self.book.path.parent):
            if payload.get("client_order_id") != client_id(self.config.account_id, key):
                raise PaperError("Identidad no pertenece a cuenta/intención")
            snap = self._sync()
            self.book.assert_ready()
            self._validate_funding(payload, snap)
            return self.book.stage(key, payload, signal)

    def send(self, identity, authorized_account):
        self._authorize(authorized_account)
        with contexto_datos(self.book.path.parent):
            self.book.assert_ready()
            row = self.book.intent(identity)
            snap = self._sync()
            self.book.assert_ready()
            row = self.book.intent(identity)
            if row["status"] != "prepared":
                return self.book.report()  # polling never causes another POST
            payload = json.loads(row["request"])
            self._validate_funding(payload, snap)
            # Probe persisted identity even on the first attempt (e.g. DB restore).
            existing = self.api.find(identity)
            if existing is not None:
                self.book.record(identity, existing, self.api.fills(existing["id"]))
                self._sync()
                return self.book.report()
            self.book.submitting(identity)  # committed and closed before the network
            try:
                self.api.submit(payload)
                # POST acceptance is never treated as a fill. Query identity and
                # activity IDs even if POST happened to return status=filled.
            except (APIError, UncertainResponse):
                self.book.uncertain(identity)
                # HTTP errors, duplicates, and timeouts may follow receipt.
                # No automatic POST retry, including after an eventual 404.
            self._sync()
            return self.book.report()

    def demo(self, key, authorized_account):
        self._authorize(authorized_account)
        payload = order_payload(self.config.account_id, key, notional="10.00")
        with contexto_datos(self.book.path.parent):
            # Repeated CLI invocations retain the original durable identity.
            own = [r for r in self.book.intents() if r["client_order_id"] == payload["client_order_id"]]
            if not own:
                self.prepare(key, payload)
            elif json.loads(own[0]["request"]) != payload:
                raise PaperError("La intención demo existente tiene otros parámetros")
            return self.send(payload["client_order_id"], authorized_account)

    def handle_event(self, event):
        """Optional trade_updates consumer. Events are hints; REST is canonical.

        No websocket/dependency is required: CLI polling is the recovery path.
        Foreign events cause no cancellation, modification, or fill accounting.
        """
        data = event.get("data", event)
        identity = data.get("order", {}).get("client_order_id")
        with contexto_datos(self.book.path.parent):
            if identity not in {r["client_order_id"] for r in self.book.intents()}:
                return dict(ignored=True)
            self._sync()
            return self.book.report()

    def plan_strategy(self, data, reference_price=None, allow_fractional=True):
        """Reuse the frozen signal, weekly cutoff, exposure guard and risk sizing.

        Call explicitly from the paper CLI or a future authorized scheduler.
        No execution or data download occurs here. Sending is a separate command.
        """
        from strategy.soft_trend import obtener_ultima_senal
        from execution.rebalance_guard import (obtener_corte_semanal_confirmado,
                                               verificar_rebalanceo, requiere_cambio_exposicion)
        from risk.risk_manager import calcular_posicion_objetivo, calcular_ajuste
        with contexto_datos(self.book.path.parent):
            snap = self._sync()
            self.book.assert_ready()
            cut = obtener_corte_semanal_confirmado(data)
            signal = obtener_ultima_senal(cut["datos"])
            exposure = number(signal["exposicion_objetivo"])
            if not 0 <= exposure <= 1:
                raise PaperError("Exposición inválida")
            week = cut["clave_semana"]
            key = "strategy:" + week
            identity = client_id(self.config.account_id, key)
            prior = [r for r in self.book.intents() if r["client_order_id"] == identity]
            if prior:
                return dict(action="persisted", intention=self.book.intent(identity))
            last_week, last_exposure = self.book.last_week()
            state = dict(ultima_semana_rebalanceada=last_week,
                         ultima_exposicion_objetivo=None if last_exposure is None else float(last_exposure))
            if last_week and week < last_week:
                raise PaperError("Señal anterior a la última semana procesada")
            if not verificar_rebalanceo(state, week)["permitido"]:
                return dict(action="already_processed", week=week)
            if not requiere_cambio_exposicion(state, float(exposure))["requiere_cambio"]:
                self.book.mark_week(week, exposure)
                return dict(action="hold", week=week)
            price = number(reference_price if reference_price is not None else data["Close"].iloc[-1])
            if price <= 0:
                raise PaperError("Precio de referencia inválido")
            b = self.book.binding()
            qty, cash = number(b["qty"]), number(b["cash"])
            target = calcular_posicion_objetivo(float(cash + qty * price), float(price), float(exposure), allow_fractional)
            adjustment = calcular_ajuste(float(qty), target["acciones_objetivo"])
            if adjustment["accion"] == "MANTENER":
                self.book.mark_week(week, exposure)
                return dict(action="hold", week=week)
            if adjustment["accion"] == "COMPRAR":
                # Round down cents and cap at actual cash; never use buying_power.
                budget = min(cash, number(adjustment["cantidad"]) * price)
                value = budget.quantize(Decimal("0.01"), rounding=ROUND_DOWN)
                if value < 1:
                    raise PaperError("Ajuste inferior al mínimo fraccionario de USD 1; revisión requerida")
                if not allow_fractional:
                    # Market qty buys cannot strictly cap cash during slippage.
                    raise PaperError("Compras externas requieren fracciones/notional para limitar el gasto")
                payload = order_payload(self.config.account_id, key, notional=value)
            else:
                payload = order_payload(self.config.account_id, key, side="sell", qty=min(qty, number(adjustment["cantidad"])))
            self._validate_funding(payload, snap)
            metadata = dict(week=week, date=str(signal["fecha"].date()), exposure=str(exposure),
                            regime=str(signal["regimen"]), reference_price=str(price),
                            allow_fractional=allow_fractional)
            row = self.book.stage(key, payload, metadata)
            return dict(action="prepared", intention=row)
