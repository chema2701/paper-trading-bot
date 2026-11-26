"""Cryptography for phone alerts without third-party packages.

- AES-256-GCM through Windows CNG (bcrypt.dll): every alert is encrypted end to end for one paired phone,
  so Firebase Cloud Messaging only carries ciphertext. The phone decrypts with AES/GCM/NoPadding.
- RSASSA-PKCS1-v1_5 with SHA-256 for the OAuth2 JWT of the Firebase service account (RS256). Signing is
  done with Python integers on the owner's computer; the key never leaves this process.
- DPAPI (current Windows user) for secrets at rest: device keys, FCM tokens and the service account.
"""
import base64
import ctypes
import hashlib
import json
import os
import re
from ctypes import wintypes

_STATUS_AUTH_TAG_MISMATCH = 0xC000A002
ENTROPY = b'paper-candidate/phone-alerts/v1'


class CryptoError(ValueError):
    pass


def b64u(data):
    return base64.urlsafe_b64encode(data).rstrip(b'=').decode()


# ---- AES-256-GCM (Windows CNG) --------------------------------------------------------------------

class _AuthInfo(ctypes.Structure):
    _fields_ = [('cbSize', wintypes.ULONG), ('dwInfoVersion', wintypes.ULONG), ('pbNonce', ctypes.c_void_p),
                ('cbNonce', wintypes.ULONG), ('pbAuthData', ctypes.c_void_p), ('cbAuthData', wintypes.ULONG),
                ('pbTag', ctypes.c_void_p), ('cbTag', wintypes.ULONG), ('pbMacContext', ctypes.c_void_p),
                ('cbMacContext', wintypes.ULONG), ('cbAAD', wintypes.ULONG), ('cbData', ctypes.c_ulonglong),
                ('dwFlags', wintypes.ULONG)]


def _bcrypt():
    if os.name != 'nt':
        raise CryptoError('AES-GCM requiere Windows CNG (bcrypt.dll)')
    lib = ctypes.WinDLL('bcrypt')
    for name in ('BCryptOpenAlgorithmProvider', 'BCryptSetProperty', 'BCryptGenerateSymmetricKey', 'BCryptEncrypt',
                 'BCryptDecrypt', 'BCryptDestroyKey', 'BCryptCloseAlgorithmProvider'):
        getattr(lib, name).restype = ctypes.c_long
    return lib


def _gcm(key, nonce, data, aad, tag=None):
    if len(key) != 32 or len(nonce) != 12:
        raise CryptoError('Clave de 32 bytes y nonce de 12 bytes requeridos')
    lib = _bcrypt()
    alg, handle = ctypes.c_void_p(), ctypes.c_void_p()
    if lib.BCryptOpenAlgorithmProvider(ctypes.byref(alg), 'AES', None, 0):
        raise CryptoError('CNG: AES no disponible')
    try:
        mode = ctypes.create_unicode_buffer('ChainingModeGCM')
        if lib.BCryptSetProperty(alg, 'ChainingMode', mode, ctypes.sizeof(mode), 0):
            raise CryptoError('CNG: modo GCM no disponible')
        key_buf = ctypes.create_string_buffer(key, len(key))
        if lib.BCryptGenerateSymmetricKey(alg, ctypes.byref(handle), None, 0, key_buf, len(key), 0):
            raise CryptoError('CNG: clave AES no aceptada')
        try:
            nonce_buf = ctypes.create_string_buffer(nonce, len(nonce))
            aad_buf = ctypes.create_string_buffer(aad, max(1, len(aad)))
            tag_buf = ctypes.create_string_buffer(tag or b'\0' * 16, 16)
            info = _AuthInfo(ctypes.sizeof(_AuthInfo), 1, ctypes.cast(nonce_buf, ctypes.c_void_p), len(nonce),
                             ctypes.cast(aad_buf, ctypes.c_void_p) if aad else None, len(aad),
                             ctypes.cast(tag_buf, ctypes.c_void_p), 16, None, 0, 0, 0, 0)
            src = ctypes.create_string_buffer(data, max(1, len(data)))
            out = ctypes.create_string_buffer(max(1, len(data)))
            done = wintypes.ULONG(0)
            fn = lib.BCryptEncrypt if tag is None else lib.BCryptDecrypt
            status = fn(handle, src if data else None, len(data), ctypes.byref(info), None, 0, out if data else None,
                        len(data), ctypes.byref(done), 0)
            if status & 0xFFFFFFFF == _STATUS_AUTH_TAG_MISMATCH:
                raise CryptoError('Autenticación GCM inválida')
            if status:
                raise CryptoError(f'CNG: error {status & 0xFFFFFFFF:#x}')
            return out.raw[:done.value], tag_buf.raw
        finally:
            lib.BCryptDestroyKey(handle)
    finally:
        lib.BCryptCloseAlgorithmProvider(alg, 0)


