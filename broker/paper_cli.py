"""Explicit paper-only commands. Importing this module performs no actions."""
import argparse
import json
import sys

from broker.alpaca_paper import CONFIG_PATH, AlpacaPaper, PaperError, load_config
from execution.alpaca_execution import PaperExecution, preview


def main(argv=None):
    parser = argparse.ArgumentParser(description="Alpaca PAPER SPY; ningún comando de trading live")
    parser.add_argument("--config", default=str(CONFIG_PATH))
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check", help="Solo GET, sin base local ni órdenes")
    p = sub.add_parser("preview", help="Vista previa OFFLINE de USD 10, sin credenciales")
    p.add_argument("--intent", default="demo-spy-10-20261104")
    p = sub.add_parser("bind", help="Solo GET remotos; crea una base local nueva para cuenta vacía")
    p.add_argument("--account", required=True)
    p = sub.add_parser("send-demo", help="Compra demo USD 10: requiere autorización paper explícita")
    p.add_argument("--intent", default="demo-spy-10-20261104")
    p.add_argument("--authorize-paper", required=True)
    p = sub.add_parser("send", help="Envía exclusivamente una intención persistida")
    p.add_argument("--client-order-id", required=True)
    p.add_argument("--authorize-paper", required=True)
    sub.add_parser("status", help="Consulta órdenes y ejecuciones por identidad; concilia")
    sub.add_parser("report", help="Reporte local, sin conexión ni credenciales")
    p = sub.add_parser("plan-strategy", help="Señal existente desde CSV diario; prepara, no envía")
    p.add_argument("--daily-csv", required=True, help="CSV con Date,Close; sesiones diarias completas")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config, credentials=args.command not in {"preview", "report"})
        if args.command == "preview":
            result = preview(config, args.intent)
        elif args.command == "report":
            from execution.accounting_lock import contexto_datos
            from execution.alpaca_ledger import PaperLedger
            book = PaperLedger(config)
            with contexto_datos(book.path.parent):
                result = book.report()
        else:
            service = PaperExecution(AlpacaPaper(config))
            if args.command == "check":
                result = service.check()
            elif args.command == "bind":
                result = service.bind(args.account)
            elif args.command == "send-demo":
                result = service.demo(args.intent, args.authorize_paper)
            elif args.command == "send":
                result = service.send(args.client_order_id, args.authorize_paper)
            elif args.command == "plan-strategy":
                import pandas as pd
                data = pd.read_csv(args.daily_csv, index_col="Date", parse_dates=True)
                if data.empty or not data.index.is_unique or not data.index.is_monotonic_increasing:
                    raise PaperError("CSV diario vacío, duplicado o desordenado")
                result = service.plan_strategy(data)
            else:
                result = service.synchronize()
        print(json.dumps(result, indent=2, ensure_ascii=True))
        return 0
    except (PaperError, OSError, ValueError, KeyError, TypeError) as error:
        # Remote payloads and arbitrary exception text must never reach the CLI.
        message = str(error) if isinstance(error, PaperError) else "Error local de configuración/datos; detalles ocultos"
        print(json.dumps(dict(error=message, order_sent="no inferir; consultar identidad si hubo intento"), ensure_ascii=True), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
