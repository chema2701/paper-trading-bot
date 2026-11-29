"""Phone alerts of the MEXC simulation: signals from the real decision path, expiry, duplicates, restarts,
FCM errors and reconnection, encryption, pairing/revocation and isolation from the simulation.

Market data: the clock-driven synthetic MEXC of test_mexc_auto (saved real exchange rules). FCM and Google
OAuth are replaced by a recording fake transport: nothing here reaches the network or a phone.
"""
import base64
import hashlib
import hmac
import json
import random
import unittest
from datetime import timedelta
from decimal import Decimal
from pathlib import Path

from alerts import crypto, fcm
from alerts.service import AlertService, wire
from mexc import policy
from test_mexc_auto import AUTO, AutoBase

D = Decimal
OBSERVE = dict(AUTO, auto_start_on_connect=False)


# ---- a throwaway RSA key (pure Python) for the service-account JWT ---------------------------------------
def _prime(bits, rnd):
    while True:
        n = rnd.getrandbits(bits) | (1 << bits - 1) | 1
        if all(pow(a, n - 1, n) == 1 for a in (2, 3, 5, 7, 11, 13, 17, 19, 23, 29, 31, 37)):
            return n


def _der_int(v):
    b = v.to_bytes((v.bit_length() + 8) // 8, 'big')
    return b'\x02' + _der_len(len(b)) + b


def _der_len(n):
    return bytes([n]) if n < 128 else bytes([0x80 | ((n.bit_length() + 7) // 8)]) + n.to_bytes((n.bit_length() + 7) // 8, 'big')


def test_key():
    rnd = random.Random(7)
    e = 65537
    while True:
        p, q = _prime(512, rnd), _prime(512, rnd)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            break
    n, d = p * q, pow(e, -1, phi)
    body = b''.join(_der_int(x) for x in (0, n, e, d, p, q, d % (p - 1), d % (q - 1), pow(q, -1, p)))
    der = b'\x30' + _der_len(len(body)) + body
    pem = '-----BEGIN RSA PRIVATE KEY-----\n' + base64.encodebytes(der).decode() + '-----END RSA PRIVATE KEY-----\n'
    return pem, n, e


PEM, N, E = test_key()
ACCOUNT = dict(type='service_account', project_id='paper-alertas-test', private_key=PEM, client_email='bot@paper-alertas-test.iam.gserviceaccount.com',
               private_key_id='k1', token_uri='https://oauth2.googleapis.com/token')
CLIENT = dict(project_info=dict(project_id='paper-alertas-test', project_number='1234567890'),
              client=[dict(client_info=dict(mobilesdk_app_id='1:1234567890:android:abc', android_client_info=dict(package_name='mx.paper.alertas')),
                           api_key=[dict(current_key='AIzaTEST')])])


class FakeFcm:
    """Records sends; `mode` switches between ok / network down / 503 / UNREGISTERED."""

    def __init__(self):
        self.mode, self.sent, self.tokens = 'ok', [], 0

    def __call__(self, request, timeout):
        if self.mode == 'down':
            raise OSError('sin red (simulada)')
        if 'oauth2' in request.full_url:
            self.tokens += 1
            return 200, json.dumps(dict(access_token='ya29.test', expires_in=3600)).encode()
        if self.mode == '503':
            return 503, json.dumps(dict(error=dict(status='UNAVAILABLE'))).encode()
        if self.mode == 'unregistered':
            return 404, json.dumps(dict(error=dict(status='NOT_FOUND', details=[dict(errorCode='UNREGISTERED')]))).encode()
        self.sent.append(json.loads(request.data)['message'])
        return 200, json.dumps(dict(name=f'projects/x/messages/{len(self.sent)}')).encode()


class Phone:
    """What the Android app does: pair through the tunnel routes and decrypt pushes."""

    def __init__(self, alerts):
        self.alerts = alerts

    def pair(self, code):
        start = self.alerts.pair_start(dict(code=code, name='Samsung de prueba', model='SM-TEST', app_version='1.0'))
        self.key, self.device_id = base64.b64decode(start['key']), start['device_id']
        self.token = 'fcm-token-' + 'x' * 40
        mac = hmac.new(self.key, (start['pair_id'] + '|' + self.token).encode(), hashlib.sha256).hexdigest()
        self.alerts.pair_finish(dict(pair_id=start['pair_id'], token=self.token, mac=mac))
        return start

    def read(self, message):
        data = message['data']
        return json.loads(crypto.open_sealed(self.key, base64.b64decode(data['n']), base64.b64decode(data['c']),
                                             ('paper-alerts/v1|' + data['d']).encode()))


class AlertBase(AutoBase):
    config = OBSERVE

    def setUp(self):
        super().setUp()
        self.fcm = FakeFcm()

    def alerts(self):
        a = AlertService(self.root / 'runtime' / 'alerts', clock=self.clock, transport=self.fcm, sender_thread=False)
        self.addCleanup(a.close)
        return a

    def ready(self, service=None, pair=True):
        a = self.alerts()
        a.update_settings(dict(enabled=True, relevance=dict(selective=False)))
        a.save_firebase_client(json.dumps(CLIENT))
        a.save_account(json.dumps(ACCOUNT))
        phone = None
        if pair:
            phone = Phone(a)
            phone.pair(a.open_pairing()['code'])
            a.deliver()
            self.fcm.sent.clear()
        s = service or self.service()
        s.alerts = a
        s.observing = True
        return s, a, phone

    def kinds(self, a, kind=None):
        rows = a.db.execute('SELECT id,kind,status,payload FROM alerts ORDER BY created_at').fetchall()
        return [dict(id=r[0], kind=r[1], status=r[2], payload=json.loads(r[3])) for r in rows if kind is None or r[1] == kind]


class CryptoTests(unittest.TestCase):
    def test_aes_gcm_known_vectors_and_tamper(self):
        k, n = bytes(32), bytes(12)
        self.assertEqual(crypto.seal(k, bytes(16), b'', n)[1].hex(),
                         'cea7403d4d606b6e074ec5d3baf39d18d0d1c8a799996bf0265b98b5d48ab919')   # GCM spec, test case 14
        self.assertEqual(crypto.seal(k, b'', b'', n)[1].hex(), '530f8afbc74536b9a963b4f1c4cb738b')   # test case 13
        nonce, sealed = crypto.seal(b'k' * 32, 'señal'.encode(), b'aad')
        self.assertEqual(crypto.open_sealed(b'k' * 32, nonce, sealed, b'aad').decode(), 'señal')
        with self.assertRaises(crypto.CryptoError):
            crypto.open_sealed(b'k' * 32, nonce, sealed, b'otro')
        with self.assertRaises(crypto.CryptoError):
            crypto.open_sealed(b'k' * 32, nonce, sealed[:-1] + bytes([sealed[-1] ^ 1]), b'aad')

    def test_rs256_signature_verifies_with_public_key(self):
        token = crypto.jwt(PEM, dict(iss='a', aud='b'))
        head, claims, sig = token.split('.')
        s = int.from_bytes(base64.urlsafe_b64decode(sig + '=' * (-len(sig) % 4)), 'big')
        em = pow(s, E, N).to_bytes((N.bit_length() + 7) // 8, 'big')
        self.assertTrue(em.startswith(b'\x00\x01\xff'))
        self.assertTrue(em.endswith(hashlib.sha256(f'{head}.{claims}'.encode()).digest()))

    def test_dpapi_round_trip(self):
        self.assertEqual(crypto.unprotect_text(crypto.protect_text('secreto')), 'secreto')

    def test_service_account_validation(self):
        with self.assertRaises(ValueError):
            fcm.validate_account(dict(type='authorized_user'))
        with self.assertRaises(ValueError):
            fcm.validate_account(dict(ACCOUNT, token_uri='https://evil.example/token'))
        self.assertEqual(fcm.validate_account(ACCOUNT)['project_id'], 'paper-alertas-test')


class SignalTests(AlertBase):
    def test_opportunity_during_observation_uses_bot_decision_and_writes_nothing(self):
        s, a, phone = self.ready()
        self.tick(s)
        for market in ('spot', 'futures'):
            engine = s.engines[market]
            self.assertFalse(engine.session or engine.entries)
            self.assertEqual(engine.book.intents(), [], 'Dry evaluation never prepares an order')
            kinds = {r[0] for r in engine.book.db.execute('SELECT kind FROM events')}
            self.assertFalse(kinds & {'entry_decision', 'order_prepared'})
            self.assertEqual(s.decisions[market], {}, 'The dashboard decisions are not touched by alerts')
        opps = self.kinds(a, 'opportunity')
        self.assertEqual({o['payload']['symbol'] for o in opps}, {'ETHUSDT', 'BTC_USDT'})
        spot = next(o['payload'] for o in opps if o['payload']['market'] == 'spot')
        bars = s.collector.bars('spot', 'ETHUSDT')
        direction, reasons, bar = policy.entry(bars, s.engines['spot'].quotes['ETHUSDT'], self.clock(), False, None)
        self.assertEqual((spot['direction'], spot['reasons']), (direction, reasons))
        self.assertEqual(spot['action'], 'buy')
        self.assertEqual(spot['price'], str(s.engines['spot'].quotes['ETHUSDT']['ask'].normalize()))
        self.assertLessEqual(D(spot['notional_usdt']), D('10'))
        self.assertIsNone(spot['leverage'])
        self.assertTrue(spot['stop'] and spot['take'] and spot['time_exit_minutes'] == 60)
        self.assertFalse(spot['policy']['validated'])
        self.assertFalse(spot['manual_tracking'])
        self.assertIn('no sigue operaciones manuales', spot['manual_note'])
        self.assertIsNone(spot['probabilities'], 'Rules produce no probabilities: none are invented')
        self.assertLess(self.clock().isoformat(), spot['expires_at'])
        fut = next(o['payload'] for o in opps if o['payload']['market'] == 'futures')
        self.assertIn(fut['action'], ('open_long', 'open_short'))
        self.assertEqual(fut['leverage'], 3)
        self.assertEqual(D(fut['margin_usdt']), (D(fut['notional_usdt']) / 3).quantize(D('0.0001')))
        self.assertIn('no la exposición', fut['exposure_note'])
        a.deliver()
        self.assertEqual(len(self.fcm.sent), 2)
        message = self.fcm.sent[0]
        self.assertEqual(set(message['data']), {'v', 'd', 'n', 'c'}, 'FCM only carries ciphertext')
        self.assertNotIn('ETHUSDT', json.dumps(message))
        self.assertEqual(message['android']['priority'], 'HIGH')
        self.assertLessEqual(int(message['android']['ttl'][:-1]), 240, 'TTL ends at the signal expiry')
        self.assertIn(phone.read(message)['kind'], ('opportunity',))

    def test_no_repeats_each_cycle_nor_after_restart(self):
        s, a, _ = self.ready()
        for _ in range(4):
            self.tick(s, 60)
        self.assertEqual(len(self.kinds(a, 'opportunity')), 2)
        self.assertGreater(a.last_evaluation['spot']['suppressed'], 0)
        s.close()
        a.close()
        s2, a2, _ = self.ready(pair=False)
        self.tick(s2, 60)
        self.assertEqual(len(self.kinds(a2, 'opportunity')), 2, 'Restart does not repeat the same signals')
        self.clock.advance(61 * 60)
        self.tick(s2, 10)
        self.assertEqual(len(self.kinds(a2, 'opportunity')), 4, 'After its holding time the idea may be announced again')

    def test_expired_signal_is_never_sent(self):
        s, a, _ = self.ready()
        self.fcm.mode = 'down'
        self.tick(s)
        a.deliver()
        self.fcm.mode = 'ok'
        self.clock.advance(400)
        a.deliver()
        statuses = {r[0] for r in a.db.execute("SELECT d.status FROM deliveries d JOIN alerts x ON x.id=d.alert_id WHERE x.kind='opportunity'")}
        self.assertEqual(statuses, {'caducada (no enviada)'})
        self.assertEqual(self.fcm.sent, [])

    def test_stale_data_never_produces_a_buy(self):
        s, a, _ = self.ready()
        self.tick(s)
        before = len(self.kinds(a))
        engine = s.engines['spot']
        quotes = dict(engine.quotes)
        s.engines['futures'].last_update = engine.last_update = self.clock() - timedelta(seconds=30)
        a.settings['opportunities'] = True
        dry = {'spot': s._dry_signals('spot', engine, quotes, self.clock())}
        self.assertTrue(all(i['blocked'] for i in dry['spot']), 'Engine blockers (data age) apply as for a real entry')
        a.observe(s, self.clock(), dry)
        self.assertEqual(len(self.kinds(a)), before)

    def test_risk_limits_block_signals_like_real_entries(self):
        self.write(dict(OBSERVE, max_open_positions=1))
        s, a, _ = self.ready()
        s.tick()
        s.engines['futures'].start()
        s.engines['futures'].submit('manual-test-0000001', dict(symbol='BTC_USDT', side=1, type=5, vol='1', leverage=3,
                                                                  stop_loss_price=str((s.engines['futures'].quotes['BTC_USDT']['bid'] * D('0.97')).quantize(D('0.1')))),
                                    origin='manual')
        s.engines['futures'].stop()
        self.tick(s, 60)
        last = a.last_evaluation['spot']
        self.assertTrue(any('Límite global' in b['reason'] for b in last['blocked']), last)

    def test_test_source_is_journaled_but_not_pushed(self):
        s, a, _ = self.ready()
        s.source = 'Respuestas reales guardadas (fixture), sin red'
        self.tick(s)
        opps = self.kinds(a, 'opportunity')
        self.assertTrue(opps and all(o['payload']['test'] and o['status'] == 'prueba (no enviada)' for o in opps))
        self.assertEqual(a.db.execute("SELECT COUNT(*) FROM deliveries d JOIN alerts x ON x.id=d.alert_id WHERE x.kind='opportunity'").fetchone()[0], 0)

    def test_disabled_alerts_evaluate_nothing(self):
        s, a, _ = self.ready()
        a.update_settings(dict(enabled=False))
        self.tick(s)
        self.assertEqual(self.kinds(a, 'opportunity'), [])


class SimulatedBookTests(AlertBase):
    config = dict(AUTO, max_hold_minutes=3)

    def test_entry_and_exit_of_simulated_positions(self):
        s, a, phone = self.ready()
        self.tick(s)                      # auto start: entries filled
        self.assertEqual(self.kinds(a, 'opportunity'), [], 'With entries enabled the bot executes; no opportunity duplicates')
        entries = self.kinds(a, 'sim_entry')
        self.assertEqual(len(entries), 2)
        e = next(x['payload'] for x in entries if x['payload']['market'] == 'spot')
        order = s.engines['spot'].book.intents()[0]
        self.assertEqual(e['request_id'], order['request_id'])
        self.assertEqual((e['stop'], e['take']), (order['payload']['stop_price'], order['payload']['take_price']))
        self.assertIn('SIMULADA', e['status_text'])
        self.assertTrue(e['time_exit_at'])
        for _ in range(4):
            self.tick(s, 60)
        exits = self.kinds(a, 'sim_exit')
        self.assertEqual(len(exits), 2)
        x = next(i['payload'] for i in exits if i['payload']['market'] == 'futures')
        self.assertEqual(x['exit_reason'], 'time')
        self.assertTrue(x['action'] in ('close_long', 'close_short') and x['entry_price'] and x['realized_pnl_usdt'])
        self.assertIn('no implica que tú hayas comprado', x['status_text'])
        a.deliver()
        self.assertEqual({phone.read(m)['kind'] for m in self.fcm.sent}, {'sim_entry', 'sim_exit'})
        for _ in range(3):
            self.tick(s, 60)
        self.assertEqual(len(self.kinds(a, 'sim_exit')), 2, 'No repeated exits')

    def test_history_is_not_announced_on_first_run(self):
        s = self.service()
        self.tick(s)                      # positions opened BEFORE alerts exist
        s2, a, _ = self.ready(service=s)
        self.tick(s2, 10)
        self.assertEqual(self.kinds(a, 'sim_entry'), [])

    def test_alert_failure_never_stops_simulated_management(self):
        s, a, _ = self.ready()

        def broken(*args, **kwargs):
            raise RuntimeError('fallo simulado del sistema de notificaciones')
        a.observe = broken
        self.tick(s)
        for _ in range(4):
            self.tick(s, 60)
        exits = [o for m in ('spot', 'futures') for o in s.engines[m].book.intents(limit=50) if o['origin'] == 'auto_exit']
        self.assertEqual(len(exits), 2, 'Positions are still managed and closed')
        self.assertTrue(s.alert_errors and 'fallo simulado' in s.alert_errors[0])


class DeliveryTests(AlertBase):
    def test_network_down_retries_then_reconnects(self):
        s, a, phone = self.ready()
        self.fcm.mode = 'down'
        self.tick(s)
        a.deliver()
        rows = a.db.execute("SELECT status,attempts,last_error FROM deliveries WHERE status='pendiente'").fetchall()
        self.assertTrue(rows and all(r[1] == 1 and 'Sin conexión' in r[2] for r in rows))
        self.fcm.mode = 'ok'
        a.deliver()
        self.assertEqual(self.fcm.sent, [], 'Backoff respected')
        self.clock.advance(6)
        a.deliver()
        self.assertEqual(len(self.fcm.sent), 2)
        self.assertEqual({r[0] for r in a.db.execute('SELECT status FROM deliveries')}, {'aceptada por FCM'})

    def test_server_error_backoff_and_dead_token(self):
        s, a, phone = self.ready()
        self.fcm.mode = '503'
        a.send_test()
        a.deliver()
        self.assertEqual(a.db.execute("SELECT status FROM deliveries WHERE alert_id LIKE 'test-%'").fetchone()[0], 'pendiente')
        self.fcm.mode = 'unregistered'
        self.clock.advance(10)
        a.deliver()
        self.assertEqual(a.db.execute("SELECT status FROM deliveries WHERE alert_id LIKE 'test-%'").fetchone()[0], 'fallida')
        self.assertIn('vuelve a vincular', a.state()['devices'][0]['last_error'])

    def test_missing_credential_keeps_alerts_pending(self):
        s, a, _ = self.ready()
        a.delete_account()
        self.tick(s)
        a.deliver()
        rows = a.db.execute("SELECT d.status,d.last_error FROM deliveries d JOIN alerts x ON x.id=d.alert_id WHERE x.kind='opportunity'").fetchall()
        self.assertTrue(rows and all(r[0] == 'pendiente' and 'credencial' in r[1] for r in rows))

    def test_wire_payload_fits_fcm_limit(self):
        long = dict(id='x', kind='opportunity', reasons=['ñ' * 3000], disclaimer='d' * 200, manual_note='m' * 200)
        self.assertLessEqual(len(wire(long)), 2700)
        sealed = crypto.seal(b'k' * 32, wire(long), b'a')[1]
        self.assertLess(len(base64.b64encode(sealed)) + 200, 4096)


class PairingTests(AlertBase):
    def test_pairing_code_attempts_revocation_and_ack(self):
        a = self.alerts()
        with self.assertRaises(ValueError):
            a.open_pairing()                       # needs the Firebase app config first
        a.save_firebase_client(json.dumps(CLIENT))
        a.save_account(json.dumps(ACCOUNT))
        with self.assertRaises(ValueError):
            a.pair_start(dict(code='000000'))     # no window open
        code = a.open_pairing()['code']
        with self.assertRaises(ValueError):
            a.pair_start(dict(code='999999' if code != '999999' else '000000'))
        phone = Phone(a)
        start = phone.pair(code)
        self.assertEqual(start['firebase']['project_id'], 'paper-alertas-test')
        self.assertIsNone(a.pairing, 'The window closes after one phone')
        raw = (self.root / 'runtime' / 'alerts' / 'devices.json').read_text(encoding='utf-8')
        self.assertNotIn(phone.token, raw, 'Token stored encrypted')
        self.assertNotIn(base64.b64encode(phone.key).decode(), raw, 'Key stored encrypted')
        a.deliver()
        self.assertEqual(phone.read(self.fcm.sent[-1])['kind'], 'pairing')
        ids = ['pair-' + phone.device_id]
        mac = hmac.new(phone.key, '|'.join([phone.device_id] + ids).encode(), hashlib.sha256).hexdigest()
        with self.assertRaises(ValueError):
            a.ack(dict(device_id=phone.device_id, ids=ids, mac='0' * 64))
        a.ack(dict(device_id=phone.device_id, ids=ids, mac=mac))
        self.assertTrue(a.db.execute('SELECT acked_at FROM deliveries WHERE alert_id=?', (ids[0],)).fetchone()[0])
        a.revoke(phone.device_id)
        a.deliver()
        self.assertEqual(phone.read(self.fcm.sent[-1])['kind'], 'revoked')
        count = len(self.fcm.sent)
        with self.assertRaises(ValueError):
            a.send_test()
        a.deliver()
        self.assertEqual(len(self.fcm.sent), count, 'A revoked phone receives nothing else')

    def test_too_many_wrong_codes_close_the_window(self):
        a = self.alerts()
        a.save_firebase_client(json.dumps(CLIENT))
        code = a.open_pairing()['code']
        wrong = '000000' if code != '000000' else '111111'
        for _ in range(5):
            with self.assertRaises(ValueError):
                a.pair_start(dict(code=wrong))
        with self.assertRaises(ValueError):
            a.pair_start(dict(code=code))

    def test_project_mismatch_rejected(self):
        a = self.alerts()
        a.save_firebase_client(json.dumps(CLIENT))
        with self.assertRaises(ValueError):
            a.save_account(json.dumps(dict(ACCOUNT, project_id='otro')))


class HTTPTests(unittest.TestCase):
    """Routes on the real local server: dashboard controls need session+CSRF+origin; phone routes refuse browsers."""

    import test_integrated_http as _http
    setUp_base, cleanup, request, login = _http.HTTPTests.setUp, _http.HTTPTests.cleanup, _http.HTTPTests.request, _http.HTTPTests.login

    def setUp(self):
        self.setUp_base()
        from datetime import datetime, timezone
        self.now = datetime(2026, 11, 26, 15, 0, tzinfo=timezone.utc)
        self.fcm = FakeFcm()
        self.alerts = AlertService(Path(self.temp.name) / 'alerts', clock=lambda: self.now, transport=self.fcm, sender_thread=False)
        self.addCleanup(self.alerts.close)
        self.server.alerts = self.alerts

    def phone(self, path, body, origin=None):
        import http.client
        c = http.client.HTTPConnection('127.0.0.1', self.server.server_port, timeout=10)
        headers = {'Content-Type': 'application/json'}
        if origin:
            headers['Origin'] = origin
        c.request('POST', path, body=json.dumps(body), headers=headers)
        r = c.getresponse()
        data = json.loads(r.read())
        c.close()
        return r.status, data

    def control(self, body, headers=None):
        return self.request('/api/alerts/control', 'POST', body, headers)

    def test_dashboard_controls_require_session_csrf_and_origin(self):
        self.assertEqual(self.request('/api/alerts/state')[0], 401)
        self.assertEqual(self.control(dict(action='test'))[0], 401)
        self.login()
        self.assertEqual(self.control(dict(action='settings', settings=dict(enabled=True)), {'X-CSRF-Token': ''})[0], 403)
        self.assertEqual(self.control(dict(action='settings', settings=dict(enabled=True)), {'Origin': 'https://evil.example'})[0], 403)
        self.assertFalse(self.alerts.settings['enabled'])
        status, body, _ = self.control(dict(action='settings', settings=dict(enabled=True)))
        self.assertEqual((status, body['state']['settings']['enabled']), (200, True))
        self.assertEqual(self.control(dict(action='firebase_client', json=json.dumps(CLIENT)))[0], 200)
        status, body, _ = self.control(dict(action='server_credential', json=json.dumps(ACCOUNT)))
        self.assertEqual(status, 200)
        self.assertNotIn('PRIVATE KEY', json.dumps(body), 'The server secret is never echoed')
        status, state, _ = self.request('/api/alerts/state')
        self.assertTrue(state['firebase']['server_credential'])
        self.assertNotIn('PRIVATE KEY', json.dumps(state))

    def test_phone_routes_refuse_browsers_and_need_the_code(self):
        self.alerts.save_firebase_client(json.dumps(CLIENT))
        code = self.alerts.open_pairing()['code']
        status, body = self.phone('/api/mobile/pair/start', dict(code=code), origin=self.server.origin)
        self.assertEqual(status, 403, 'A web page (Origin header) cannot drive pairing')
        status, body = self.phone('/api/mobile/pair/start', dict(code='x'))
        self.assertEqual(status, 409)
        status, body = self.phone('/api/mobile/pair/start', dict(code=code, name='Samsung'))
        self.assertEqual(status, 200, body)
        key = base64.b64decode(body['key'])
        token = 'tok-' + 'y' * 40
        mac = hmac.new(key, (body['pair_id'] + '|' + token).encode(), hashlib.sha256).hexdigest()
        status, done = self.phone('/api/mobile/pair/finish', dict(pair_id=body['pair_id'], token=token, mac=mac))
        self.assertEqual(status, 200, done)
        new = 'tok-' + 'z' * 40
        status, _ = self.phone('/api/mobile/token', dict(device_id=done['device_id'], token=new, mac='0' * 64))
        self.assertEqual(status, 409)
        mac = hmac.new(key, f"{done['device_id']}|{new}".encode(), hashlib.sha256).hexdigest()
        status, _ = self.phone('/api/mobile/token', dict(device_id=done['device_id'], token=new, mac=mac))
        self.assertEqual(status, 200)
        self.assertEqual(crypto.unprotect_text(self.alerts.devices[0]['token']), new)


if __name__ == '__main__':
    unittest.main()
