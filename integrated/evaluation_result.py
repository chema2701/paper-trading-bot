"""Join the two executed stages without reclassifying proxy payoffs as fills."""
import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path

from .policy import CRITERIA, VERSION


def finalize(bars,quotes,output):
    def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
    def read(path):return json.loads(path.read_bytes())
    base=read(bars/'report.json');rank=read(quotes/'summary.json')
    if base['criteria']!=CRITERIA or base['policy_version']!=VERSION or base['independent_unseen_data'] is not False:raise ValueError('Unexpected diagnostic or strategy')
    if any(sha(bars/name)!=digest for name,digest in base['evidence_files'].items()) or sha(quotes/'ranking.csv')!=rank['rank_hash']:raise ValueError('Changed input table')
    with (quotes/'ranking.csv').open(encoding='utf-8',newline='') as stream:signals=list(csv.DictReader(stream))
    if len(signals)!=base['threshold_signals'] or len({(row['symbol'],row['at']) for row in signals})!=len(signals):raise ValueError('Missing or repeated signal')
    paths=rank['quoted_scenarios'];candidates=[row for row in signals if row['decision']=='candidato'];completed=[row for row in paths if row['rule']=='threshold_and_rank' and 'net_bps' in row]
    if len(candidates)!=rank['ranked_candidates']:raise ValueError('Ranking count mismatch')
    by_asset=Counter(row['symbol'] for row in signals);by_day=Counter(row['session'] for row in signals)
    result=dict(base,diagnostic_rank_candidates=len(candidates),completed_ranked_payoff_proxies=len(completed),source_quotes_sha256=rank['quote_and_daily_hashes'],ranked_examples=candidates,
        diagnostic_signal_counts_by_asset=dict(by_asset),diagnostic_signal_counts_by_session=dict(by_day),ranked_quote_paths=[row for row in paths if row['rule']=='threshold_and_rank'],
        eligibility_inventory={'training_validation_and_consulted_test':'2026-03-02 through 2026-11-06 excluded; backups are duplicates',
        'exploratory_capture':'2026-11-09 already inspected', 'protected_protocol':'all sessions 2026-11-10 through 2026-11-23 excluded, including parallel copies',
        'historical_diagnostic':'2026-01-26 through 2026-02-27 predates fitting, 24 sessions; not a forward validation', 'first_permissible_forward_session':'2026-11-24'},
        deficits={'independent_sessions':max(0,20-base['eligible_forward_sessions']),'validated_execution_samples_per_proposed_symbol_bin':100,'estimated_lower_bound_bps':None},
        rejection_reason='No independent post-freeze execution sample. Correlated intraday forecasts and proxy exits cannot establish a session-clustered lower bound of +5 bps or 100 validated samples per symbol bin.',
        input_sha256={'bar_report':sha(bars/'report.json'),'quote_report':sha(quotes/'summary.json'),'quoted_scenarios':sha(quotes/'quoted-scenarios.csv')})
    with output.open('x',encoding='utf-8',newline='\n') as stream:json.dump(result,stream,indent=2,allow_nan=False);stream.write('\n')
    return result


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('bars',type=Path);parser.add_argument('quotes',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args();print(finalize(args.bars,args.quotes,args.output)['verdict'])
