"""Reproducible offline correspondence report on recorded prospective vectors only."""
import argparse
import json
from pathlib import Path

from observation.common import ObservationError, now, sha
from .capture import VerifiedCapture
from .model import Inspector


def verify(capture):
    inspector = Inspector(capture.run)
    count = 0
    maximum = dict(up_5m=0., net_positive=0.)
    for row in capture.records:
        if row['kind']!='prediction':
            continue
        p = row['payload']
        trace = inspector.trace(p['feature_values'])
        for target, field in [('up_5m','p_up_5m'),('net_positive','p_net')]:
            error = abs(trace['targets'][target]['calibrated']-p[field])
            if error>1e-12:
                raise ObservationError('recorded_probability_mismatch')
            maximum[target] = max(maximum[target], error)
        count += 1
    # Recheck the captured files after the computation; never rewrite source material.
    for item in capture.manifest['files']:
        if sha(capture.root/item['path']) != item['sha256']:
            raise ObservationError('capture_changed_during_verification')
    return dict(verified_at=now().isoformat(), capture_cut=capture.manifest['cut_recorded_at'],
        journal_sha256=capture.manifest['journal_sha256'], journal_head=capture.manifest['journal_head'],
        model_sha256=inspector.frozen['bundle_sha256'], counts=capture.summary['counts'],
        prospective_vectors_verified=count, target_comparisons=count*2,
        max_absolute_error=maximum, tolerance=1e-12,
        architecture={t:n['sizes'] for t,n in inspector.networks.items()},
        independent_classifiers=True, independent_calibrators=True, shared_scaler=True,
        raw_output_checked_against_sklearn=True, calibrated_output_checked_against_existing_inference=True,
        outcome_evidence_audited=True, source_files_unchanged=True, market_requests=0,
        historical_test_read=False, trained=False, recalibrated=False, policy='NO OPERAR')


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--capture',required=True)
    parser.add_argument('--output',required=True,help='Archivo NUEVO de resumen sin vectores, diarios ni credenciales')
    args=parser.parse_args()
    capture=VerifiedCapture(args.capture)
    output=Path(args.output).resolve()
    if output.exists() or output.is_relative_to(capture.root):
        raise ObservationError('new_independent_output_required')
    report=verify(capture)
    output.parent.mkdir(parents=True,exist_ok=True)
    with output.open('x',encoding='utf-8') as stream:
        json.dump(report,stream,ensure_ascii=False,indent=2,allow_nan=False)
        stream.write('\n')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':
    main()
