"""Real pandas/strategy, synthetic broker; isolated from network and active data.

python -I -B tests/alpaca_strategy_integration.py WORKTREE NEW_SANDBOX
"""
import io
import json
import sys
import unittest
from contextlib import redirect_stdout
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

worktree, sandbox = (Path(p).resolve() for p in sys.argv[1:3])
sandbox.mkdir(parents=True, exist_ok=False)
sys.path[:0] = [str(worktree), str(worktree / "tests")]
from test_isolation import instalar_aislamiento
instalar_aislamiento(worktree, sandbox)

import pandas as pd
from broker.alpaca_paper import AlpacaPaper, Config, PaperError, number, order_payload
from broker.paper_cli import main as cli
from execution.accounting_lock import contexto_datos
from execution.alpaca_execution import PaperExecution
from strategy.soft_trend import obtener_ultima_senal
from test_alpaca_paper import ACCOUNT, FakeHTTP


def daily(regime="FUERTE"):
    values = [100 + i for i in range(260)]
    if regime == "NEGATIVO":
        values = list(reversed(values))
    if regime == "MIXTO":
        values[-1] = 1  # close below SMA200, SMA50 still above it
    return pd.DataFrame({"Close": values}, index=pd.date_range(end="2026-10-30", periods=260, freq="B"))


class StrategyIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.root = sandbox / self._testMethodName
        self.config = Config(ACCOUNT, "synthetic-key", "synthetic-secret", root=self.root)
        self.http = FakeHTTP(self.config)
        self.api = AlpacaPaper(self.config, self.http)
        self.service = PaperExecution(self.api)
        self.service.bind(ACCOUNT)

    def test_frozen_signal_to_persisted_intent_send_fill_accounting_report(self):
        data = daily()
        self.assertEqual(obtener_ultima_senal(data)["exposicion_objetivo"], 1.0)
        planned = self.service.plan_strategy(data, reference_price=200)
        row = planned["intention"]
        payload = json.loads(row["request"])
        identity = payload["client_order_id"]
        self.assertEqual(planned["action"], "prepared")
        self.assertEqual(number(payload["notional"]), 100)
        self.assertEqual(self.http.post_count, 0)
        self.assertEqual(self.service.report()["executions"], [])
        with contexto_datos(self.config.database.parent):
            self.assertEqual(self.service.book.last_week(), (None, None))
        self.service = PaperExecution(self.api)  # restart after planning
        accepted = self.service.send(identity, ACCOUNT)
        self.assertEqual(accepted["orders"][0]["status"], "accepted")
        self.http.fill(identity, "actual-part-1", "0.2", "200", "partially_filled")
        partial = self.service.handle_event(dict(order=dict(client_order_id=identity), event="partial_fill"))
        self.assertEqual(number(partial["cash"]), 60)
        with contexto_datos(self.config.database.parent):
            self.assertEqual(self.service.book.last_week(), (None, None))
        self.http.fill(identity, "actual-part-2", "0.3", "199.98", "filled")
        final = self.service.synchronize()
        self.assertEqual(number(final["cash"]), Decimal("0.006"))
        self.assertEqual(number(final["spy_qty"]), Decimal("0.5"))
        self.assertEqual(len(final["executions"]), 2)
        self.assertEqual(final["orders"][0]["signal"]["exposure"], "1.0")
        self.assertIsNone(final["blocked"])
        self.assertEqual(self.http.post_count, 1)
        self.assertEqual(self.service.plan_strategy(data)["action"], "persisted")
        with contexto_datos(self.config.database.parent):
            self.assertEqual(self.service.book.last_week(), ("2026-10-30", "1.0"))
        self.assertEqual(self.service.synchronize()["executions"], final["executions"])

    def test_negative_and_mixed_exposures_preserved(self):
        for regime, expected in (("NEGATIVO", Decimal("0.25")), ("MIXTO", Decimal("0.5"))):
            config = Config(ACCOUNT, "synthetic-key", "synthetic-secret", root=self.root / regime)
            service = PaperExecution(AlpacaPaper(config, FakeHTTP(config)))
            service.bind(ACCOUNT)
            planned = service.plan_strategy(daily(regime), reference_price=100)
            row = planned["intention"]
            self.assertEqual(number(json.loads(row["signal"])["exposure"]), expected)
            self.assertEqual(number(json.loads(row["request"])["notional"]), 100 * expected)

    def test_unchanged_exposure_marks_week_without_creating_order(self):
        with contexto_datos(self.config.database.parent):
            self.service.book.mark_week("2026-10-23", "1.0")
        result = self.service.plan_strategy(daily())
        self.assertEqual(result["action"], "hold")
        self.assertEqual(self.service.report()["orders"], [])
        self.assertEqual(self.service.plan_strategy(daily())["action"], "already_processed")

    def test_insufficient_history_no_intention(self):
        with self.assertRaises(PaperError):
            self.service.plan_strategy(daily().iloc[-30:])
        self.assertEqual(self.service.report()["orders"], [])

    def test_reference_price_cannot_create_leveraged_buy(self):
        plan = self.service.plan_strategy(daily(), reference_price="333.33")
        value = number(json.loads(plan["intention"]["request"])["notional"])
        self.assertLessEqual(value, Decimal(100))
        self.assertGreater(value, 99)

    def test_no_new_plan_while_order_unresolved(self):
        earlier = daily()
        earlier.index = earlier.index - pd.Timedelta(days=7)
        self.service.plan_strategy(earlier, reference_price=200)
        with self.assertRaises(PaperError):
            self.service.plan_strategy(daily())
        self.assertEqual(len(self.service.report()["orders"]), 1)

    def test_strategy_sells_only_reconciled_long_position(self):
        payload = order_payload(ACCOUNT, "seed-demo", notional=10)
        self.service.prepare("seed-demo", payload)
        self.http.behavior = "filled"
        self.service.send(payload["client_order_id"], ACCOUNT)
        plan = self.service.plan_strategy(daily("NEGATIVO"), reference_price=10000)
        order = json.loads(plan["intention"]["request"])
        self.assertEqual(order["side"], "sell")
        self.assertLessEqual(number(order["qty"]), Decimal("0.02"))

    def test_cli_preview_readonly_send_status_report(self):
        with patch("broker.paper_cli.load_config", return_value=self.config), \
                patch("broker.paper_cli.AlpacaPaper", return_value=self.api):
            for args in (["preview", "--intent", "cli-demo"], ["check"],
                         ["send-demo", "--intent", "cli-demo", "--authorize-paper", ACCOUNT],
                         ["status"], ["report"]):
                output = io.StringIO()
                with redirect_stdout(output):
                    self.assertEqual(cli(args), 0)
                result = json.loads(output.getvalue())
                self.assertEqual(result["account_id"], ACCOUNT)
                self.assertNotIn(self.config.key_id, output.getvalue())
                self.assertNotIn(self.config.secret, output.getvalue())
            self.assertEqual(self.http.post_count, 1)
        self.assertNotIn("main", sys.modules)
        self.assertNotIn("execution.paper_engine", sys.modules)
        self.assertNotIn("yfinance", sys.modules)


result = unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(StrategyIntegrationTests))
print(f"RESULTADO ALPACA E2E: tests={result.testsRun}, fallos={len(result.failures)}, errores={len(result.errors)}")
raise SystemExit(0 if result.wasSuccessful() else 1)
