import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path

SCHEMA = 'connected-minute-observation-v1'
EXPECTED_FROZEN_SHA = 'b64de65d7a3f240f34402bad15f59953ddbbe1795c1c1d6d5d106f928c9fc3c4'
EXPECTED_MODEL_SHA = '9a48f35926db02f190c5acb2df79ac661e00fca008e7ad5b961b238e6d1b8782'


class ObservationError(RuntimeError):
    def __init__(self, code, message=None):
        self.code = code
        super().__init__(message or code)


def now():
    return datetime.now(timezone.utc)


def instant(value):
    try:
        parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value).replace('Z', '+00:00'))
        if parsed.tzinfo is None:
            raise ValueError
        return parsed.astimezone(timezone.utc)
    except (ValueError, TypeError, AttributeError):
        raise ObservationError('invalid_timestamp') from None


def stamp(value):
    return instant(value).isoformat()


def canonical(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('ascii')


def digest(value):
    return hashlib.sha256(canonical(value)).hexdigest()


def sha(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''):
            h.update(block)
    return h.hexdigest()


def read_json(path):
    return json.loads(Path(path).read_text(encoding='utf-8-sig'))


def safe_path(path):
    path = Path(path).absolute()
    for part in (path, *path.parents):
        if part.is_symlink() or (hasattr(part, 'is_junction') and part.is_junction()):
            raise ObservationError('linked_path_rejected')
    return path


def finite(value):
    return isinstance(value, (float, int)) and not isinstance(value, bool) and math.isfinite(value)