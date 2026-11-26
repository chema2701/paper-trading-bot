"""Phone alerts of the MEXC simulation: journal, paired phones, end-to-end encryption and FCM delivery.

Guarantees
- Alerts come only from MexcService decisions (dry signals during observation) and from the simulated books.
- One alert id per signal / simulated order; ids and the book watermarks are durable (SQLite), so nothing is
  repeated every cycle nor after a restart. Repeated opportunities of the same symbol/direction are suppressed
  for the configured holding time.
- Opportunities carry an expiry: expired or stale ones are never sent (checked again right before sending).
- Delivery runs in its own thread with retries; a failure here never blocks observation or simulated management.
- Data from fixtures / non-real sources is journaled as TEST and never pushed as a normal alert.
- Secrets (service account, device keys, FCM tokens) are stored with DPAPI under runtime/alerts (ignored by Git).
"""
import base64
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import crypto, fcm, signals

MARKETS = ('spot', 'futures')
PAIR_WINDOW = timedelta(minutes=10)
PAIR_ATTEMPTS = 5
APP_PACKAGE = 'mx.paper.alertas'
SCHEMA = '''
CREATE TABLE IF NOT EXISTS meta(k TEXT PRIMARY KEY, v TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS alerts(id TEXT PRIMARY KEY, kind TEXT NOT NULL, market TEXT, symbol TEXT, direction TEXT,
  policy TEXT, test INTEGER NOT NULL, created_at TEXT NOT NULL, expires_at TEXT, payload TEXT NOT NULL, status TEXT NOT NULL);
CREATE INDEX IF NOT EXISTS alerts_recent ON alerts(created_at);
CREATE TABLE IF NOT EXISTS deliveries(alert_id TEXT NOT NULL, device_id TEXT NOT NULL, status TEXT NOT NULL, attempts INTEGER NOT NULL,
  next_at TEXT NOT NULL, last_error TEXT, sent_at TEXT, fcm_name TEXT, acked_at TEXT, PRIMARY KEY(alert_id, device_id));
CREATE TABLE IF NOT EXISTS tracked(market TEXT NOT NULL, request_id TEXT NOT NULL, first_seen TEXT NOT NULL, PRIMARY KEY(market, request_id));
CREATE TABLE IF NOT EXISTS log(seq INTEGER PRIMARY KEY AUTOINCREMENT, at TEXT NOT NULL, kind TEXT NOT NULL, detail TEXT NOT NULL);
'''
DEFAULT_SETTINGS = dict(enabled=False, opportunities=True, simulated=True, markets=dict(spot=True, futures=True),
                        lockscreen_details=False)


def _utc():
    return datetime.now(timezone.utc)


def _dt(text):
    return datetime.fromisoformat(text) if text else None


class AlertError(ValueError):
    pass


WIRE_LIMIT = 2700      # plaintext bytes; AES-GCM + base64 must stay under the 4 KB FCM data limit


def wire(alert):
    """Bytes sent to the phone. Fixed texts (disclaimer, manual note) are shortened before reasons are cut."""
    item = dict(alert)
    plain = json.dumps(item, ensure_ascii=False, separators=(',', ':')).encode()
    if len(plain) > WIRE_LIMIT:
        item.pop('disclaimer', None)
        item.pop('manual_note', None)
        item['fixed_texts'] = 'app'          # the app shows its own copy of both texts
        plain = json.dumps(item, ensure_ascii=False, separators=(',', ':')).encode()
    if len(plain) > WIRE_LIMIT and item.get('reasons'):
        first = str(item['reasons'][0])
        size = len(first)
        while True:
            item['reasons'] = [first[:size] + '…']
            item['reasons_truncated'] = True
            plain = json.dumps(item, ensure_ascii=False, separators=(',', ':')).encode()
            if len(plain) <= WIRE_LIMIT or size <= 40:
                break
            size = max(40, size - max(10, (len(plain) - WIRE_LIMIT)))
    return plain


