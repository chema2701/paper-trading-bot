"""Test-only entry point of the SEPARATE training process: lowers the data minimums of THIS process only (the production
constants in mexc/trainer.py are untouched) and optionally sleeps so that timeout/kill handling can be exercised."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from mexc import neural, trainer  # noqa: E402

neural.MIN_TRAIN_ROWS, neural.MIN_DAYS = 800, 1
trainer.MIN_TEST_ROWS, trainer.MIN_VALIDATION_ROWS = 600, 500
trainer.MIN_SYMBOL_BARS['futures'] = 1000
if os.environ.get('TRAINER_TEST_SLEEP'):
    time.sleep(float(os.environ['TRAINER_TEST_SLEEP']))
sys.exit(trainer.main())
