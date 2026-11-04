"""Synthetic HTTP responses only. No credentials, authenticated calls or real DBs."""
import copy
import io
import json
import sqlite3
import tempfile
import unittest
from contextlib import closing, redirect_stderr
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from broker.alpaca_paper import (APIError, AlpacaPaper, Config, MODE, PAPER_URL, PaperError,
                                PaperHTTP, UncertainResponse, client_id, load_config,
                                number, order_payload)
from broker.paper_cli import main as cli
from execution.accounting_lock import contexto_datos
from execution.alpaca_execution import PaperExecution, preview

ACCOUNT = "00000000-0000-4000-8000-000000000001"
OTHER = "00000000-0000-4000-8000-000000000002"


class FakeHTTP:
    def __init__(self, config):
        self.config = config
        self.account = dict(id=ACCOUNT, status="ACTIVE", currency="USD", cash="100.00",
            equity="100.00", long_market_value="0", short_market_value="0",
            trading_blocked=False, account_blocked=False, trade_suspended_by_user=False,
            buying_power="200.00")
        self.asset = dict(symbol="SPY", status="active", tradable=True, fractionable=True, **{"class": "us_equity"})
        self.clock = dict(is_open=True, next_open="2026-11-05T09:30:00-05:00")
        self.orders, self.activities, self.calls = {}, {}, []
        self.foreign = []
        self.qty = Decimal(0)
        self.behavior = "accepted"
        self.post_count = 0
        self.no_network_transaction_checked = False

    def positions(self):
        return [] if not self.qty else [dict(symbol="SPY", side="long", qty=str(self.qty), qty_available=str(self.qty))]

    def request(self, method, path, payload=None):
        self.calls.append((method, path, copy.deepcopy(payload)))
        url = urlsplit(path)
        params = parse_qs(url.query)
        if method == "POST":
            self.post_count += 1
            # Intent and submitting marker must be durable before the request;
            # a second writer proves there is no SQLite transaction around HTTP.
            with closing(sqlite3.connect(self.config.database)) as c:
                row = c.execute("SELECT status,request FROM intents WHERE client_order_id=?",
                                (payload["client_order_id"],)).fetchone()
                assert row[0] == "submitting" and json.loads(row[1]) == payload
                c.execute("BEGIN IMMEDIATE")
                c.rollback()
                self.no_network_transaction_checked = True
            if self.behavior == "timeout_before":
                raise UncertainResponse("simulated")
            identity = payload["client_order_id"]
            order = dict(payload, id="order-" + str(self.post_count), status="accepted", filled_qty="0", filled_avg_price=None)
            self.orders[identity] = order
            self.activities[order["id"]] = []
            if self.behavior in {"filled", "timeout_after", "http500_after"}:
                self.fill(identity, "fill-1", "0.02", "500", "filled")
            elif self.behavior == "partial":
                self.fill(identity, "fill-1", "0.008", "500", "partially_filled")
            elif self.behavior in {"rejected", "canceled", "expired"}:
                order["status"] = self.behavior
            if self.behavior == "timeout_after":
                raise UncertainResponse("simulated")
            if self.behavior == "http500_after":
                raise APIError(500)
            return copy.deepcopy(order)
        if url.path == "/v2/account":
            return copy.deepcopy(self.account)
        if url.path == "/v2/positions":
            return self.positions()
        if url.path == "/v2/assets/SPY":
            return copy.deepcopy(self.asset)
        if url.path == "/v2/clock":
            return copy.deepcopy(self.clock)
        if url.path == "/v2/orders":
            return copy.deepcopy(self.foreign + [o for o in self.orders.values()
                if o["status"] not in {"filled", "rejected", "canceled", "expired"}])
        if url.path == "/v2/orders:by_client_order_id":
            identity = params["client_order_id"][0]
            if identity not in self.orders:
                raise APIError(404)
            return copy.deepcopy(self.orders[identity])
        if url.path == "/v2/account/activities":
            rows = self.activities[params["order_id"][0]]
            offset = 0
            if "page_token" in params:
                offset = next(i + 1 for i, r in enumerate(rows) if r["id"] == params["page_token"][0])
            return copy.deepcopy(rows[offset:offset + 100])
        raise AssertionError("Unexpected synthetic HTTP request")

    def fill(self, identity, fill_id, qty, price, status):
        order = self.orders[identity]
        q, p = number(qty), number(price)
        activity = dict(id=fill_id, activity_type="FILL", order_id=order["id"], symbol="SPY",
                        side=order["side"], qty=str(q), price=str(p), transaction_time="2026-11-04T15:00:00Z")
        self.activities[order["id"]].append(activity)
        rows = self.activities[order["id"]]
        total = sum((number(r["qty"]) for r in rows), Decimal(0))
        value = sum((number(r["qty"]) * number(r["price"]) for r in rows), Decimal(0))
        order.update(status=status, filled_qty=str(total), filled_avg_price=str(value / total))
        sign = 1 if order["side"] == "buy" else -1
        self.qty += sign * q
        self.account["cash"] = str(number(self.account["cash"]) - sign * q * p)
        self.account["long_market_value"] = str(self.qty * p)
        self.account["equity"] = str(number(self.account["cash"]) + self.qty * p)


class PaperTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.config = Config(ACCOUNT, "synthetic-key", "synthetic-secret", root=Path(self.temp.name))
        self.http = FakeHTTP(self.config)
        self.api = AlpacaPaper(self.config, self.http)
        self.service = PaperExecution(self.api)
        self.service.bind(ACCOUNT)
        self.key = "test-demo"
        self.payload = order_payload(ACCOUNT, self.key, notional="10.00")
        self.identity = self.payload["client_order_id"]

    def prepare(self):
        return self.service.prepare(self.key, self.payload)

    def send(self, behavior="accepted"):
        self.prepare()
        self.http.behavior = behavior
        return self.service.send(self.identity, ACCOUNT)

    def test_preview_offline_without_credentials(self):
        config = Config(ACCOUNT, root=Path(self.temp.name))
        result = preview(config, self.key)
        self.assertEqual(result["parameters"]["notional"], "10.00")
        self.assertEqual(result["parameters"]["client_order_id"], self.identity)
        self.assertFalse(result["network_performed"])
        self.assertEqual(result["account_id"], ACCOUNT)

    def test_readonly_check_does_not_write_database(self):
        before = self.config.database.read_bytes()
        self.http.calls.clear()
        self.assertFalse(self.service.check()["order_sent"])
        self.assertTrue(all(method == "GET" for method, _, _ in self.http.calls))
        self.assertEqual(before, self.config.database.read_bytes())

    def test_acceptance_is_not_a_fill(self):
        result = self.send()
        self.assertEqual(result["orders"][0]["status"], "accepted")
        self.assertEqual(result["executions"], [])
        self.assertEqual(number(result["cash"]), 100)
        self.assertEqual(number(result["spy_qty"]), 0)

    def test_full_fill_actual_price_quantity_once_after_restart(self):
        first = self.send("filled")
        self.assertEqual(number(first["cash"]), 90)
        self.assertEqual(number(first["spy_qty"]), Decimal("0.02"))
        self.service = PaperExecution(self.api)
        result = self.service.send(self.identity, ACCOUNT)
        self.assertEqual(len(result["executions"]), 1)
        self.assertEqual(self.http.post_count, 1)
        self.assertTrue(self.http.no_network_transaction_checked)

    def test_partial_then_full_uses_distinct_actual_prices(self):
        result = self.send("partial")
        self.assertEqual(number(result["cash"]), 96)
        self.assertEqual(result["orders"][0]["status"], "partially_filled")
        self.http.fill(self.identity, "fill-2", "0.012", "499", "filled")
        result = self.service.synchronize()
        self.assertEqual(number(result["cash"]), Decimal("90.012"))
        self.assertEqual(number(result["spy_qty"]), Decimal("0.02"))
        self.assertEqual([f["price"] for f in result["executions"]], ["500", "499"])

    def test_rejected_canceled_expired_without_fills(self):
        for status in ("rejected", "canceled", "expired"):
            with self.subTest(status=status):
                key = "terminal-" + status
                payload = order_payload(ACCOUNT, key, notional=10)
                self.service.prepare(key, payload)
                self.http.behavior = status
                result = self.service.send(payload["client_order_id"], ACCOUNT)
                self.assertEqual(result["orders"][-1]["status"], status)
                self.assertEqual(result["executions"], [])
                self.assertEqual(number(result["cash"]), 100)

    def test_partial_then_canceled_keeps_fill(self):
        self.send("partial")
        self.http.orders[self.identity]["status"] = "canceled"
        result = self.service.synchronize()
        self.assertEqual(result["orders"][0]["status"], "canceled")
        self.assertEqual(len(result["executions"]), 1)
        self.assertEqual(number(result["spy_qty"]), Decimal("0.008"))

    def test_terminal_events_canonical_state_and_duplicates(self):
        for status in ("rejected", "canceled", "expired"):
            key = "event-" + status
            payload = order_payload(ACCOUNT, key, notional=10)
            identity = payload["client_order_id"]
            self.service.prepare(key, payload)
            self.service.send(identity, ACCOUNT)
            self.http.orders[identity]["status"] = status
            event = dict(data=dict(event=status, order=dict(client_order_id=identity)))
            self.service.handle_event(event)
            result = self.service.handle_event(event)
            self.assertEqual(result["orders"][-1]["status"], status)
            self.assertEqual(result["executions"], [])
        self.assertEqual(self.http.post_count, 3)

    def test_fill_batch_failure_rolls_back_all_local_movements(self):
        self.send()
        self.http.fill(self.identity, "batch-1", "0.008", "500", "partially_filled")
        self.http.fill(self.identity, "batch-2", "0.012", "500", "filled")
        self.http.activities[self.http.orders[self.identity]["id"]][-1]["side"] = "sell"
        with self.assertRaises(PaperError):
            self.service.synchronize()
        result = self.service.report()
        self.assertEqual(result["executions"], [])
        self.assertEqual(number(result["cash"]), 100)
        self.assertEqual(number(result["spy_qty"]), 0)

    def test_prepared_identity_already_at_broker_is_recovered_before_post(self):
        self.prepare()
        order = dict(self.payload, id="found-from-restored-prepared-db", status="accepted", filled_qty="0", filled_avg_price=None)
        self.http.orders[self.identity] = order
        self.http.activities[order["id"]] = []
        result = self.service.send(self.identity, ACCOUNT)
        self.assertEqual(result["orders"][0]["status"], "accepted")
        self.assertEqual(self.http.post_count, 0)

    def test_timeout_after_receipt_recovers_by_same_identity(self):
        result = self.send("timeout_after")
        self.assertEqual(result["orders"][0]["status"], "filled")
        self.assertEqual(self.http.post_count, 1)
        calls = [(m, urlsplit(p).path) for m, p, _ in self.http.calls]
        post = next(i for i, (m, _) in enumerate(calls) if m == "POST")
        self.assertIn(("GET", "/v2/orders:by_client_order_id"), calls[post + 1:])

    def test_http500_after_receipt_recovers(self):
        self.assertEqual(self.send("http500_after")["orders"][0]["status"], "filled")
        self.assertEqual(self.http.post_count, 1)

    def test_timeout_and_404_never_reposts_even_after_restart(self):
        with self.assertRaises(UncertainResponse):
            self.send("timeout_before")
        self.service = PaperExecution(self.api)
        with self.assertRaises(UncertainResponse):
            self.service.send(self.identity, ACCOUNT)
        self.assertEqual(self.http.post_count, 1)
        self.assertEqual(self.service.report()["orders"][0]["status"], "uncertain")
        with self.assertRaises(PaperError):
            self.service.prepare("another", order_payload(ACCOUNT, "another", notional=10))

    def test_crash_after_submitting_marker_recovers_without_post(self):
        self.prepare()
        with contexto_datos(self.config.database.parent):
            self.service.book.submitting(self.identity)
        self.http.orders[self.identity] = dict(self.payload, id="received-before-crash", status="accepted", filled_qty="0", filled_avg_price=None)
        self.http.activities["received-before-crash"] = []
        self.service = PaperExecution(self.api)
        result = self.service.send(self.identity, ACCOUNT)
        self.assertEqual(result["orders"][0]["status"], "accepted")
        self.assertEqual(self.http.post_count, 0)

    def test_crash_after_post_before_local_confirmation(self):
        self.prepare()
        with contexto_datos(self.config.database.parent):
            self.service.book.submitting(self.identity)
            self.http.behavior = "filled"
            self.http.request("POST", "/v2/orders", self.payload)
        result = PaperExecution(self.api).synchronize()
        self.assertEqual(len(result["executions"]), 1)
        self.assertEqual(self.http.post_count, 1)

    def test_duplicate_and_delayed_events_only_trigger_canonical_poll(self):
        self.send("filled")
        event = dict(data=dict(event="partial_fill", execution_id="stale", qty="999", price="1",
                               order=dict(client_order_id=self.identity, status="partially_filled")))
        for _ in range(3):
            result = self.service.handle_event(event)
        self.assertEqual(len(result["executions"]), 1)
        self.assertEqual(result["orders"][0]["status"], "filled")
        self.assertEqual(self.service.handle_event(dict(order=dict(client_order_id="foreign"))), dict(ignored=True))

    def test_duplicate_activity_id_once(self):
        self.send("filled")
        rows = self.http.activities[self.http.orders[self.identity]["id"]]
        rows.append(copy.deepcopy(rows[0]))
        self.assertEqual(len(self.service.synchronize()["executions"]), 1)

    def test_changed_duplicate_blocks_without_rewriting(self):
        self.send("filled")
        rows = self.http.activities[self.http.orders[self.identity]["id"]]
        rows[0]["price"] = "400"
        with self.assertRaises(PaperError):
            self.service.synchronize()
        report = self.service.report()
        self.assertIsNotNone(report["blocked"])
        self.assertEqual(report["executions"][0]["price"], "500")

    def test_wrong_account_no_post(self):
        self.prepare()
        self.http.account["id"] = OTHER
        with self.assertRaises(PaperError):
            self.service.send(self.identity, ACCOUNT)
        self.assertEqual(self.http.post_count, 0)

    def test_wrong_explicit_authorization_no_post(self):
        self.prepare()
        with self.assertRaises(PaperError):
            self.service.send(self.identity, OTHER)
        self.assertEqual(self.http.post_count, 0)

    def test_cash_discrepancy_blocks_persistently_no_silent_correction(self):
        self.prepare()
        self.http.account["cash"] = "101"
        with self.assertRaises(PaperError):
            self.service.send(self.identity, ACCOUNT)
        report = self.service.report()
        self.assertEqual(number(report["cash"]), 100)
        self.assertIsNotNone(report["blocked"])
        self.http.account["cash"] = "100"
        self.service.synchronize()
        with self.assertRaises(PaperError):
            self.service.send(self.identity, ACCOUNT)
        self.assertEqual(self.http.post_count, 0)

    def test_position_discrepancy_blocks_without_import(self):
        self.http.qty = Decimal("13.1686")
        with self.assertRaises(PaperError):
            self.service.synchronize()
        self.assertEqual(number(self.service.report()["spy_qty"]), 0)

    def test_foreign_order_blocks_and_is_never_canceled(self):
        self.http.foreign = [dict(client_order_id="someone-else", id="foreign-order")]
        with self.assertRaises(PaperError):
            self.prepare()
        self.assertEqual(self.http.foreign[0]["id"], "foreign-order")
        self.assertTrue(all(method == "GET" for method, _, _ in self.http.calls))

    def test_initial_binding_rejects_existing_positions_and_orders(self):
        for positions, orders in ((True, False), (False, True)):
            config = Config(ACCOUNT, "synthetic-key", "synthetic-secret", root=Path(self.temp.name) / str((positions, orders)))
            http = FakeHTTP(config)
            if positions:
                http.qty = Decimal("13.1686")
            if orders:
                http.foreign = [dict(id="foreign", client_order_id="foreign")]
            service = PaperExecution(AlpacaPaper(config, http))
            with self.assertRaises(PaperError):
                service.bind(ACCOUNT)
            self.assertFalse(config.database.exists())

    def test_binding_cannot_reset_database(self):
        before = self.config.database.read_bytes()
        with self.assertRaises(PaperError):
            self.service.bind(ACCOUNT)
        self.assertEqual(before, self.config.database.read_bytes())

    def test_missing_binding_never_falls_back_to_simulator(self):
        config = Config(ACCOUNT, "synthetic-key", "synthetic-secret", root=Path(self.temp.name) / "new")
        service = PaperExecution(AlpacaPaper(config, FakeHTTP(config)))
        with self.assertRaises(PaperError):
            service.prepare(self.key, self.payload)
        self.assertFalse(config.database.exists())

    def test_copied_database_other_path_or_account_is_rejected(self):
        config = Config(OTHER, "synthetic-key", "synthetic-secret", root=Path(self.temp.name))
        config.database.parent.mkdir(parents=True)
        config.database.write_bytes(self.config.database.read_bytes())
        service = PaperExecution(AlpacaPaper(config, FakeHTTP(config)))
        with self.assertRaises(PaperError):
            service.report()

    def test_insufficient_cash_cannot_use_margin_buying_power(self):
        payload = order_payload(ACCOUNT, "expensive", notional=101)
        with self.assertRaises(PaperError):
            self.service.prepare("expensive", payload)
        self.assertEqual(self.http.post_count, 0)

    def test_fractionable_asset_and_market_hours(self):
        self.http.asset["fractionable"] = False
        with self.assertRaises(PaperError):
            self.prepare()
        self.http.asset["fractionable"] = True
        self.http.clock["is_open"] = False
        with self.assertRaises(PaperError):
            self.prepare()
        self.assertEqual(self.http.post_count, 0)

    def test_suspended_blocked_and_inactive_account(self):
        for field, value in (("status", "ACCOUNT_UPDATED"), ("trading_blocked", True),
                             ("account_blocked", True), ("trade_suspended_by_user", True)):
            before = self.http.account[field]
            self.http.account[field] = value
            with self.assertRaises(PaperError):
                self.prepare()
            self.http.account[field] = before

    def test_inactive_asset_and_short_or_debt_account(self):
        self.http.asset["tradable"] = False
        with self.assertRaises(PaperError):
            self.prepare()
        self.http.asset["tradable"] = True
        for field, value in (("cash", "-1"), ("short_market_value", "-1"), ("long_market_value", "101")):
            before = self.http.account[field]
            self.http.account[field] = value
            with self.assertRaises(PaperError):
                self.prepare()
            self.http.account[field] = before

    def test_no_short_sales(self):
        with self.assertRaises(PaperError):
            self.service.prepare("short", order_payload(ACCOUNT, "short", side="sell", qty="0.01"))

    def test_sell_only_existing_long_and_account_actual_fill(self):
        self.send("filled")
        payload = order_payload(ACCOUNT, "sell", side="sell", qty="0.01")
        self.service.prepare("sell", payload)
        self.http.behavior = "accepted"
        self.service.send(payload["client_order_id"], ACCOUNT)
        self.http.fill(payload["client_order_id"], "sell-fill", "0.01", "510", "filled")
        result = self.service.synchronize()
        self.assertEqual(number(result["cash"]), Decimal("95.10"))
        self.assertEqual(number(result["spy_qty"]), Decimal("0.01"))

    def test_intent_identity_conflict_and_one_active_intent(self):
        self.prepare()
        self.assertEqual(self.prepare()["client_order_id"], self.identity)
        with self.assertRaises(PaperError):
            self.service.prepare(self.key, order_payload(ACCOUNT, self.key, notional=11))
        with self.assertRaises(PaperError):
            self.service.prepare("second", order_payload(ACCOUNT, "second", notional=10))

    def test_order_response_must_match_persisted_parameters(self):
        self.send()
        self.http.orders[self.identity]["symbol"] = "QQQ"
        with self.assertRaises(PaperError):
            self.service.synchronize()
        self.assertEqual(self.service.report()["executions"], [])

    def test_missing_fill_activities_are_not_synthesized(self):
        self.send()
        self.http.orders[self.identity].update(status="filled", filled_qty="0.02", filled_avg_price="500")
        with self.assertRaises(PaperError):
            self.service.synchronize()
        result = self.service.report()
        self.assertEqual(result["executions"], [])
        self.assertEqual(number(result["cash"]), 100)
        self.assertIsNotNone(result["blocked"])

    def test_paginated_activities_all_recorded_once(self):
        self.send()
        for i in range(100):
            self.http.fill(self.identity, "page-fill-" + str(i), "0.0001", "500", "partially_filled")
        self.http.fill(self.identity, "page-fill-last", "0.01", "500", "filled")
        result = self.service.synchronize()
        self.assertEqual(len(result["executions"]), 101)
        self.assertEqual(number(result["cash"]), 90)
        self.assertEqual(len(self.service.synchronize()["executions"]), 101)

    def test_ledger_tamper_blocks_without_repair(self):
        with closing(sqlite3.connect(self.config.database)) as c:
            c.execute("UPDATE binding SET cash='999'")
            c.commit()
        with self.assertRaises(PaperError):
            self.prepare()

    def test_simulator_files_remain_untouched_no_fake_interest_or_fees(self):
        logs = Path(self.temp.name) / "logs"
        logs.mkdir()
        files = {name: b"historical-sentinel" for name in
                 ("paper_portfolio.json", "paper_trades.csv", "cash_interest.csv", "paper_accounting.sqlite3")}
        for name, content in files.items():
            (logs / name).write_bytes(content)
        self.send("filled")
        self.service.synchronize()
        for name, content in files.items():
            self.assertEqual((logs / name).read_bytes(), content)
        with closing(sqlite3.connect(self.config.database)) as c:
            tables = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        self.assertNotIn("interests", tables)
        self.assertEqual(number(self.service.report()["cash"]), 90)


