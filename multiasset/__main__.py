"""Explicit CLI only. No scheduler, server or process is installed."""
import argparse
import json
import sys
import time

from broker.alpaca_paper import ROOT, PaperError, load_config
from execution.accounting_lock import contexto_datos, BloqueoOcupadoError
from multiasset.engine import Engine, analyze
from multiasset.ledger import Ledger, migrate_copy
from multiasset.provider import Provider
from multiasset.settings import load_settings


def emit(value):
    print(json.dumps(value, ensure_ascii=True, indent=2, allow_nan=False))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Motor multiactivo exclusivamente Alpaca Paper. Arranca APAGADO.')
    parser.add_argument('command', choices=['status', 'analyze', 'migrate-copy', 'run', 'pause'])
    parser.add_argument('--settings', default=str(ROOT / 'config' / 'multiasset.local.json'))
    parser.add_argument('--source', help='Copia SQLite v1 verificada; nunca se modifica el origen')
    parser.add_argument('--authorize-paper', help='UUID paper revisado; no es una clave')
    parser.add_argument('--enable-entries', action='store_true', help='Habilitar expresamente solo esta sesión; requiere límites completos revisados')
    args = parser.parse_args(argv)
    engine = None
    try:
        settings = load_settings(args.settings)
        connected = args.command in {'analyze', 'run'}
        config = load_config(credentials=connected)
        if args.command == 'migrate-copy':
            if not args.source or args.authorize_paper != config.account_id:
                raise PaperError('Indique --source copia v1 y --authorize-paper UUID para crear solo la base v2 independiente')
            emit(migrate_copy(args.source, config))
        elif args.command == 'status':
            # Offline; no credentials/network and no automated activation.
            class Local:
                synthetic = settings.environment == 'synthetic'
            local = Local()
            local.config = config
            emit(Engine(local, settings).status())
        elif args.command == 'pause':
            book = Ledger(config)
            # Independent durable marker: does not wait for a long market-data cycle.
            book.request_pause()
            emit(dict(entries_enabled=False, pending_orders_remain=True, positions_remain=True))
        elif args.command == 'analyze':
            book = Ledger(config)
            # One connected CLI process per base, including read-only analysis.
            with contexto_datos(book.path.parent / 'engine-owner', timeout=0):
                result = analyze(Provider(config, settings), settings)
                if book.path.exists():
                    with contexto_datos(book.path.parent):
                        book.analysis(result)
            emit(result)
        elif args.command == 'run':
            if args.authorize_paper != config.account_id:
                raise PaperError('run requiere --authorize-paper UUID, aun en modo monitor')
            engine = Engine(Provider(config, settings), settings)
            engine.begin(args.authorize_paper, enable=args.enable_entries)
            emit(dict(running=True, entries_enabled=engine.entries, stop='Ctrl+C', pause='python -B -m multiasset pause'))
            while True:
                try:
                    result = engine.cycle()
                    emit(dict(at=result['at'], decision=result['decision'], entries_enabled=engine.entries, execution=result['execution']))
                except PaperError as error:
                    emit(dict(error=str(error), entries_enabled=False))
                time.sleep(settings.interval)
    except KeyboardInterrupt:
        emit(dict(stopped=True, positions_closed=False, orders_canceled=False))
    except (PaperError, BloqueoOcupadoError) as error:
        # No traceback or third-party exception text can expose a credential.
        detail = str(error) if isinstance(error, PaperError) else 'Libro ocupado por otro proceso'
        print('Operación bloqueada: ' + detail, file=sys.stderr)
        return 2
    except Exception:
        print('Error interno; proceso detenido. Consulte estado/pruebas. No se reintentan órdenes.', file=sys.stderr)
        return 2
    finally:
        if engine:
            engine.close()
    return 0


if __name__ == '__main__':
    sys.exit(main())
