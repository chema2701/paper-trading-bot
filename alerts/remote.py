"""Remote, read-only dashboard for the paired phone through the EXISTING Firebase project (alertas-paper).

Why this design
- The computer keeps running the bot. No port of the router is opened and the dashboard is not published:
  the computer only makes OUTGOING HTTPS requests to Google (Firestore REST + Identity Toolkit REST).
- Every N seconds the computer builds a snapshot of the SAME bot (MexcService.state()), compresses it,
  encrypts it with AES-256-GCM using the per-phone key created when pairing (the key Firebase never sees)
  and writes it to ONE Firestore document per phone: paper_devices/{device_id}/snapshot/current.
- The phone signs in to Firebase Authentication with a custom token signed HERE with the service account
  (uid = device id, claim paper_dashboard=true). The custom token reaches the phone encrypted through FCM;
  the phone keeps only its Firebase refresh token (wrapped with Android Keystore).
- Firestore rules (FIRESTORE_RULES) let a signed-in phone read ONLY its own document; nobody can write
  except the service account (which bypasses rules). Even with wrong rules the content is ciphertext.
- Revocation: the document is deleted, the Firebase user of the phone is disabled (its refresh token stops
  working) and the computer stops publishing. Revoking the phone in the dashboard also revokes this.
- The snapshot carries the real time it was built and the time of the last MEXC data; Firestore adds its own
  updateTime. The app compares them with the phone clock and never shows an old copy as live.
- Read-only: there is NO remote control in this version. Nothing here can start, stop or place orders.
No credential of the server is in the APK; the service account stays here encrypted with DPAPI.
"""
import base64
import json
import os
import threading
import time
import urllib.parse
import urllib.request
import zlib
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import crypto, fcm

SCOPE = ('https://www.googleapis.com/auth/cloud-platform https://www.googleapis.com/auth/datastore '
         'https://www.googleapis.com/auth/identitytoolkit')     # Firestore + Identity Toolkit admin REST
DOC = 'https://firestore.googleapis.com/v1/projects/{project}/databases/(default)/documents/paper_devices/{device}/snapshot/current'
IDT = 'https://identitytoolkit.googleapis.com/v1/projects/{project}/accounts:{op}'
CUSTOM_AUD = 'https://identitytoolkit.googleapis.com/google.identity.identitytoolkit.v1.IdentityToolkit'
AAD = 'paper-dashboard/v1|'
SNAPSHOT_LIMIT = 700_000           # base64 ciphertext bytes; Firestore document limit is 1 MiB
FIRESTORE_RULES = """rules_version = '2';
service cloud.firestore {
  match /databases/{database}/documents {
    // Each paired phone reads ONLY its own encrypted snapshot. Nobody writes from the app.
    match /paper_devices/{deviceId}/snapshot/current {
      allow get: if request.auth != null
                 && request.auth.uid == deviceId
                 && request.auth.token.paper_dashboard == true;
      allow list, create, update, delete: if false;
    }
    // Everything else is closed.
    match /{document=**} {
      allow read, write: if false;
    }
  }
}
"""
DEFAULTS = dict(enabled=False, interval_seconds=30)


def _utc():
    return datetime.now(timezone.utc)


def _iso(dt):
    return dt.astimezone(timezone.utc).isoformat().replace('+00:00', 'Z') if dt else None


class RemoteError(Exception):
    pass


def hint(status, body):
    """Human Spanish explanation of a Google error, with the manual step that fixes it."""
    text = ''
    try:
        err = json.loads(body).get('error', {})
        text = f'{err.get("status") or ""} {err.get("message") or ""}'.strip()
    except (ValueError, AttributeError):
        text = (body or b'')[:200].decode('utf-8', 'replace') if isinstance(body, bytes) else str(body)[:200]
    low = text.lower()
    if status == 404 and 'database' in low:
        return 'Falta crear la base de datos Cloud Firestore del proyecto (paso manual 1).'
    if status == 403 and ('has not been used' in low or 'disabled' in low or 'service_disabled' in low):
        return 'La API de Google necesaria no está habilitada en el proyecto (pasos manuales 1 y 2). ' + text[:160]
    if status == 400 and ('configuration_not_found' in low or 'insufficient_permission' in low):
        return 'Firebase Authentication no está iniciado en el proyecto (paso manual 2: Authentication → Comenzar).'
    if status in (401, 403):
        return f'Google rechazó la credencial del servidor (HTTP {status}): {text[:160]}'
    return f'HTTP {status}: {text[:200]}'


