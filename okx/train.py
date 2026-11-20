"""Batch trainer entry point for OKX DEMO data.

Runs the SAME audited pipeline as mexc.trainer (temporal split, calibration, sealed test made only of rows newer than any
test already examined, publication criteria) but in its own process, on OKX data and OKX folders, with packages named
'okx-demo-mlpcal-<market>-<stamp>' so they can never be confused with (or loaded as) MEXC models.
Invoked by okx.service through the learning loop: python -m okx.train --market futures --data ... --models ... --learning ...
"""
import os
import runpy
import sys

KIND = 'okx-demo-mlpcal'


def main():
    os.environ['PAPER_MODEL_KIND'] = KIND
    for name in [m for m in sys.modules if m.startswith('mexc.')]:
        del sys.modules[name]
    runpy.run_module('mexc.trainer', run_name='__main__', alter_sys=True)


if __name__ == '__main__':
    main()