class AlertService:
    def __init__(self, runtime_dir, clock=_utc, transport=None, sender_thread=True, real_source=None):
        self.dir = Path(runtime_dir)
        self.dir.mkdir(parents=True, exist_ok=True)
        self.clock, self.transport = clock, transport
        self.lock = threading.RLock()
        self.db = sqlite3.connect(self.dir / 'alerts.sqlite3', isolation_level=None, check_same_thread=False)
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript(SCHEMA)
        if self._meta('installed_at') is None:
            self._set_meta('installed_at', self.clock().isoformat())
        self.settings_path = self.dir / 'settings.json'
        self.devices_path = self.dir / 'devices.json'
        self.firebase_path = self.dir / 'firebase-client.json'
        self.account_path = self.dir / 'fcm-service-account.dpapi'
        self.settings = self._load_json(self.settings_path, DEFAULT_SETTINGS)
        self.devices = self._load_json(self.devices_path, dict(devices=[]))['devices']
        self.pairing = None
        self._sender = None
        self.errors = []
        self.last_observe = None
        self.last_evaluation = {}
        # real_source(service) -> bool: only real api.mexc.com data produces normal alerts
        self.real_source = real_source or (lambda svc: str(getattr(svc, 'source', '')).startswith('api.mexc.com'))
        self.stop_event = threading.Event()
        self.wake = threading.Event()
        self.thread = None
        if sender_thread:
            self.thread = threading.Thread(target=self._loop, name='phone-alerts', daemon=True)
            self.thread.start()

    # ---- persistence -----------------------------------------------------------------------------
    @staticmethod
    def _load_json(path, default):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
            if isinstance(default, dict) and isinstance(data, dict):
                merged = json.loads(json.dumps(default))
                merged.update(data)
                return merged
            return data
        except (OSError, ValueError):
            return json.loads(json.dumps(default))

    @staticmethod
    def _save_json(path, data):
        tmp = path.with_suffix('.tmp')
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding='utf-8')
        os.replace(tmp, path)

    def _meta(self, key):
        row = self.db.execute('SELECT v FROM meta WHERE k=?', (key,)).fetchone()
        return row and row[0]

    def _set_meta(self, key, value):
        self.db.execute('INSERT INTO meta VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v', (key, str(value)))

    def _log(self, kind, **detail):
        self.db.execute('INSERT INTO log(at,kind,detail) VALUES(?,?,?)', (self.clock().isoformat(), kind,
                                                                         json.dumps(detail, ensure_ascii=False, default=str)))

    def close(self):
        self.stop_event.set()
        self.wake.set()
        if self.thread:
            self.thread.join(15)
        self.db.close()

    # ---- owner settings --------------------------------------------------------------------------
    def wants_opportunities(self):
        return bool(self.settings.get('enabled') and self.settings.get('opportunities'))

    def update_settings(self, raw):
        if not isinstance(raw, dict):
            raise AlertError('Ajustes inválidos')
        with self.lock:
            new = json.loads(json.dumps(self.settings))
            for key in ('enabled', 'opportunities', 'simulated', 'lockscreen_details'):
                if key in raw:
                    if not isinstance(raw[key], bool):
                        raise AlertError(f'{key} debe ser verdadero o falso')
                    new[key] = raw[key]
            if 'markets' in raw:
                if not isinstance(raw['markets'], dict) or any(not isinstance(raw['markets'].get(m, True), bool) for m in MARKETS):
                    raise AlertError('Mercados inválidos')
                new['markets'] = {m: raw['markets'].get(m, new['markets'].get(m, True)) for m in MARKETS}
            self._save_json(self.settings_path, new)
            self._log('settings', before=self.settings, after=new)
            self.settings = new
            return self.state()

    # ---- Firebase configuration (client options + server credential) ---------------------------------
    def save_firebase_client(self, raw):
        """google-services.json of the Android app registered in Firebase (not a server secret)."""
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
            info = data['project_info']
            client = next(c for c in data['client'] if c['client_info']['android_client_info']['package_name'] == APP_PACKAGE)
            options = dict(project_id=info['project_id'], sender_id=info['project_number'],
                           app_id=client['client_info']['mobilesdk_app_id'], api_key=client['api_key'][0]['current_key'])
        except (ValueError, KeyError, TypeError, IndexError, StopIteration):
            raise AlertError(f'google-services.json no válido o sin una app Android con paquete {APP_PACKAGE}') from None
        with self.lock:
            self._save_json(self.firebase_path, options)
            self._log('firebase_client', project_id=options['project_id'])
            return self.state()

    def firebase_client(self):
        return self._load_json(self.firebase_path, None)

    def save_account(self, raw):
        """Service-account JSON (server secret): validated, encrypted with DPAPI, never returned."""
        try:
            data = json.loads(raw) if isinstance(raw, str) else raw
            account = fcm.validate_account(data)
        except (ValueError, TypeError, crypto.CryptoError) as error:
            raise AlertError(str(error)) from None
        with self.lock:
            client = self.firebase_client()
            if client and client['project_id'] != account['project_id']:
                raise AlertError(f'La cuenta de servicio es del proyecto {account["project_id"]} y la app de {client["project_id"]}')
            blob = crypto.protect(json.dumps(account).encode())
            tmp = self.account_path.with_suffix('.tmp')
            tmp.write_bytes(blob)
            os.replace(tmp, self.account_path)
            self._log('fcm_account_saved', project_id=account['project_id'], client_email=account['client_email'])
            self._sender = None
            return self.state()

    def delete_account(self):
        with self.lock:
            try:
                self.account_path.unlink()
            except FileNotFoundError:
                pass
            self._sender = None
            self._log('fcm_account_deleted')
            return self.state()

    def _account(self):
        try:
            return json.loads(crypto.unprotect(self.account_path.read_bytes()))
        except (OSError, ValueError, crypto.CryptoError):
            return None

    def _fcm(self):
        if self._sender is None:
            account = self._account()
            if account is None:
                return None
            self._sender = fcm.Sender(account, **({'transport': self.transport} if self.transport else {}))
        return self._sender

    # ---- pairing over the USB tunnel (adb reverse) --------------------------------------------------
    def open_pairing(self):
        with self.lock:
            if not self.firebase_client():
                raise AlertError('Primero carga google-services.json del proyecto de Firebase')
            code = f'{secrets.randbelow(10 ** 6):06d}'
            self.pairing = dict(code=code, opened_at=self.clock(), attempts=0, pending={})
            self._log('pairing_opened')
            return dict(code=code, expires_at=(self.clock() + PAIR_WINDOW).isoformat())

    def cancel_pairing(self):
        with self.lock:
            self.pairing = None
            return self.state()

    def _pairing_open(self):
        p = self.pairing
        if p is None or self.clock() - p['opened_at'] > PAIR_WINDOW:
            self.pairing = None
            raise AlertError('No hay una vinculación abierta en el dashboard (o caducó)')
        return p

    def pair_start(self, body):
        """Phone -> computer through `adb reverse`: code shown in the dashboard. Returns the per-device key."""
        with self.lock:
            p = self._pairing_open()
            if p['attempts'] >= PAIR_ATTEMPTS:
                self.pairing = None
                raise AlertError('Demasiados intentos; abre una vinculación nueva')
            p['attempts'] += 1
            if not hmac.compare_digest(str(body.get('code', '')), p['code']):
                raise AlertError('Código incorrecto')
            name = str(body.get('name') or 'Teléfono')[:60]
            pair_id = secrets.token_urlsafe(16)
            key = os.urandom(32)
            device_id = 'dev-' + secrets.token_hex(6)
            p['pending'][pair_id] = dict(key=key, device_id=device_id, name=name, model=str(body.get('model') or '')[:60],
                                         app_version=str(body.get('app_version') or '')[:20])
            client = self.firebase_client()
            return dict(pair_id=pair_id, device_id=device_id, key=base64.b64encode(key).decode(), firebase=client,
                        server='candidata-paper · alertas MEXC simulado', lockscreen_details=self.settings['lockscreen_details'])

    def pair_finish(self, body):
        with self.lock:
            p = self._pairing_open()
            item = p['pending'].get(str(body.get('pair_id', '')))
            token = str(body.get('token', ''))
            if item is None or not 20 <= len(token) <= 4096:
                raise AlertError('Vinculación desconocida o token inválido')
            expected = hmac.new(item['key'], (body['pair_id'] + '|' + token).encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(str(body.get('mac', '')), expected):
                raise AlertError('Prueba de posesión inválida')
            device = dict(id=item['device_id'], name=item['name'], model=item['model'], app_version=item['app_version'],
                          paired_at=self.clock().isoformat(), revoked_at=None, token=crypto.protect_text(token),
                          key=crypto.protect_text(base64.b64encode(item['key']).decode()), last_ok_at=None, last_error=None,
                          last_ack_at=None, project_id=self.firebase_client()['project_id'])
            self.devices.append(device)
            self._save_json(self.devices_path, dict(devices=self.devices))
            self.pairing = None
            self._log('device_paired', device=device['id'], name=device['name'])
            self._queue_one(dict(id=f'pair-{device["id"]}', kind='pairing', test=True, generated_at=self.clock().isoformat(),
                                 expires_at=(self.clock() + timedelta(hours=1)).isoformat(),
                                 title='Vinculación completada', text='Este teléfono recibirá las alertas del bot (simulación MEXC).'),
                            devices=[device])
            return dict(device_id=device['id'])

    def ack(self, body):
        """Receipt confirmation sent by the app through the USB tunnel (verifies real delivery)."""
        with self.lock:
            device = self._device(body.get('device_id'))
            if device is None or device.get('revoked_at'):
                raise AlertError('Dispositivo desconocido o revocado')
            ids = body.get('ids') if isinstance(body.get('ids'), list) else []
            msg = '|'.join([device['id']] + [str(i) for i in ids[:200]])
            key = base64.b64decode(crypto.unprotect_text(device['key']))
            if not hmac.compare_digest(str(body.get('mac', '')), hmac.new(key, msg.encode(), hashlib.sha256).hexdigest()):
                raise AlertError('Firma de confirmación inválida')
            now = self.clock().isoformat()
            for alert_id in ids[:200]:
                self.db.execute('UPDATE deliveries SET acked_at=COALESCE(acked_at,?) WHERE alert_id=? AND device_id=?',
                                (now, str(alert_id), device['id']))
            device['last_ack_at'] = now
            self._save_json(self.devices_path, dict(devices=self.devices))
            self._log('ack', device=device['id'], count=len(ids))
            return dict(acked=len(ids))

    def renew_token(self, body):
        """New FCM token of a paired phone (Firebase may rotate it), signed with the device key, through the USB tunnel."""
        with self.lock:
            device = self._device(body.get('device_id'))
            token = str(body.get('token', ''))
            if device is None or device.get('revoked_at') or not 20 <= len(token) <= 4096:
                raise AlertError('Dispositivo desconocido, revocado o token inválido')
            key = base64.b64decode(crypto.unprotect_text(device['key']))
            if not hmac.compare_digest(str(body.get('mac', '')), hmac.new(key, f'{device["id"]}|{token}'.encode(), hashlib.sha256).hexdigest()):
                raise AlertError('Firma inválida')
            device['token'], device['last_error'] = crypto.protect_text(token), None
            self._save_json(self.devices_path, dict(devices=self.devices))
            self._log('token_renewed', device=device['id'])
            return dict(renewed=True)

    def _device(self, device_id):
        return next((d for d in self.devices if d['id'] == device_id), None)

    def revoke(self, device_id):
        with self.lock:
            device = self._device(device_id)
            if device is None:
                raise AlertError('Dispositivo desconocido')
            if device.get('revoked_at') is None:
                # last encrypted message so the app wipes its key; then the token is forgotten
                self._queue_one(dict(id=f'revoke-{device["id"]}', kind='revoked', test=True, generated_at=self.clock().isoformat(),
                                     expires_at=(self.clock() + timedelta(hours=24)).isoformat(),
                                     title='Teléfono desvinculado', text='La computadora revocó este teléfono.'), devices=[device], force=True)
                device['revoked_at'] = self.clock().isoformat()
                self.db.execute("UPDATE deliveries SET status='revocado' WHERE device_id=? AND status='pendiente' AND alert_id!=?",
                                (device['id'], f'revoke-{device["id"]}'))
                self._save_json(self.devices_path, dict(devices=self.devices))
                self._log('device_revoked', device=device['id'])
            return self.state()

    def send_test(self):
        with self.lock:
            now = self.clock()
            alert = dict(id=f'test-{now.strftime("%Y%m%dT%H%M%S%f")}', kind='test', test=True, generated_at=now.isoformat(),
                         expires_at=(now + timedelta(hours=1)).isoformat(), title='PRUEBA — no es una señal',
                         text='Notificación de prueba enviada desde el dashboard. No contiene datos de mercado.')
            count = self._queue_one(alert, devices=self._active_devices())
            if not count:
                raise AlertError('No hay teléfonos vinculados activos')
            return self.state()

    def _active_devices(self):
        return [d for d in self.devices if not d.get('revoked_at')]

    # ---- journal ------------------------------------------------------------------------------------
    def _insert(self, alert, status):
        cur = self.db.execute('INSERT OR IGNORE INTO alerts VALUES(?,?,?,?,?,?,?,?,?,?,?)', (
            alert['id'], alert['kind'], alert.get('market'), alert.get('symbol'), alert.get('direction'),
            (alert.get('policy') or {}).get('id') if isinstance(alert.get('policy'), dict) else alert.get('policy'),
            1 if alert.get('test') else 0, alert['generated_at'], alert.get('expires_at'),
            json.dumps(alert, ensure_ascii=False, default=str), status))
        return cur.rowcount == 1

    def _queue_one(self, alert, devices, force=False):
        """Journals the alert once and creates one delivery per device. Returns the number of deliveries (0 if already known)."""
        if not self._insert(alert, 'pendiente' if devices else 'sin teléfono'):
            return 0
        return self._deliveries(alert, devices, force)

    def _deliveries(self, alert, devices, force=False):
        count = 0
        for device in devices:
            if device.get('revoked_at') and not force:
                continue
            self.db.execute('INSERT OR IGNORE INTO deliveries VALUES(?,?,?,?,?,?,?,?,?)',
                            (alert['id'], device['id'], 'pendiente', 0, self.clock().isoformat(), None, None, None, None))
            count += 1
        self.wake.set()
        return count

    def _emit(self, alert):
        """Normal alert from the bot: test-source alerts are journaled but never pushed."""
        if alert.get('test'):
            alert['test_note'] = 'Datos de prueba (fuente no real): registrada, no se envía al teléfono.'
            return self._insert(alert, 'prueba (no enviada)')
        devices = self._active_devices()
        inserted = self._insert(alert, 'pendiente' if devices else 'sin teléfono')
        if inserted:
            self._deliveries(alert, devices)
        return inserted

    # ---- called from MexcService.tick (under its lock): local work only, never network ------------------
    def observe(self, service, now, dry):
        with self.lock:
            self.last_observe = now
            test = not self.real_source(service)
            enabled = bool(self.settings.get('enabled'))
            for market in MARKETS:
                engine = service.engines.get(market)
                if engine is None:
                    continue
                self._book(service, market, engine, now, test, enabled and self.settings.get('simulated')
                           and self.settings['markets'].get(market, True))
            if enabled and self.settings.get('opportunities'):
                for market, items in (dry or {}).items():
                    if not self.settings['markets'].get(market, True):
                        continue
                    self._opportunities(service, market, items, now, test)
            self.wake.set()

    def _opportunities(self, service, market, items, now, test):
        evaluation = dict(at=now.isoformat(), signals=0, sent=0, blocked=[], suppressed=0, stale=0)
        risk = service.config.get(market)
        for item in items:
            evaluation['signals'] += 1
            if item.get('blocked'):
                evaluation['blocked'].append(dict(symbol=item['symbol'], direction=item['direction'], reason=item['blocked'][:300]))
                continue
            quote_at = item.get('quote_at')
            if quote_at is None or (now - quote_at).total_seconds() > 15:
                evaluation['stale'] += 1                      # never announce an entry on old data
                continue
            alert = signals.opportunity(service, item, now, test)
            if _dt(alert['expires_at']) <= now:
                evaluation['stale'] += 1
                continue
            window = timedelta(minutes=int(risk.max_hold_minutes)) if risk else timedelta(minutes=15)
            recent = self.db.execute('SELECT 1 FROM alerts WHERE kind=? AND market=? AND symbol=? AND direction=? AND policy=? '
                                     'AND created_at>? LIMIT 1', ('opportunity', market, item['symbol'], item['direction'],
                                                                   alert['policy']['id'], (now - window).isoformat())).fetchone()
            if recent:
                evaluation['suppressed'] += 1                 # same idea already announced inside its holding time
                continue
            if self._emit(alert):
                evaluation['sent'] += 1
        self.last_evaluation[market] = evaluation

    def _book(self, service, market, engine, now, test, enabled):
        """Filled simulated intents and simulated liquidations after the durable watermarks."""
        db = engine.book.db
        key_f, key_e = f'fill_seq:{market}', f'event_seq:{market}'
        top_f = db.execute('SELECT COALESCE(MAX(venue_seq),0) FROM fills').fetchone()[0]
        top_e = db.execute('SELECT COALESCE(MAX(seq),0) FROM events').fetchone()[0]
        if self._meta(key_f) is None:                         # first run: history before installation is never announced
            installed = self._meta('installed_at')
            self._set_meta(key_f, db.execute('SELECT COALESCE(MAX(venue_seq),0) FROM fills WHERE at<=?', (installed,)).fetchone()[0])
            self._set_meta(key_e, db.execute('SELECT COALESCE(MAX(seq),0) FROM events WHERE at<=?', (installed,)).fetchone()[0])
        seen_f, seen_e = int(self._meta(key_f)), int(self._meta(key_e))
        if enabled:
            for (client_id,) in db.execute('SELECT DISTINCT client_id FROM fills WHERE venue_seq>?', (seen_f,)).fetchall():
                row = db.execute('SELECT request_id FROM intents WHERE client_id=?', (client_id,)).fetchone()
                if row:
                    self.db.execute('INSERT OR IGNORE INTO tracked VALUES(?,?,?)', (market, row[0], now.isoformat()))
            for seq, at, detail in db.execute("SELECT seq,at,detail FROM events WHERE seq>? AND kind='liquidation_simulated'", (seen_e,)).fetchall():
                self._emit(signals.liquidation_alert(service, market, engine, seq, at, json.loads(detail), now, test))
        self._set_meta(key_f, top_f)
        self._set_meta(key_e, top_e)
        for market_, request_id, first_seen in self.db.execute('SELECT market,request_id,first_seen FROM tracked WHERE market=?', (market,)).fetchall():
            intent = engine.book.intent(request_id)
            done = intent is None or intent['status'] in ('filled', 'canceled', 'rejected', 'not_received')
            if not done and now - _dt(first_seen) < timedelta(minutes=2):
                continue                                      # partial fill still working: announce once, when final
            if intent is not None:
                alert = signals.book_alert(service, market, engine, intent, now, test)
                if alert:
                    self._emit(alert)
            self.db.execute('DELETE FROM tracked WHERE market=? AND request_id=?', (market, request_id))

    # ---- delivery thread -----------------------------------------------------------------------------
    def _loop(self):
        while not self.stop_event.is_set():
            self.wake.wait(5)
            self.wake.clear()
            try:
                self.deliver()
            except Exception as error:      # noqa: BLE001 - shown in the dashboard, never raised
                self.errors = [f'Envío: {type(error).__name__}: {error}']

    def deliver(self, limit=20):
        """Sends due deliveries. Network calls happen WITHOUT holding the journal lock for long."""
        with self.lock:
            now = self.clock()
            due = self.db.execute("SELECT d.alert_id,d.device_id,d.attempts,a.payload,a.expires_at,a.kind FROM deliveries d "
                                  "JOIN alerts a ON a.id=d.alert_id WHERE d.status='pendiente' AND d.next_at<=? "
                                  "ORDER BY a.created_at LIMIT ?", (now.isoformat(), limit)).fetchall()
        for alert_id, device_id, attempts, payload, expires, kind in due:
            with self.lock:
                device = self._device(device_id)
                now = self.clock()
                if device is None or (device.get('revoked_at') and kind != 'revoked'):
                    self._mark(alert_id, device_id, 'revocado', attempts, None)
                    continue
                if expires and _dt(expires) <= now:
                    self._mark(alert_id, device_id, 'caducada (no enviada)', attempts, None)
                    continue
                sender = self._fcm()
                if sender is None:
                    self._mark(alert_id, device_id, 'pendiente', attempts, 'Falta la credencial del servidor FCM',
                               next_at=now + timedelta(minutes=1))
                    continue
                key = base64.b64decode(crypto.unprotect_text(device['key']))
                token = crypto.unprotect_text(device['token'])
                alert = json.loads(payload)
                alert['lockscreen_details'] = bool(self.settings.get('lockscreen_details'))
                plain = wire(alert)
                nonce, sealed = crypto.seal(key, plain, ('paper-alerts/v1|' + device_id).encode())
                data = dict(v='1', d=device_id, n=base64.b64encode(nonce).decode(), c=base64.b64encode(sealed).decode())
                ttl = (_dt(expires) - now).total_seconds() if expires else 86400
            try:
                name = sender.send(token, data, min(ttl, 86400 * 2), collapse=None)
            except fcm.SendError as error:
                with self.lock:
                    now = self.clock()
                    device['last_error'] = str(error)
                    if error.dead_token:
                        device['last_error'] = str(error) + ' · vuelve a vincular el teléfono'
                        self._save_json(self.devices_path, dict(devices=self.devices))
                        self._mark(alert_id, device_id, 'fallida', attempts + 1, str(error))
                    elif error.retry and attempts < 12:
                        wait = timedelta(seconds=min(300, 5 * 2 ** attempts))
                        self._mark(alert_id, device_id, 'pendiente', attempts + 1, str(error), next_at=now + wait)
                    else:
                        self._mark(alert_id, device_id, 'fallida', attempts + 1, str(error))
                continue
            with self.lock:
                now = self.clock()
                self.db.execute("UPDATE deliveries SET status='aceptada por FCM',attempts=?,sent_at=?,fcm_name=?,last_error=NULL "
                                "WHERE alert_id=? AND device_id=?", (attempts + 1, now.isoformat(), name, alert_id, device_id))
                device['last_ok_at'], device['last_error'] = now.isoformat(), None
                self._save_json(self.devices_path, dict(devices=self.devices))
                self.errors = []
        return len(due)

    def _mark(self, alert_id, device_id, status, attempts, error, next_at=None):
        self.db.execute('UPDATE deliveries SET status=?,attempts=?,last_error=?,next_at=? WHERE alert_id=? AND device_id=?',
                        (status, attempts, error, (next_at or self.clock()).isoformat(), alert_id, device_id))

    # ---- dashboard view ---------------------------------------------------------------------------------
    def state(self, limit=40):
        with self.lock:
            rows = self.db.execute('SELECT id,kind,market,symbol,direction,policy,test,created_at,expires_at,payload,status FROM alerts '
                                   'ORDER BY created_at DESC LIMIT ?', (limit,)).fetchall()
            recent = []
            for r in rows:
                payload = json.loads(r[9])
                deliveries = [dict(device=d[0], status=d[1], attempts=d[2], error=d[3], sent_at=d[4], acked_at=d[5]) for d in
                              self.db.execute('SELECT device_id,status,attempts,last_error,sent_at,acked_at FROM deliveries WHERE alert_id=?', (r[0],))]
                recent.append(dict(id=r[0], kind=r[1], market=r[2], symbol=r[3], direction=r[4], policy=r[5], test=bool(r[6]),
                                   created_at=r[7], expires_at=r[8], status=r[10], action_text=payload.get('action_text'),
                                   title=payload.get('title'), instrument=payload.get('instrument'), deliveries=deliveries))
            client = self.firebase_client()
            pairing = None
            if self.pairing and self.clock() - self.pairing['opened_at'] <= PAIR_WINDOW:
                pairing = dict(code=self.pairing['code'], expires_at=(self.pairing['opened_at'] + PAIR_WINDOW).isoformat())
            account = self._account()
            return dict(
                settings=self.settings, pairing=pairing, errors=self.errors,
                firebase=dict(client=bool(client), project_id=client and client['project_id'],
                              server_credential=account is not None, client_email=account and account['client_email'],
                              account_project=account and account['project_id']),
                devices=[{k: d.get(k) for k in ('id', 'name', 'model', 'app_version', 'paired_at', 'revoked_at', 'last_ok_at',
                                                'last_error', 'last_ack_at', 'project_id')} for d in self.devices],
                recent=recent, last_observe=self.last_observe and self.last_observe.isoformat(), evaluation=self.last_evaluation,
                notes=['Las oportunidades son decisiones del bot evaluadas sin ejecutar órdenes; no implican que hayas operado.',
                       'No hay seguimiento de operaciones manuales: las salidas avisadas son solo de posiciones simuladas.',
                       '«Aceptada por FCM» no es entrega: la entrega real la confirma la app (por USB) o tú en el teléfono.'])