class RemoteDashboard:
    def __init__(self, alerts, mexc, transport=None, clock=_utc, thread=True, monotonic=time.monotonic):
        self.alerts, self.mexc, self.clock = alerts, mexc, clock
        self.transport = transport or fcm._urlopen
        self.path = Path(alerts.dir) / 'remote.json'
        self.state = alerts._load_json(self.path, dict(DEFAULTS, devices={}, revocations=[]))
        self.lock = threading.RLock()
        self.wake, self.stop_event = threading.Event(), threading.Event()
        self._sender, self._sender_key = None, None
        self.last = dict(at=None, ok=None, error=None, bytes=None, seq=int(self.state.get('seq') or 0), duration_ms=None)
        self.last_lookup = None
        self.monotonic = monotonic
        alerts.remote = self
        self.thread = None
        if thread:
            self.thread = threading.Thread(target=self._loop, name='remote-dashboard', daemon=True)
            self.thread.start()

    # ---- persistence / settings ----------------------------------------------------------------------
    def _save(self):
        self.alerts._save_json(self.path, self.state)

    def update(self, raw):
        if not isinstance(raw, dict):
            raise RemoteError('Ajustes inválidos')
        with self.lock:
            if 'enabled' in raw:
                if not isinstance(raw['enabled'], bool):
                    raise RemoteError('enabled debe ser verdadero o falso')
                self.state['enabled'] = raw['enabled']
            if 'interval_seconds' in raw:
                v = raw['interval_seconds']
                if isinstance(v, bool) or not isinstance(v, int) or not 15 <= v <= 600:
                    raise RemoteError('El intervalo debe ser un entero entre 15 y 600 s')
                self.state['interval_seconds'] = v
            self._save()
            self.wake.set()
            return self.view()

    def _sender_for(self, account):
        key = (account['client_email'], account.get('private_key_id'))
        if self._sender is None or self._sender_key != key:
            self._sender = fcm.Sender(account, transport=self.transport, scope=SCOPE)
            self._sender_key = key
        return self._sender

    def _request(self, method, url, body=None, account=None):
        account = account or self.alerts._account()
        if account is None:
            raise RemoteError('Falta la credencial del servidor (cuenta de servicio)')
        sender = self._sender_for(account)
        data = None if body is None else json.dumps(body).encode()
        for attempt in (0, 1):
            try:
                headers = {'Authorization': 'Bearer ' + sender._access_token(force=attempt == 1)}
            except fcm.SendError as error:
                raise RemoteError(str(error)) from None
            if data is not None:
                headers['Content-Type'] = 'application/json; charset=utf-8'
            request = urllib.request.Request(url, data, headers, method=method)
            try:
                status, raw = self.transport(request, 20)
            except OSError as error:
                raise RemoteError(f'Sin conexión con Google: {type(error).__name__}') from None
            if status == 401 and attempt == 0:
                continue
            return status, raw
        return status, raw

    # ---- per-device access -------------------------------------------------------------------------
    def custom_token(self, device_id, account=None):
        """Firebase custom token (RS256, 1 h) for uid=device_id. Only used once by the phone to sign in."""
        account = account or self.alerts._account()
        if account is None:
            raise RemoteError('Falta la credencial del servidor (cuenta de servicio)')
        now = int(self.clock().timestamp())
        claims = dict(iss=account['client_email'], sub=account['client_email'], aud=CUSTOM_AUD, iat=now, exp=now + 3600,
                      uid=device_id, claims=dict(paper_dashboard=True))
        return crypto.jwt(account['private_key'], claims, account.get('private_key_id'))

    def provision(self, device_id):
        """Sends the custom token to the phone, encrypted through FCM (no USB needed). Re-enables a disabled user."""
        with self.lock:
            device = self.alerts._device(device_id)
            if device is None or device.get('revoked_at'):
                raise RemoteError('Teléfono desconocido o revocado')
            client = self.alerts.firebase_client()
            account = self.alerts._account()
            if not client or account is None:
                raise RemoteError('Falta configurar Firebase (google-services.json y cuenta de servicio)')
            entry = self.state['devices'].setdefault(device_id, {})
            if entry.get('disabled'):
                status, raw = self._request('POST', IDT.format(project=client['project_id'], op='update'),
                                            dict(localId=device_id, disableUser=False), account)
                if status not in (200, 400):        # 400 USER_NOT_FOUND: the user is created at sign-in
                    raise RemoteError(hint(status, raw))
                entry['disabled'] = False
            token = self.custom_token(device_id, account)
            now = self.clock()
            alert = dict(id=f'remote-{device_id}-{now.strftime("%Y%m%dT%H%M%S%f")}', kind='remote_access', test=True,
                         generated_at=now.isoformat(), expires_at=(now + timedelta(minutes=55)).isoformat(),
                         title='Dashboard remoto activado', text='Este teléfono ya puede consultar el bot por internet (solo lectura).',
                         custom_token_dpapi=crypto.protect_text(token), project_id=client['project_id'],
                         document=f'paper_devices/{device_id}/snapshot/current', interval_seconds=self.state['interval_seconds'])
            self.alerts._queue_one(alert, devices=[device])
            entry.update(enabled=True, provisioned_at=now.isoformat(), last_error=None)
            self.state['enabled'] = True
            self._save()
            self.wake.set()
            self.alerts._log('remote_provisioned', device=device_id)
            return self.view()

    def revoke(self, device_id, reason='propietario'):
        """Stops publishing for the phone and queues deletion of its document + disabling of its Firebase user (retried)."""
        with self.lock:
            entry = self.state['devices'].setdefault(device_id, {})
            entry.update(enabled=False, revoked_at=self.clock().isoformat(), revoke_reason=reason)
            if device_id not in self.state['revocations']:
                self.state['revocations'].append(device_id)
            self._save()
            self.wake.set()
            self.alerts._log('remote_revoked', device=device_id, reason=reason)
            return self.view()

    def _process_revocations(self, client, account):
        for device_id in list(self.state['revocations']):
            try:
                s1, raw1 = self._request('DELETE', DOC.format(project=client['project_id'], device=device_id), None, account)
                s2, raw2 = self._request('POST', IDT.format(project=client['project_id'], op='update'),
                                         dict(localId=device_id, disableUser=True), account)
                if s1 not in (200, 404) or s2 not in (200, 400):
                    raise RemoteError(hint(s1 if s1 not in (200, 404) else s2, raw1 if s1 not in (200, 404) else raw2))
                entry = self.state['devices'].setdefault(device_id, {})
                entry.update(disabled=True, revocation_done_at=self.clock().isoformat(), last_error=None)
                self.state['revocations'].remove(device_id)
            except RemoteError as error:
                self.state['devices'].setdefault(device_id, {})['last_error'] = 'Revocación pendiente: ' + str(error)
        self._save()

    # ---- snapshot ---------------------------------------------------------------------------------------
    def snapshot(self, now=None):
        return build_snapshot(self.mexc, self.alerts, now or self.clock(), self.state['interval_seconds'])

    def publish_once(self):
        """One publication cycle. Network calls happen outside the alert journal lock."""
        with self.lock:
            client, account = self.alerts.firebase_client(), self.alerts._account()
            if not client or account is None:
                self.last.update(at=self.clock().isoformat(), ok=False, error='Falta configurar Firebase')
                return 0
            if self.state['revocations']:
                self._process_revocations(client, account)
            if not self.state.get('enabled'):
                return 0
            targets = [d for d in self.alerts._active_devices() if self.state['devices'].get(d['id'], {}).get('enabled')]
        if not targets:
            return 0
        started = self.monotonic()
        now = self.clock()
        plain = json.dumps(self.snapshot(now), ensure_ascii=False, separators=(',', ':'), default=str).encode()
        packed = zlib.compress(plain, 9)
        sent = 0
        for device in targets:
            key = base64.b64decode(crypto.unprotect_text(device['key']))
            seq = self.last['seq'] + 1
            nonce, sealed = crypto.seal(key, packed, (AAD + device['id'] + '|' + str(seq)).encode())
            c = base64.b64encode(sealed).decode()
            if len(c) > SNAPSHOT_LIMIT:
                self._fail(device['id'], f'Instantánea demasiado grande ({len(c)} bytes)')
                continue
            body = dict(fields=dict(v=dict(integerValue='1'), seq=dict(integerValue=str(seq)),
                                    generated_at=dict(timestampValue=_iso(now)), n=dict(stringValue=base64.b64encode(nonce).decode()),
                                    c=dict(stringValue=c), plain_bytes=dict(integerValue=str(len(plain)))))
            try:
                status, raw = self._request('PATCH', DOC.format(project=client['project_id'], device=device['id']), body, account)
            except RemoteError as error:
                self._fail(device['id'], str(error))
                continue
            if status != 200:
                self._fail(device['id'], hint(status, raw))
                continue
            with self.lock:
                self.last.update(seq=seq)
                self.state['seq'] = seq
                entry = self.state['devices'].setdefault(device['id'], {})
                entry.update(last_published_at=now.isoformat(), last_error=None, bytes=len(c))
                sent += 1
        with self.lock:
            self.last.update(at=now.isoformat(), ok=sent == len(targets), bytes=len(packed), plain_bytes=len(plain),
                             duration_ms=int((self.monotonic() - started) * 1000), error=None if sent == len(targets) else self.last.get('error'))
            self._save()
        return sent

    def _fail(self, device_id, message):
        with self.lock:
            self.state['devices'].setdefault(device_id, {})['last_error'] = message
            self.last.update(ok=False, error=message, at=self.clock().isoformat())

    def lookup(self):
        """Last sign-in / token refresh of each phone, read from Firebase Authentication (proof of real remote use)."""
        client, account = self.alerts.firebase_client(), self.alerts._account()
        ids = [d for d, e in self.state['devices'].items() if e.get('provisioned_at')]
        if not client or account is None or not ids:
            return None
        status, raw = self._request('POST', IDT.format(project=client['project_id'], op='lookup'), dict(localId=ids), account)
        if status != 200:
            raise RemoteError(hint(status, raw))
        users = json.loads(raw).get('users', [])
        with self.lock:
            for u in users:
                entry = self.state['devices'].setdefault(u.get('localId'), {})
                for src, dst in (('lastLoginAt', 'last_login_at'), ('lastRefreshAt', 'last_refresh_at')):
                    value = u.get(src)
                    if value and str(value).isdigit():
                        value = datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc).isoformat()
                    entry[dst] = value
                entry['auth_disabled'] = bool(u.get('disabled'))
            self.last_lookup = self.clock().isoformat()
            self._save()
        return users

    def _loop(self):
        next_lookup = 0
        while not self.stop_event.is_set():
            self.wake.wait(self.state.get('interval_seconds', 30))
            self.wake.clear()
            if self.stop_event.is_set():
                break
            try:
                self.publish_once()
            except Exception as error:      # noqa: BLE001 - shown in the dashboard; never affects the bot
                self.last.update(at=self.clock().isoformat(), ok=False, error=f'{type(error).__name__}: {error}')
            if self.monotonic() >= next_lookup and self.state.get('enabled'):
                next_lookup = self.monotonic() + 600
                try:
                    self.lookup()
                except Exception as error:  # noqa: BLE001
                    self.last['lookup_error'] = str(error)[:300]

    def close(self):
        self.stop_event.set()
        self.wake.set()
        if self.thread:
            self.thread.join(15)

    def view(self):
        with self.lock:
            devices = {k: {kk: vv for kk, vv in v.items()} for k, v in self.state['devices'].items()}
            return dict(enabled=bool(self.state.get('enabled')), interval_seconds=self.state['interval_seconds'], devices=devices,
                        pending_revocations=list(self.state['revocations']), last=dict(self.last), last_lookup=self.last_lookup,
                        rules=FIRESTORE_RULES, document='paper_devices/{id_del_teléfono}/snapshot/current',
                        note='Solo lectura: el teléfono consulta una copia cifrada del dashboard; no existe control remoto en esta versión.')


