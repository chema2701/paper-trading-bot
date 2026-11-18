"""Kill only this synthetic worker after broker acceptance, before local adoption."""
import json
import os
import subprocess
import sys
from decimal import Decimal
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from broker.alpaca_paper import Config
from integrated.engine import CandidateEngine
from integrated.profile import settings
from integrated.simulation import ACCOUNT,SimulatedProvider,bootstrap


def network_audit(event,args):
    if event in ('socket.connect','socket.bind'):raise RuntimeError('Crash rehearsal has no network')


if __name__=='__main__':
    sys.addaudithook(network_audit)
    folder=Path(sys.argv[1]).resolve()
    if not folder.is_relative_to(ROOT/'test-output'):raise ValueError('New synthetic test-output directory required')
    child=len(sys.argv)>2 and sys.argv[2]=='--child'
    if not child:folder.mkdir(parents=True,exist_ok=False)
    provider=SimulatedProvider(Config(ACCOUNT,root=folder));provider.mark=Decimal('100')
    engine=CandidateEngine(provider,settings(True),clock=lambda:provider.now)
    evidence=folder/'synthetic-broker.json'
    if child:
        bootstrap(provider);engine.begin(ACCOUNT,True);submit=provider.submit
        def power_loss(payload,guard=None):
            submit(payload,guard)
            with evidence.open('x',encoding='utf-8') as stream:
                json.dump({key:getattr(provider,key) for key in ['cash','orders','quantities','posts','fills']},stream,default=str);stream.flush();os.fsync(stream.fileno())
            os._exit(79)
        provider.submit=power_loss;engine.cycle();raise AssertionError('Crash injection did not run')
    stopped=subprocess.run([sys.executable,'-B','-X','utf8',__file__,str(folder),'--child'],timeout=60)
    assert stopped.returncode==79
    state=json.loads(evidence.read_bytes());provider.cash=Decimal(state['cash']);provider.quantities={k:Decimal(v) for k,v in state['quantities'].items()}
    provider.posts,provider.orders,provider.fills=state['posts'],state['orders'],state['fills']
    try:
        engine.begin(ACCOUNT);assert not engine.entries and not engine.management
        engine.cycle();assert len(provider.posts)==1 and len(engine.status()['fills'])==1
        assert engine.status()['protection_issues']
        receipt=dict(simulation=True,abrupt_worker_exit=79,external_orders=0,posts_before_restart=1,posts_after_get_recovery=1,fills_adopted=1,restart_entries=False,restart_management=False,unprotected_position_reported=True)
        (folder/'result.json').write_text(json.dumps(receipt,indent=2)+'\n',encoding='utf-8');print(json.dumps(receipt))
    finally:engine.close()
