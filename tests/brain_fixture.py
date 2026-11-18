"""Export the existing verified archive for read-only frontend checks; no training or broker."""
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from multiasset.settings import Settings, example
from neural_view.capture import VerifiedCapture
from neural_view.service import ConsultationService

def main():
    output = Path(sys.argv[1]).resolve()
    if not output.is_relative_to(ROOT/'test-output'):
        raise ValueError('Test output must stay inside test-output')
    output.mkdir(parents=True, exist_ok=True)
    archive = ConsultationService(Settings.parse(example()), ROOT/'research/experiments/v1-iex-20261108',
        VerifiedCapture(ROOT.parent/'red-neuronal-v1/captura-20261109')).state()
    payload = dict(neural_explorer=archive['neural_explorer'], archive=archive)
    (output/'brain-fixture.json').write_text(json.dumps(payload, ensure_ascii=False), encoding='utf-8')
    print(json.dumps(dict(verified=payload['neural_explorer']['capture']['verified'],
        samples=len(payload['neural_explorer']['samples']), source='existing_exploratory_archive'), ensure_ascii=False))

if __name__ == '__main__':
    main()
