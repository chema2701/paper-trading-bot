"""Local storage of the OKX DEMO API key, encrypted with Windows DPAPI (current Windows user).

- The file lives under runtime/okx-demo (ignored by Git) and holds only ciphertext.
- Nothing returns the secret or the passphrase to the dashboard: status() exposes whether a key is saved, when,
  and a short fingerprint of the API key (SHA-256 prefix), never the key itself.
- No plaintext fallback: on a system without DPAPI the key cannot be saved.
"""
import ctypes
import hashlib
import json
import os
import re
from ctypes import wintypes
from datetime import datetime, timezone
from pathlib import Path

ENTROPY = b'paper-candidate/okx-demo/v1'
FILE = 'credentials.dpapi'
_KEY = re.compile(r'^[0-9a-fA-F-]{20,64}$')
_SECRET = re.compile(r'^[0-9A-Za-z]{16,128}$')


class CredentialError(ValueError):
    pass


class _Blob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _blob(data):
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def available():
    return os.name == 'nt'


def protect(data):
    if not available():
        raise CredentialError('El cifrado local (DPAPI de Windows) no está disponible: no se guarda la clave')
    src, _a = _blob(data)
    ent, _b = _blob(ENTROPY)
    out = _Blob()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(src), 'okx-demo', ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)):
        raise CredentialError('Windows no pudo cifrar la clave (DPAPI)')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def unprotect(data):
    if not available():
        raise CredentialError('DPAPI no disponible')
    src, _a = _blob(data)
    ent, _b = _blob(ENTROPY)
    out = _Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)):
        raise CredentialError('No se pudo descifrar la clave con este usuario de Windows')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def fingerprint(api_key):
    return hashlib.sha256(api_key.encode()).hexdigest()[:10]


class CredentialStore:
    def __init__(self, directory, protector=protect, unprotector=unprotect):
        self.path = Path(directory) / FILE
        self.protector, self.unprotector = protector, unprotector
        self._cache = None

    def save(self, api_key, secret, passphrase):
        api_key, secret, passphrase = (str(x or '').strip() for x in (api_key, secret, passphrase))
        if not _KEY.match(api_key):
            raise CredentialError('La API key de OKX tiene formato UUID (letras a-f, números y guiones)')
        if not _SECRET.match(secret):
            raise CredentialError('La Secret key de OKX contiene solo letras y números')
        if not 1 <= len(passphrase) <= 64:
            raise CredentialError('Escribe la passphrase que definiste al crear la clave DEMO')
        record = json.dumps(dict(api_key=api_key, secret=secret, passphrase=passphrase,
                                 saved_at=datetime.now(timezone.utc).isoformat(), environment='demo')).encode()
        blob = self.protector(record)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_bytes(blob)
        os.replace(tmp, self.path)
        self._cache = None
        return self.status()

    def delete(self):
        try:
            self.path.unlink()
        except FileNotFoundError:
            pass
        self._cache = None
        return self.status()

    def _load(self):
        if self._cache is None:
            if not self.path.exists():
                return None
            self._cache = json.loads(self.unprotector(self.path.read_bytes()).decode())
        return self._cache

    def get(self):
        """(api_key, secret, passphrase) or None. Only for signing inside this process."""
        record = self._load()
        return (record['api_key'], record['secret'], record['passphrase']) if record else None

    def status(self):
        try:
            record = self._load()
        except (CredentialError, ValueError, OSError) as error:
            return dict(configured=False, error=str(error), storage='DPAPI de Windows (usuario actual)')
        if not record:
            return dict(configured=False, storage='DPAPI de Windows (usuario actual)', dpapi=available())
        return dict(configured=True, fingerprint=fingerprint(record['api_key']), saved_at=record.get('saved_at'),
                    storage='DPAPI de Windows (usuario actual)', dpapi=available())