# ---- snapshot builder ---------------------------------------------------------------------------------------

def _trim(obj, limit):
    text = json.dumps(obj, ensure_ascii=False, default=str)
    return obj if len(text) <= limit else None


def _closes(bars, now, minutes, points):
    rows = sorted((b for b in bars or [] if int(b['open_time']) + 60000 <= now.timestamp() * 1000), key=lambda b: int(b['open_time']))[-minutes:]
    if len(rows) < 2:
        return None
    n = min(points, len(rows))
    idx = sorted({round(i * (len(rows) - 1) / (n - 1)) for i in range(n)})
    return [[int(rows[i]['open_time']) // 1000 + 60, str(rows[i]['close'])] for i in idx]


ASSET_KEYS = ('symbol', 'market', 'status', 'held', 'operable', 'bid', 'ask', 'quote_at', 'decision', 'decision_reasons', 'decision_at',
              'decision_policy', 'probabilities', 'thresholds', 'volume24', 'spread_bps', 'neural_covered', 'reasons')


def _decider(d):
    if not isinstance(d, dict):
        return None
    small = {k: d.get(k) for k in ('policy', 'id', 'label', 'loaded', 'validated', 'error', 'version', 'follow_latest')}
    model = d.get('model')
    if _trim(model, 4000) is not None:
        small['model'] = model
    return small


def build_snapshot(mexc, alerts, now, interval):
    """Read-only copy of what the dashboard shows, reduced for a phone. Every number comes from the bot's own state."""
    st = mexc.state()
    markets = {}
    for m, info in st['markets'].items():
        acc = info.get('account') or {}
        markets[m] = dict(session=info.get('session'), entries=info.get('entries'), blockers=info.get('blockers') or [],
                          policy=mexc.policy_id(m), decider=_decider(info.get('decider')), hold=info.get('hold'),
                          account={k: acc.get(k) for k in ('balance', 'available', 'asset', 'realized', 'daily_realized', 'funding')},
                          orders=[{k: o.get(k) for k in ('request_id', 'symbol', 'status', 'origin', 'created_at', 'filled', 'payload')}
                                  for o in (info.get('orders') or [])[:30]],
                          fills=(info.get('fills') or [])[:40], quotes=len(info.get('quotes') or {}),
                          symbols=len(info.get('symbols') or []))
        for o in markets[m]['orders']:
            p = o.get('payload') or {}
            o['payload'] = {k: p.get(k) for k in ('side', 'notional', 'quantity', 'vol', 'price', 'stop_price', 'take_price',
                                                  'stop_loss_price', 'take_profit_price', 'leverage', 'type')}
    assets = sorted(st.get('assets') or [], key=lambda a: (not a.get('held'), not a.get('operable'), -(float(a.get('volume24') or 0))))
    assets = [{k: a.get(k) for k in ASSET_KEYS} for a in assets[:120]]
    for a in assets:
        a['decision_reasons'] = (a.get('decision_reasons') or [])[:3]
        a['reasons'] = (a.get('reasons') or [])[:2]
    charts = {}
    wanted = [a for a in assets if a['held']] + [a for a in assets if not a['held']][:16]
    for a in wanted[:24]:
        pts = _closes(mexc.collector.bars(a['market'], a['symbol']), now, 120, 60)
        if pts:
            charts[f'{a["market"]}:{a["symbol"]}'] = pts
    try:
        equity = mexc.equity_series(24)
    except Exception:      # noqa: BLE001
        equity = dict(points=[])
    eq_points = [[p.get('at'), p.get('equity') or (p.get('total') or {}).get('equity')] for p in equity.get('points', [])][-240:]
    alert_state = alerts.state(limit=40)
    learning = st.get('learning') or {}
    learning_small = {k: learning.get(k) for k in ('phase', 'enabled', 'running', 'runs', 'last_run', 'last_cycle_at', 'next_cycle_at',
                                                   'wait_reason', 'error', 'examined', 'stages')}
    learning_small = {k: v for k, v in learning_small.items() if _trim(v, 8000) is not None}
    registry = learning.get('registry')
    if _trim(registry, 12000) is not None:
        learning_small['registry'] = registry
    rel = alert_state['relevance']
    last_poll = st.get('last_poll')
    return dict(
        v=1, generated_at=now.isoformat(), interval_seconds=interval, release=st.get('release'), source=st.get('source'),
        real_data=str(st.get('source') or '').startswith('api.mexc.com'), observing=bool(st.get('observing')), last_poll=last_poll,
        errors=(st.get('errors') or [])[:6], mode='simulación local (paper); sin dinero real; consulta de solo lectura',
        portfolio=dict(summary=st['portfolio']['summary'], positions=[{k: v for k, v in p.items() if not str(k).startswith('_')}
                                                                     for p in st['portfolio']['positions']][:60]),
        equity=eq_points, equity_basis=equity.get('basis'), markets=markets, assets=assets, charts=charts,
        chart_note='Cierres reales de 1 min de MEXC (últimas 2 h, hasta 60 puntos) en el momento de esta copia.',
        model=_trim(st.get('model'), 15000), brain=_trim(st.get('brain'), 6000), policy=_trim(st.get('policy'), 3000),
        learning=learning_small, selection={m: mexc.policy_id(m) for m in st['markets']},
        alerts=dict(recent=alert_state['recent'][:40], evaluations=alert_state['evaluations'][:40], evaluation=alert_state['evaluation'],
                    counts=alert_state['counts'], relevance=dict(values=rel['values'], explained=rel['explained'], note=rel['note'])))
