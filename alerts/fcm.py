"""Firebase Cloud Messaging HTTP v1 sender (official REST API, no SDK).

Docs: https://firebase.google.com/docs/cloud-messaging/send/v1-api and
https://firebase.google.com/docs/cloud-messaging/manage-tokens (UNREGISTERED / INVALID_ARGUMENT = token no longer valid).

Only data messages are sent; the data holds AES-GCM ciphertext for one phone. The service-account
private key stays on this computer (DPAPI) and is used to obtain a short-lived OAuth2 access token.
"""
import json
import time
import urllib.error
import urllib.parse
import urllib.request

from . import crypto

SCOPE = 'https://www.googleapis.com/auth/firebase.messaging'
SEND = 'https://fcm.googleapis.com/v1/projects/{project}/messages:send'
TOKEN_URI = 'https://oauth2.googleapis.com/token'


class SendError(Exception):
    """retry: transient (network, 429, 5xx); dead_token: the phone must pair again."""

    def __init__(self, message, retry=False, dead_token=False, status=None):
        super().__init__(message)
        self.retry, self.dead_token, self.status = retry, dead_token, status


def _urlopen(request, timeout):
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, response.read(65536)
    except urllib.error.HTTPError as error:
        return error.code, error.read(65536)


def validate_account(raw):
    """Checks the shape of a Firebase service-account JSON without echoing any secret."""
    if not isinstance(raw, dict) or raw.get('type') != 'service_account':
        raise ValueError('El archivo no es una clave de cuenta de servicio de Google (type=service_account)')
    for key in ('project_id', 'private_key', 'client_email'):
        if not isinstance(raw.get(key), str) or not raw[key]:
            raise ValueError(f'Falta {key} en la cuenta de servicio')
    crypto.rsa_private_key(raw['private_key'])
    uri = raw.get('token_uri') or TOKEN_URI
    if urllib.parse.urlsplit(uri).netloc != 'oauth2.googleapis.com':
        raise ValueError('token_uri inesperado; solo se admite oauth2.googleapis.com')
    return dict(project_id=raw['project_id'], client_email=raw['client_email'], private_key=raw['private_key'],
                private_key_id=raw.get('private_key_id'), token_uri=uri)


class Sender:
    def __init__(self, account, transport=_urlopen, clock=time.time, timeout=10, scope=SCOPE):
        self.account, self.transport, self.clock, self.timeout, self.scope = account, transport, clock, timeout, scope
        self._token, self._expires = None, 0

    def _access_token(self, force=False):
        now = self.clock()
        if self._token and not force and now < self._expires - 60:
            return self._token
        a = self.account
        assertion = crypto.jwt(a['private_key'], dict(iss=a['client_email'], scope=self.scope, aud=a['token_uri'],
                                                       iat=int(now), exp=int(now) + 3600), a.get('private_key_id'))
        body = urllib.parse.urlencode(dict(grant_type='urn:ietf:params:oauth:grant-type:jwt-bearer', assertion=assertion)).encode()
        request = urllib.request.Request(a['token_uri'], body, {'Content-Type': 'application/x-www-form-urlencoded'})
        try:
            status, raw = self.transport(request, self.timeout)
        except OSError as error:
            raise SendError(f'Sin conexión con Google OAuth: {type(error).__name__}', retry=True) from None
        if status != 200:
            raise SendError(f'Google OAuth rechazó la cuenta de servicio (HTTP {status})', retry=status >= 500 or status == 429, status=status)
        data = json.loads(raw)
        self._token, self._expires = data['access_token'], now + int(data.get('expires_in', 3600))
        return self._token

    def send(self, token, data, ttl_seconds, collapse=None):
        """data: dict of strings. Returns the FCM message name (accepted by FCM, NOT proof of delivery)."""
        message = dict(token=token, data=data, android=dict(priority='HIGH', ttl=f'{max(1, int(ttl_seconds))}s',
                                                             **({'collapse_key': collapse} if collapse else {})))
        body = json.dumps(dict(message=message)).encode()
        url = SEND.format(project=urllib.parse.quote(self.account['project_id'], safe=''))
        for attempt in (0, 1):
            request = urllib.request.Request(url, body, {'Content-Type': 'application/json; charset=utf-8',
                                                         'Authorization': 'Bearer ' + self._access_token(force=attempt == 1)})
            try:
                status, raw = self.transport(request, self.timeout)
            except OSError as error:
                raise SendError(f'Sin conexión con FCM: {type(error).__name__}', retry=True) from None
            if status == 401 and attempt == 0:
                continue
            break
        if status == 200:
            return json.loads(raw).get('name', '')
        try:
            detail = json.loads(raw).get('error', {})
        except ValueError:
            detail = {}
        codes = {d.get('errorCode') for d in detail.get('details', []) if isinstance(d, dict)}
        reason = (sorted(c for c in codes if c) or [detail.get('status') or f'HTTP {status}'])[0]
        dead = 'UNREGISTERED' in codes or (status == 404) or (status == 400 and 'INVALID_ARGUMENT' in codes | {detail.get('status')}
                                                             and 'registration token' in str(detail.get('message', '')).lower())
        retry = status == 429 or status >= 500
        raise SendError(f'FCM rechazó el envío: {reason}', retry=retry, dead_token=dead, status=status)