def seal(key, plaintext, aad, nonce=None):
    """Returns nonce, ciphertext||tag (the layout of javax.crypto AES/GCM/NoPadding)."""
    nonce = nonce or os.urandom(12)
    ct, tag = _gcm(key, nonce, plaintext, aad)
    return nonce, ct + tag


def open_sealed(key, nonce, sealed, aad):
    if len(sealed) < 16:
        raise CryptoError('Mensaje cifrado incompleto')
    return _gcm(key, nonce, sealed[:-16], aad, sealed[-16:])[0]


# ---- RS256 for the service-account JWT -------------------------------------------------------------

def _der(data, i):
    tag, length = data[i], data[i + 1]
    i += 2
    if length & 0x80:
        n = length & 0x7F
        length = int.from_bytes(data[i:i + n], 'big')
        i += n
    return tag, data[i:i + length], i + length


def _seq(data):
    out, i = [], 0
    while i < len(data):
        tag, value, i = _der(data, i)
        out.append((tag, value))
    return out


def rsa_private_key(pem):
    """(n, d) of a PKCS#8 'BEGIN PRIVATE KEY' (Firebase service accounts) or PKCS#1 'BEGIN RSA PRIVATE KEY'."""
    match = re.search(r'-----BEGIN (RSA )?PRIVATE KEY-----(.+?)-----END (RSA )?PRIVATE KEY-----', pem, re.S)
    if not match:
        raise CryptoError('Clave privada PEM no reconocida')
    der = base64.b64decode(''.join(match.group(2).split()))
    tag, body, _ = _der(der, 0)
    items = _seq(body)
    if not match.group(1):                  # PKCS#8: version, algorithm, OCTET STRING(RSAPrivateKey)
        if len(items) < 3 or items[2][0] != 0x04 or b'\x2a\x86\x48\x86\xf7\x0d\x01\x01\x01' not in items[1][1]:
            raise CryptoError('La clave no es RSA')
        tag, body, _ = _der(items[2][1], 0)
        items = _seq(body)
    ints = [int.from_bytes(v, 'big') for t, v in items if t == 0x02]
    if len(ints) < 4:
        raise CryptoError('Clave RSA incompleta')
    return ints[1], ints[3]


_SHA256_INFO = bytes.fromhex('3031300d060960864801650304020105000420')


def rs256(pem, message):
    n, d = rsa_private_key(pem)
    k = (n.bit_length() + 7) // 8
    t = _SHA256_INFO + hashlib.sha256(message).digest()
    if k < len(t) + 11:
        raise CryptoError('Clave RSA demasiado corta')
    em = b'\x00\x01' + b'\xff' * (k - len(t) - 3) + b'\x00' + t
    return pow(int.from_bytes(em, 'big'), d, n).to_bytes(k, 'big')


def jwt(pem, claims, key_id=None):
    header = dict(alg='RS256', typ='JWT', **({'kid': key_id} if key_id else {}))
    signing = (b64u(json.dumps(header, separators=(',', ':')).encode()) + '.' +
               b64u(json.dumps(claims, separators=(',', ':')).encode())).encode()
    return signing.decode() + '.' + b64u(rs256(pem, signing))


# ---- DPAPI at rest ---------------------------------------------------------------------------------

class _Blob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _blob(data):
    buf = ctypes.create_string_buffer(data, len(data))
    return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf


def protect(data):
    if os.name != 'nt':
        raise CryptoError('DPAPI no disponible: no se guardan secretos en claro')
    src, _a = _blob(data)
    ent, _b = _blob(ENTROPY)
    out = _Blob()
    if not ctypes.windll.crypt32.CryptProtectData(ctypes.byref(src), 'phone-alerts', ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)):
        raise CryptoError('Windows no pudo cifrar (DPAPI)')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def unprotect(data):
    if os.name != 'nt':
        raise CryptoError('DPAPI no disponible')
    src, _a = _blob(data)
    ent, _b = _blob(ENTROPY)
    out = _Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(ctypes.byref(src), None, ctypes.byref(ent), None, None, 0x1, ctypes.byref(out)):
        raise CryptoError('No se pudo descifrar con DPAPI (¿otro usuario de Windows?)')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


def protect_text(text):
    return base64.b64encode(protect(text.encode())).decode()


def unprotect_text(text):
    return unprotect(base64.b64decode(text)).decode()
