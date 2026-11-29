"""Selective phone notifications and the remote read-only dashboard.

- relevance from crafted real-shaped 1-min bars (highlighted move, crash/rebound to avoid, wide spread, low volume, missing data)
- cooldown, global hourly limit, ranking, persistence across restarts, expiry, risk notices, routine simulated operations
- the filter never changes the engine (same orders with and without it)
- FCM size with chart + relevance, essential fields preserved, compatibility with old alerts
- remote dashboard: custom token, encrypted snapshot in Firestore (fake Google), revocation, loss/recovery of connection
Nothing here reaches the network or a phone.
"""
import base64
import json
import random
import unittest
import zlib
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import patch

from alerts import crypto, quality, remote as remote_mod
from alerts.service import WIRE_LIMIT, wire
from test_phone_alerts import AlertBase, Phone

D = Decimal
NOW = datetime(2026, 11, 26, 18, 0, 5, tzinfo=timezone.utc)


def bars(moves, base=100.0, noise=0.0005, seed=3, volume=lambda i: 100.0, end=NOW):
    """Closed 1-min bars ending at `end`: random noise plus explicit per-minute drifts (list of (count, pct_per_minute))."""
    rnd = random.Random(seed)
    steps = []
    for count, drift in moves:
        steps += [drift] * count
    last_open = int(end.timestamp() // 60) * 60 - 60
    first = last_open - (len(steps) - 1) * 60
    price, out = base, []
    for i, drift in enumerate(steps):
        o = price
        price = price * (1 + drift / 100 + rnd.gauss(0, noise))
        out.append(dict(open_time=(first + i * 60) * 1000, open=o, high=max(o, price), low=min(o, price), close=round(price, 6),
                        volume=volume(i)))
    return out


def fake_service(rows, bid=None, ask=None, vol24=5_000_000, fee='0.0005'):
    last = D(str(rows[-1]['close']))
    bid = bid if bid is not None else last * D('0.99999')
    ask = ask if ask is not None else last * D('1.00001')
    engine = SimpleNamespace(rules={'X_USDT': SimpleNamespace(taker_fee=D(fee))}, quotes={'X_USDT': dict(bid=bid, ask=ask)})
    return SimpleNamespace(collector=SimpleNamespace(bars=lambda m, s, *a: rows), engines={'futures': engine},
                           universe=SimpleNamespace(entries={'futures': {'X_USDT': dict(volume24=vol24)}})), last


def alert_for(last, direction='long', stop_pct=D('0.02'), take_pct=D('0.04')):
    sign = 1 if direction == 'long' else -1
    return dict(market='futures', symbol='X_USDT', direction=direction, action='open_long' if sign > 0 else 'open_short',
                price=str(last), stop=str(last * (1 - sign * stop_pct)), take=str(last * (1 + sign * take_pct)), quantity='0.3',
                policy=dict(id='mexc-rules-v1'), reasons=['Tendencia alcista confirmada'])


CFG = quality.settings()


class RelevanceTests(unittest.TestCase):
    def test_highlighted_move_with_volume_is_selected(self):
        rows = bars([(60, 0.0), (15, 0.08)], volume=lambda i: 100 if i < 60 else 250)
        svc, last = fake_service(rows)
        r = quality.evaluate(svc, alert_for(last), NOW, CFG)
        self.assertEqual(r['category'], 'destacada', r['reasons'])
        self.assertTrue(r['passed'])
        self.assertGreater(r['move_15m_pct'], 0.9)
        self.assertGreaterEqual(r['move_sigma'], CFG['min_move_sigma'])
        self.assertGreater(r['volume_ratio'], 2)
        self.assertGreater(D(r['target_net_usdt']), 0)
        self.assertGreater(D(r['stop_risk_usdt']), 0)
        self.assertGreaterEqual(r['net_rr'], CFG['min_net_rr'])
        self.assertTrue(0 < r['score'] <= 100)
        self.assertIn('no es probabilidad', r['note'])
        self.assertFalse(r['model']['available'], 'Rules produce no probabilities: none shown')
        self.assertIn('No calculable', r['model']['expectation'])
        ids = {c['id'] for c in r['checks']}
        self.assertTrue({'data', 'move', 'sigma', 'extreme', 'shock', 'volume', 'liquidity', 'spread', 'rr', 'strategy'} <= ids)

    def test_crash_is_not_a_buy_opportunity(self):
        # NVIDIA-like: sharp fall, then a short rebound. A long signal there is classified "conviene evitar".
        rows = bars([(45, 0.0), (15, -0.4), (15, 0.06)], volume=lambda i: 100 if i < 45 else 400)
        svc, last = fake_service(rows)
        r = quality.evaluate(svc, alert_for(last, 'long'), NOW, CFG)
        self.assertEqual(r['category'], 'evitar', r)
        self.assertFalse(r['passed'])
        self.assertTrue(any('desplome' in x for x in r['reasons']), r['reasons'])
        rows = bars([(60, 0.0), (15, -0.3)], volume=lambda i: 100 if i < 60 else 400)
        svc, last = fake_service(rows)
        falling = quality.evaluate(svc, alert_for(last, 'long'), NOW, CFG)
        self.assertFalse(falling['passed'], 'A falling price never makes a long relevant')
        self.assertLess(falling['move_15m_pct'], 0)

    def test_extreme_move_wide_spread_and_low_volume(self):
        rows = bars([(60, 0.0), (15, 0.6)], noise=0.0002, volume=lambda i: 100 if i < 60 else 300)
        svc, last = fake_service(rows)
        self.assertEqual(quality.evaluate(svc, alert_for(last), NOW, CFG)['category'], 'evitar', 'Extreme move: risk of reversal')
        rows = bars([(60, 0.0), (15, 0.08)], volume=lambda i: 100 if i < 60 else 250)
        svc, last = fake_service(rows, bid=None, ask=None)
        svc.engines['futures'].quotes['X_USDT'] = dict(bid=last * D('0.999'), ask=last * D('1.001'))
        r = quality.evaluate(svc, alert_for(last), NOW, CFG)
        self.assertEqual(r['category'], 'evitar')
        self.assertTrue(any('demasiado caro' in x for x in r['reasons']))
        rows = bars([(60, 0.0), (15, 0.08)])
        svc, last = fake_service(rows)
        r = quality.evaluate(svc, alert_for(last), NOW, CFG)
        self.assertEqual(r['category'], 'normal', 'Constant volume: kept in the dashboard only')
        self.assertTrue(any('Volumen' in x for x in r['reasons']))

    def test_poor_reward_risk_and_missing_or_old_data(self):
        rows = bars([(60, 0.0), (15, 0.08)], volume=lambda i: 100 if i < 60 else 250)
        svc, last = fake_service(rows)
        r = quality.evaluate(svc, alert_for(last, take_pct=D('0.01')), NOW, CFG)
        self.assertFalse(r['passed'])
        self.assertTrue(any('relación insuficiente' in x for x in r['reasons']))
        svc, last = fake_service(rows[:40])
        self.assertEqual(quality.evaluate(svc, alert_for(last), NOW, CFG)['category'], 'sin datos')
        svc, last = fake_service(rows)
        r = quality.evaluate(svc, alert_for(last), NOW + timedelta(minutes=10), CFG)
        self.assertEqual(r['category'], 'sin datos')
        self.assertIn('atrasadas', r['reasons'][0])

    def test_model_probability_only_when_it_exists(self):
        a = dict(alert_for(D(100)), probabilities=dict(values=dict(long_net=0.61), thresholds=dict(long_net=0.58)))
        m = quality.model_info(a)
        self.assertTrue(m['available'])
        self.assertEqual((m['probability'], m['threshold']), (0.61, 0.58))
        self.assertIn('no la probabilidad de tocar el objetivo', m['expectation'])

    def test_settings_validation_and_explanations(self):
        with self.assertRaises(ValueError):
            quality.settings(dict(min_net_rr=0.1))
        with self.assertRaises(ValueError):
            quality.settings(dict(selective='yes'))
        with self.assertRaises(ValueError):
            quality.settings(dict(unknown=1))
        self.assertEqual(quality.settings(dict(max_signals_per_hour=3))['max_notifications_per_hour'], 3, 'First-draft key still accepted')
        rows = quality.describe_settings(quality.settings())
        self.assertEqual({r['key'] for r in rows}, set(quality.DEFAULTS))
        self.assertTrue(all(r['text'] for r in rows))

    def test_human_texts_are_natural_and_never_assertive(self):
        a = dict(alert_for(D(100)), kind='opportunity', symbol='BTC_USDT',
                 relevance=dict(move_15m_pct=0.82, move_sigma=2.4, volume_ratio=1.8))
        title, body = quality.headline(a)
        self.assertEqual(title, 'BTC: movimiento alcista destacado')
        self.assertIn('BTC (futuros) está mostrando un movimiento alcista destacado', body)
        self.assertIn('volumen 1.8 veces', body)
        self.assertIn('todavía no ha ejecutado nada', body)
        for bad in ('seguro', 'compra ahora', 'garantiz'):
            self.assertNotIn(bad, body.lower())

    def test_chart_uses_only_real_closed_bars(self):
        rows = bars([(75, 0.01)])
        c = quality.chart(rows, NOW)
        closes = {str(b['close']) for b in rows}
        self.assertTrue(c['snapshot'] and 2 <= len(c['points']) <= 24)
        self.assertTrue(all(p[1] in closes for p in c['points']), 'No invented points')
        self.assertIsNone(quality.chart(rows[:1], NOW))


PASS = dict(passed=True, category='destacada', score=50, reasons=[], checks=[], selected_because=['prueba'])


class SelectionServiceTests(AlertBase):
    def ready_selective(self, **relevance):
        s, a, phone = self.ready()
        a.update_settings(dict(relevance=dict(dict(selective=True), **relevance)))
        return s, a, phone

    def delivered(self, a, kind=None):
        return [r[0] for r in a.db.execute('SELECT DISTINCT d.alert_id FROM deliveries d JOIN alerts x ON x.id=d.alert_id '
                                           'WHERE (? IS NULL OR x.kind=?)', (kind, kind))]

    def test_default_selective_mode_keeps_routine_out_of_the_phone(self):
        s, a, _ = self.ready_selective()
        self.tick(s)
        self.assertEqual(self.delivered(a, 'opportunity'), [], 'Synthetic straight trend is not a highlighted move')
        self.assertTrue(a.evaluations, 'Reasons of selection/discard are kept for the dashboard')
        e = a.evaluations[0]
        self.assertIn(e['decision'], ('solo dashboard', 'conviene evitar'))
        self.assertTrue(e['reasons'])
        st = a.state()
        self.assertEqual({r['key'] for r in st['relevance']['explained']}, set(quality.DEFAULTS))
        self.assertIn('no parámetros validados', st['relevance']['note'])

    def test_cooldown_global_limit_ranking_and_restart(self):
        s, a, _ = self.ready_selective(max_notifications_per_hour=1, cooldown_minutes=90)
        scores = iter([dict(PASS, score=20), dict(PASS, score=80)] * 50)
        with patch('alerts.quality.evaluate', side_effect=lambda *x, **k: dict(next(scores))):
            self.tick(s)
            opps = self.kinds(a, 'opportunity')
            self.assertEqual(len(opps), 2)
            sent = [o for o in opps if o['payload']['notify']['sent']]
            self.assertEqual(len(sent), 1, 'Global hourly limit')
            self.assertEqual(sent[0]['payload']['relevance']['score'], 80, 'Most relevant first')
            capped = next(o for o in opps if not o['payload']['notify']['sent'])
            self.assertTrue(capped['status'].startswith('solo dashboard: límite global'))
            for _ in range(3):
                self.tick(s, 60)
            self.assertEqual(len(self.kinds(a, 'opportunity')), 2, 'No repetition between cycles')
            s.close()
            a.close()
            s2, a2, _ = self.ready(pair=False)
            a2.update_settings(dict(relevance=dict(selective=True, max_notifications_per_hour=1, cooldown_minutes=90)))
            self.tick(s2, 60)
            self.clock.advance(65 * 60)       # beyond the 60-min holding time, inside the 90-min cooldown
            self.tick(s2, 10)
            self.assertEqual(len(self.kinds(a2, 'opportunity')), 2, 'Cooldown survives restarts and exceeds the holding time')
            self.clock.advance(30 * 60)
            self.tick(s2, 10)
            self.assertEqual(len(self.kinds(a2, 'opportunity')), 4, 'After the cooldown the idea may be announced again')

    def test_expired_and_stale_signals_are_never_notified(self):
        s, a, _ = self.ready_selective()
        with patch('alerts.quality.evaluate', side_effect=lambda *x, **k: dict(PASS)):
            self.fcm.mode = 'down'
            self.tick(s)
            a.deliver()
            self.fcm.mode = 'ok'
            self.clock.advance(400)
            a.deliver()
        statuses = {r[0] for r in a.db.execute("SELECT d.status FROM deliveries d JOIN alerts x ON x.id=d.alert_id WHERE x.kind='opportunity'")}
        self.assertEqual(statuses, {'caducada (no enviada)'})
        self.assertEqual(self.fcm.sent, [])
        engine = s.engines['spot']
        engine.last_update = s.engines['futures'].last_update = self.clock() - timedelta(seconds=30)
        before = len(self.kinds(a))
        a.observe(s, self.clock(), {'spot': s._dry_signals('spot', engine, dict(engine.quotes), self.clock())})
        self.assertEqual(len(self.kinds(a)), before, 'Old data never produces a notice')

    def test_filter_never_changes_the_engine(self):
        def run(settings):
            self.setUp()
            self.write(dict(self.config, auto_start_on_connect=True))
            s, a, _ = self.ready()
            if settings is not None:
                a.update_settings(dict(relevance=settings))
            else:
                s.alerts = None
            for _ in range(6):
                self.tick(s, 60)
            return [(m, o['request_id'], o['status'], json.dumps(o['payload'], sort_keys=True))
                    for m in ('spot', 'futures') for o in s.engines[m].book.intents(limit=100)]
        reference = run(None)
        self.assertTrue(reference)
        self.assertEqual(run(dict(selective=True)), reference)
        self.assertEqual(run(dict(selective=True, max_notifications_per_hour=1, min_move_sigma=9)), reference)
        self.assertEqual(run(dict(selective=False)), reference)


class SimulatedSelectionTests(AlertBase):
    config = dict(AlertBase.config, auto_start_on_connect=True, max_hold_minutes=3)

    def test_routine_operations_stay_in_the_dashboard(self):
        s, a, phone = self.ready()
        a.update_settings(dict(relevance=dict(selective=True)))
        self.tick(s)
        for _ in range(4):
            self.tick(s, 60)
        entries, exits = self.kinds(a, 'sim_entry'), self.kinds(a, 'sim_exit')
        self.assertEqual((len(entries), len(exits)), (2, 2), 'Routine operations are still journaled')
        self.assertTrue(all(x['status'].startswith('solo dashboard') for x in entries + exits))
        self.assertTrue(all(x['payload']['headline'] for x in entries + exits))
        a.deliver()
        self.assertEqual(self.fcm.sent, [])

    def test_announced_entry_keeps_its_exit_followed(self):
        s, a, phone = self.ready()
        a.update_settings(dict(relevance=dict(selective=True)))
        with patch('alerts.quality.evaluate', side_effect=lambda *x, **k: dict(PASS)):
            self.tick(s)
            for _ in range(4):
                self.tick(s, 60)
        a.deliver()
        kinds = sorted(phone.read(m)['kind'] for m in self.fcm.sent)
        self.assertEqual(kinds, ['sim_entry', 'sim_entry', 'sim_exit', 'sim_exit'])

    def test_risk_notices_bypass_selection_with_their_own_limit(self):
        s, a, phone = self.ready()
        a.update_settings(dict(relevance=dict(selective=True, max_notifications_per_hour=1)))
        self.tick(s)
        engine = s.engines['futures']
        engine.last_update = self.clock() - timedelta(minutes=5)
        a.observe(s, self.clock(), {})
        risks = self.kinds(a, 'risk')
        self.assertEqual(len(risks), 1, risks)
        self.assertIn('atrasados', risks[0]['payload']['headline'])
        self.assertEqual(risks[0]['payload']['importance'], 'riesgo')
        a.observe(s, self.clock() + timedelta(minutes=5), {})
        self.assertEqual(len([r for r in self.kinds(a, 'risk') if r['payload']['market'] == 'futures']), 1, 'Risk cooldown: not repeated each cycle')
        with patch.object(type(engine), 'blockers', lambda self, for_start=False: ['Pérdida diaria simulada -60 alcanzó el límite configurado']):
            a.observe(s, self.clock(), {})
        self.assertTrue(any('pérdida diaria' in r['payload']['headline'].lower() for r in self.kinds(a, 'risk')))
        a.deliver()
        self.assertTrue({'risk'} <= {phone.read(m)['kind'] for m in self.fcm.sent})
        a.update_settings(dict(relevance=dict(risk_alerts=False)))
        engine.last_update = self.clock() - timedelta(hours=3)
        self.clock.advance(3 * 3600)
        a.observe(s, self.clock(), {})
        last = self.kinds(a, 'risk')[-1]
        self.assertTrue(last['status'].startswith('solo dashboard'))


class WireTests(unittest.TestCase):
    def test_encrypted_message_with_chart_fits_fcm_and_keeps_essentials(self):
        rows = bars([(60, 0.0), (15, 0.08)], volume=lambda i: 100 if i < 60 else 250)
        svc, last = fake_service(rows)
        a = dict(alert_for(last), id='opp-futures-SKHYNIXSTOCK_USDT-long-1', kind='opportunity', test=False,
                 instrument='SKHYNIXSTOCK perpetuo USDT-M · MEXC futuros (SKHYNIXSTOCK_USDT)', notional_usdt='29.8812', margin_usdt='9.9604',
                 leverage=3, generated_at=NOW.isoformat(), data_at=NOW.isoformat(), expires_at=(NOW + timedelta(minutes=3)).isoformat(),
                 reasons=['Tendencia alcista confirmada; spread 0.83 bps ' * 12], exposure_note='x' * 300, manual_note='m' * 200,
                 disclaimer='d' * 200, status_text='Oportunidad: el bot NO ha ejecutado nada')
        a['relevance'] = quality.evaluate(svc, a, NOW, CFG)
        a['chart'] = quality.chart(rows, NOW)
        a['headline'], a['body'] = quality.headline(a)
        plain = wire(a)
        self.assertLessEqual(len(plain), WIRE_LIMIT)
        nonce, sealed = crypto.seal(b'k' * 32, plain, b'paper-alerts/v1|dev-1')
        data = dict(v='1', d='dev-1', n=base64.b64encode(nonce).decode(), c=base64.b64encode(sealed).decode())
        self.assertLess(len(json.dumps(data)), 4096, 'FCM data payload limit')
        item = json.loads(plain)
        for key in ('id', 'kind', 'instrument', 'price', 'stop', 'take', 'notional_usdt', 'expires_at', 'generated_at', 'headline', 'body'):
            self.assertEqual(item[key], a[key], key)
        self.assertTrue(item.get('chart') and len(item['chart']['points']) >= 2, 'The chart survives the size limit')
        self.assertIn('category', item['relevance'])

    def test_huge_alert_falls_back_to_essentials(self):
        a = dict(id='x', kind='sim_entry', price='1', stop='0.9', take='1.2', headline='h', body='b' * 3000, chart=dict(points=[[1, '1']] * 500),
                 reasons=['r' * 5000], generated_at=NOW.isoformat(), expires_at=NOW.isoformat())
        item = json.loads(wire(a))
        self.assertTrue(item['details_in_dashboard'])
        self.assertEqual((item['price'], item['stop'], item['take']), ('1', '0.9', '1.2'))

    def test_old_alerts_still_work(self):
        old = dict(id='opp-spot-ETHUSDT-long-1', kind='opportunity', test=False, market='spot', symbol='ETHUSDT', price='3000',
                   generated_at=NOW.isoformat(), expires_at=NOW.isoformat(), reasons=['Tendencia alcista confirmada'])
        self.assertEqual(json.loads(wire(old))['symbol'], 'ETHUSDT')


class FakeGoogle:
    """OAuth + Firestore + Identity Toolkit REST, recorded. mode: ok | down | nodb."""

    def __init__(self):
        self.mode, self.calls, self.docs = 'ok', [], {}

    def __call__(self, request, timeout):
        if self.mode == 'down':
            raise OSError('sin red (simulada)')
        url = request.full_url
        method = request.get_method()
        try:
            body = json.loads(request.data) if request.data else None
        except ValueError:
            body = None
        self.calls.append((method, url, body))
        if 'oauth2' in url:
            return 200, json.dumps(dict(access_token='ya29.remote', expires_in=3600)).encode()
        if 'firestore' in url:
            if self.mode == 'nodb':
                return 404, json.dumps(dict(error=dict(status='NOT_FOUND', message='The database (default) does not exist for project x'))).encode()
            if method == 'PATCH':
                self.docs[url] = body
            elif method == 'DELETE':
                self.docs.pop(url, None)
            return 200, b'{}'
        if 'accounts:lookup' in url:
            return 200, json.dumps(dict(users=[dict(localId=i, lastLoginAt='1764180000000', lastRefreshAt='2026-11-26T18:00:00Z')
                                               for i in body['localId']])).encode()
        if 'accounts:update' in url:
            return 200, b'{}'
        if 'fcm.googleapis' in url:
            return 200, b'{"name":"m"}'
        return 404, b'{}'


class RemoteTests(AlertBase):
    def remote(self):
        s, a, phone = self.ready()
        google = FakeGoogle()
        r = remote_mod.RemoteDashboard(a, s, transport=google, clock=self.clock, thread=False)
        return s, a, phone, r, google

    def test_provision_publish_decrypt_and_revoke(self):
        s, a, phone, r, google = self.remote()
        self.tick(s)
        r.provision(phone.device_id)
        a.deliver()
        msg = phone.read(self.fcm.sent[-1])
        self.assertEqual(msg['kind'], 'remote_access')
        head, claims, sig = msg['custom_token'].split('.')
        claims = json.loads(base64.urlsafe_b64decode(claims + '=' * (-len(claims) % 4)))
        self.assertEqual((claims['uid'], claims['aud'], claims['claims']), (phone.device_id, remote_mod.CUSTOM_AUD, dict(paper_dashboard=True)))
        self.assertLessEqual(claims['exp'] - claims['iat'], 3600)
        journal = a.db.execute("SELECT payload FROM alerts WHERE kind='remote_access'").fetchone()[0]
        self.assertNotIn(msg['custom_token'], journal, 'The token is kept DPAPI-encrypted in the journal')
        self.assertEqual(r.publish_once(), 1)
        url, doc = next(iter(google.docs.items()))
        self.assertTrue(url.endswith(f'/documents/paper_devices/{phone.device_id}/snapshot/current'))
        f = doc['fields']
        seq = f['seq']['integerValue']
        packed = crypto.open_sealed(phone.key, base64.b64decode(f['n']['stringValue']), base64.b64decode(f['c']['stringValue']),
                                    f'paper-dashboard/v1|{phone.device_id}|{seq}'.encode())
        snap = json.loads(zlib.decompress(packed))
        self.assertEqual(snap['generated_at'], self.clock().isoformat())
        for key in ('portfolio', 'markets', 'assets', 'charts', 'equity', 'alerts', 'learning', 'model', 'observing', 'last_poll'):
            self.assertIn(key, snap)
        self.assertTrue(snap['assets'] and snap['assets'][0]['bid'])
        text = json.dumps(snap)
        for secret in ('private_key', 'BEGIN RSA', phone.token, 'ya29', 'AIzaTEST'):
            self.assertNotIn(secret, text)
        with self.assertRaises(Exception):
            crypto.open_sealed(b'x' * 32, base64.b64decode(f['n']['stringValue']), base64.b64decode(f['c']['stringValue']),
                               f'paper-dashboard/v1|{phone.device_id}|{seq}'.encode())
        r.lookup()
        self.assertTrue(r.view()['devices'][phone.device_id]['last_refresh_at'])
        a.revoke(phone.device_id)
        r.publish_once()
        methods = [(m, u.split('/')[-1]) for m, u, b in google.calls]
        self.assertIn(('DELETE', 'current'), methods)
        self.assertTrue(any('accounts:update' in u and b == dict(localId=phone.device_id, disableUser=True) for m, u, b in google.calls))
        self.assertEqual(google.docs, {})
        before = len(google.calls)
        r.publish_once()
        self.assertFalse([c for c in google.calls[before:] if c[0] == 'PATCH'], 'Nothing is published for a revoked phone')

    def test_connection_loss_and_recovery_and_hints(self):
        s, a, phone, r, google = self.remote()
        self.tick(s)
        r.provision(phone.device_id)
        google.mode = 'down'
        self.assertEqual(r.publish_once(), 0)
        self.assertFalse(r.last['ok'])
        self.assertIn('Sin conexión', r.view()['devices'][phone.device_id]['last_error'])
        google.mode = 'nodb'
        r.publish_once()
        self.assertIn('Cloud Firestore', r.last['error'])
        google.mode = 'ok'
        self.assertEqual(r.publish_once(), 1)
        self.assertTrue(r.last['ok'])
        self.assertIsNone(r.view()['devices'][phone.device_id]['last_error'])

    def test_rules_only_allow_own_document_read(self):
        rules = remote_mod.FIRESTORE_RULES
        self.assertIn('request.auth.uid == deviceId', rules)
        self.assertIn('request.auth.token.paper_dashboard == true', rules)
        self.assertIn('allow read, write: if false', rules)
        self.assertNotIn('allow write: if true', rules)


if __name__ == '__main__':
    unittest.main()