class TransportTests(unittest.TestCase):
    def test_reject_live_and_alternative_endpoints(self):
        for url in ("https://api.alpaca.markets", PAPER_URL + "/", PAPER_URL + ":443",
                    PAPER_URL + ".evil.example", "http://paper-api.alpaca.markets",
                    PAPER_URL + "@evil.example", PAPER_URL + "/v2", PAPER_URL + "?x=1"):
            with self.subTest(url=url), self.assertRaises(PaperError):
                Config(ACCOUNT, base_url=url)
        with self.assertRaises(PaperError):
            Config(ACCOUNT, mode="live")

    def test_no_credentials_fails_before_transport_creation(self):
        with patch("broker.alpaca_paper.http.client.HTTPSConnection") as connection:
            with self.assertRaises(PaperError):
                AlpacaPaper(Config(ACCOUNT))
            connection.assert_not_called()

    def test_transport_fixed_host_tls_no_redirects_or_secrets_in_errors(self):
        config = Config(ACCOUNT, "memory-key-sentinel", "memory-secret-sentinel")
        with patch("broker.alpaca_paper.http.client.HTTPSConnection") as connection:
            connection.return_value.getresponse.return_value.status = 302
            with self.assertRaises(APIError) as error:
                PaperHTTP(config).request("GET", "/v2/account")
            self.assertEqual(connection.call_args.args, ("paper-api.alpaca.markets",))
            self.assertEqual(connection.call_args.kwargs["context"].verify_mode, 2)
            self.assertEqual(connection.return_value.request.call_count, 1)
            self.assertNotIn(config.secret, str(error.exception))
            self.assertNotIn(config.key_id, repr(config))
            connection.return_value.close.assert_called_once()

    def test_timeout_exception_text_is_redacted(self):
        config = Config(ACCOUNT, "synthetic-key", "synthetic-secret")
        with patch("broker.alpaca_paper.http.client.HTTPSConnection") as connection:
            connection.return_value.request.side_effect = TimeoutError(config.secret)
            with self.assertRaises(UncertainResponse) as error:
                PaperHTTP(config).request("GET", "/v2/account")
            self.assertNotIn(config.secret, str(error.exception))
            self.assertTrue(error.exception.__suppress_context__)

    def test_http_status_error_hides_response_body(self):
        config = Config(ACCOUNT, "synthetic-key", "synthetic-secret")
        for status in (301, 307, 308, 401, 403, 422, 429, 500):
            with patch("broker.alpaca_paper.http.client.HTTPSConnection") as connection:
                response = connection.return_value.getresponse.return_value
                response.status = status
                response.read.return_value = config.secret.encode()
                with self.assertRaises(APIError) as error:
                    PaperHTTP(config).request("GET", "/v2/account")
                self.assertNotIn(config.secret, str(error.exception))
                response.read.assert_not_called()

    def test_unsafe_paths_and_operations_rejected_before_network(self):
        config = Config(ACCOUNT, "synthetic-key", "synthetic-secret")
        with patch("broker.alpaca_paper.http.client.HTTPSConnection") as connection:
            for method, path in (("GET", "https://evil.example/v2/account"), ("DELETE", "/v2/orders"),
                                 ("GET", "//evil.example/v2/account"), ("GET", "/v2/../account"),
                                 ("POST", "/v2/positions"), ("GET", "/v2/account#x")):
                with self.assertRaises(PaperError):
                    PaperHTTP(config).request(method, path)
            connection.assert_not_called()

    def test_invalid_json_is_uncertain(self):
        config = Config(ACCOUNT, "synthetic-key", "synthetic-secret")
        with patch("broker.alpaca_paper.http.client.HTTPSConnection") as connection:
            response = connection.return_value.getresponse.return_value
            response.status = 200
            response.read.return_value = b"not-json"
            with self.assertRaises(UncertainResponse):
                PaperHTTP(config).request("GET", "/v2/account")

    def test_load_missing_local_config_and_cli_no_network(self):
        with patch("broker.alpaca_paper.Path.read_text", side_effect=FileNotFoundError), \
                patch("broker.alpaca_paper.http.client.HTTPSConnection") as connection:
            with self.assertRaises(PaperError):
                load_config()
            output = io.StringIO()
            with redirect_stderr(output):
                self.assertEqual(cli(["check"]), 2)
            self.assertIn("configuraci", output.getvalue())
            connection.assert_not_called()

    def test_order_values_and_identity_are_safe(self):
        for bad in ("NaN", "Infinity", "-1", "0", "0.0000000001"):
            with self.assertRaises(PaperError):
                order_payload(ACCOUNT, "test", notional=bad)
        self.assertEqual(client_id(ACCOUNT, "test"), client_id(ACCOUNT, "test"))
        self.assertNotEqual(client_id(ACCOUNT, "test"), client_id(OTHER, "test"))
        with self.assertRaises(PaperError):
            order_payload(ACCOUNT, "test", qty=1, notional=10)
