"""Publica el final de la salida de la batería como anotaciones de GitHub Actions (visibles sin iniciar sesión).

usage: python tests/ci_annotations.py ci-output.log
Solo se usa en CI cuando la batería falla. Emite las trazas FAIL/ERROR y las últimas líneas, en bloques.
"""
import sys
from pathlib import Path


def escape(text):
    return text.replace('%', '%25').replace('\r', '%0D').replace('\n', '%0A')


def main(path):
    lines = Path(path).read_text(encoding='utf-8', errors='replace').splitlines() if Path(path).exists() else ['(sin salida)']
    lines = [l for l in lines if 'ConvergenceWarning' not in l and l.strip() != 'warnings.warn(']
    blocks, current = [], None
    for line in lines:
        if line.startswith(('ERROR: ', 'FAIL: ')):
            current = [line]; blocks.append(current)
        elif current is not None:
            if line.startswith('=' * 20) or (line.startswith('-' * 20) and len(current) > 3):
                current = None
            else:
                current.append(line)
    blocks = [b[-40:] for b in blocks[:8]]
    tail = lines[-60:]
    blocks += [tail[i:i + 20] for i in range(0, len(tail), 20)]
    for n, block in enumerate(blocks, 1):
        print(f'::error title=Batería {n}/{len(blocks)}::' + escape('\n'.join(block)))


if __name__ == '__main__':
    main(sys.argv[1])
