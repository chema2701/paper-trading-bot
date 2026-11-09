import argparse
import sys

from .common import ResearchError, load_json, validate_config


def main(argv=None):
    parser = argparse.ArgumentParser(description='Isolated minute probability research. No orders, account reads or executor integration.')
    parser.add_argument('--config', default='research/config.v1.json')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('download')
    p.add_argument('--credentials-file', required=True, help='Path to existing paper local JSON. Never pass key values.')
    p.add_argument('--data', required=True, help='New directory for immutable market-data download.')
    p = sub.add_parser('audit')
    p.add_argument('--data', required=True)
    for name in ['train', 'evaluate', 'predict']:
        p = sub.add_parser(name)
        p.add_argument('--data', required=True)
        p.add_argument('--run', required=True)
        if name == 'evaluate':
            p.add_argument('--output', help='New directory for exact reproduction of frozen test; logged as replay.')
        if name == 'predict':
            p.add_argument('--asof', required=True, help='Timezone-aware timestamp; only bars available before this instant are used.')
            p.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    try:
        cfg = validate_config(load_json(args.config))
        if args.command == 'download':
            from .data import download
            result = download(cfg, args.data, args.credentials_file)
            print(f'Authentic dataset completed: {result}')
        elif args.command == 'audit':
            from .data import audit_dataset
            _, _, report, _ = audit_dataset(args.data)
            print(f'Audited {report["input_rows"]} bars, {report["expected_sessions"]} sessions. See audit.json and coverage_by_session.csv.')
        elif args.command == 'train':
            from .experiment import train
            frozen = train(args.data, args.run, cfg)
            print(f'Frozen research experiment. Selected: {frozen["champion"]}. Final test has not been evaluated.')
        elif args.command == 'evaluate':
            from .experiment import evaluate
            result = evaluate(args.data, args.run, args.output)
            print(f'Final test reported for {result["partition"]["samples"]} examples. See evaluation/report.json. No predictive edge is implied.')
        elif args.command == 'predict':
            from .experiment import predict
            result = predict(args.data, args.run, args.asof, args.output)
            print(f'Saved {len(result)} offline predictions; no order connection.')
        return 0
    except ResearchError as e:
        print(f'Research stopped: {e}', file=sys.stderr)
        return 2
    except FileExistsError:
        print('Research stopped: destination exists. Artifacts/data are not overwritten; choose a new versioned path.', file=sys.stderr)
        return 2


if __name__ == '__main__':
    raise SystemExit(main())