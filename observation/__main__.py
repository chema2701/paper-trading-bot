"""Explicit finite observation or read-only prospective report; never orders."""
import argparse
import json
import sys
from pathlib import Path

from .common import EXPECTED_FROZEN_SHA, ObservationError, canonical, now, sha, stamp
from .journal import Journal
from .model import inspect_model

ROOT=Path(__file__).resolve().parent.parent
DEFAULT_MODEL=ROOT/'research/experiments/v1-iex-20261108'


def main(argv=None):
    p=argparse.ArgumentParser(description='Observación prospectiva Alpaca IEX, sin órdenes ni entrenamiento.')
    sub=p.add_subparsers(dest='command',required=True)
    for command in ['once','report']:
        s=sub.add_parser(command)
        s.add_argument('--model-run',default=str(DEFAULT_MODEL))
        s.add_argument('--data-dir',required=True)
        s.add_argument('--output',help='Nuevo informe JSON, sin sobrescribir')
        if command=='once':
            s.add_argument('--paper-config',required=True,help='Ruta al archivo paper existente; nunca valores de claves')
    args=p.parse_args(argv)
    source=journal=None
    try:
        frozen=inspect_model(args.model_run)
        if args.command=='once':
            from multiasset.settings import load_settings
            from .source import ObservationSource
            source=ObservationSource(args.paper_config,load_settings(ROOT/'config/multiasset.example.json'),args.model_run,args.data_dir)
            # The explicit once command is a manual, finite activation, never startup automation.
            source.fetch()
            report=source.snapshot(enabled=False)
        else:
            journal=Journal(args.data_dir,frozen['bundle_sha256'],EXPECTED_FROZEN_SHA,read_only=True)
            latest,recent=journal.display()
            report=dict(mode='prospective_observation_report' if journal.authenticity=='provider_market_data' else 'software_test_fixture_report',historical_test=False,model_sha256=frozen['bundle_sha256'],
                        policy='no_operar',summary=journal.summary(),latest=list(latest.values()),recent_outcomes=recent,
                        generated_at=stamp(now()),executor_connected=False,profitability_proven=False)
        if args.output:
            target=Path(args.output)
            target.parent.mkdir(parents=True,exist_ok=True)
            with target.open('xb') as f:
                f.write(canonical(report)+b'\n')
        print(json.dumps(dict(mode=report['mode'],policy='no_operar',summary=report['summary']),ensure_ascii=True,allow_nan=False))
        return 0
    except Exception as e:
        code=e.code if isinstance(e,ObservationError) else 'observation_unavailable'
        print('Observación detenida: '+code+'; detalles privados ocultos.',file=sys.stderr)
        return 2
    finally:
        if source:source.close()
        if journal:journal.close()


if __name__=='__main__':
    raise SystemExit(main())