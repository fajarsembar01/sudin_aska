import base64
from contextlib import contextmanager
import hashlib
import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

from flask import Flask
from flask_wtf.csrf import CSRFProtect

from dashboard.toa import sso as toa_sso
from dashboard.db_access import get_cursor
from dashboard.schema import _TOA_SSO_CODES_SQL


class ToaSSOValidationTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.secret_key = 'test-only'
        self.app.config.update(
            TESTING=True, TOA_SSO_ENABLED=True, TOA_SSO_CLIENT_SECRET='s' * 40,
            TOA_SSO_ISSUER='https://admin.sudindikju2.com', TOA_SSO_ALLOW_LOCAL_HTTP=False,
            TOA_SSO_REDIRECT_URI='https://toa.sudindikju2.com/auth/sso/admin/callback',
            TOA_SSO_START_URL='https://toa.sudindikju2.com/auth/sso/admin/redirect',
        )
        self.app.register_blueprint(toa_sso.toa_sso_bp)
        self.app.add_url_rule('/login', 'auth.login', lambda: 'login')
        csrf = CSRFProtect(self.app)
        csrf.exempt(toa_sso.token)
        self.client = self.app.test_client()
        self.verifier = 'v' * 64
        self.challenge = base64.urlsafe_b64encode(hashlib.sha256(self.verifier.encode()).digest()).rstrip(b'=').decode()
        self.params = dict(
            client_id='toa', response_type='code',
            redirect_uri=self.app.config['TOA_SSO_REDIRECT_URI'],
            state='a' * 43, code_challenge=self.challenge, code_challenge_method='S256',
        )
        self.auth = {'Authorization': 'Basic ' + base64.b64encode(b'toa:' + b's' * 40).decode()}

    def authorize(self, **changes):
        return self.client.get('/auth/sso/toa/authorize?' + urlencode(self.params | changes))

    def exchange(self, code, **changes):
        return self.client.post('/api/sso/toa/token', headers=self.auth, data=dict(
            grant_type='authorization_code', code=code, code_verifier=self.verifier,
            redirect_uri=self.params['redirect_uri'],
        ) | changes)

    def test_login_round_trip_retains_authorization_parameters(self):
        response = self.authorize()
        self.assertEqual(response.status_code, 302)
        target = parse_qs(urlsplit(response.location).query)['next'][0]
        self.assertEqual(parse_qs(urlsplit(target).query)['state'], [self.params['state']])
        self.assertEqual(response.headers['Cache-Control'], 'no-store')

    def test_bad_redirect_state_client_and_pkce_rejected_before_database(self):
        with patch.object(toa_sso, 'fetch_operator') as fetch:
            for changes in [dict(redirect_uri='https://evil.example/callback'), dict(state=''),
                            dict(client_id='other'), dict(response_type='token'),
                            dict(code_challenge='bad'), dict(code_challenge_method='plain')]:
                with self.subTest(changes=changes):
                    self.assertEqual(self.authorize(**changes).status_code, 400)
            fetch.assert_not_called()

    def test_client_secret_required_and_not_accepted_in_query_or_body(self):
        with patch.object(toa_sso, 'redeem_code') as redeem:
            response = self.client.post('/api/sso/toa/token?client_secret=' + 's' * 40,
                                        data={'client_id': 'toa', 'client_secret': 's' * 40})
            self.assertEqual(response.status_code, 401)
            self.assertEqual(response.json, {'error': 'invalid_client'})
            response = self.client.post('/api/sso/toa/token', headers={
                'Authorization': 'Basic ' + base64.b64encode(b'toa:wrong-secret').decode(),
            })
            self.assertEqual(response.status_code, 401)
            redeem.assert_not_called()

    def test_disabled_or_incomplete_config_fails_closed(self):
        for settings in [dict(TOA_SSO_ENABLED=False), dict(TOA_SSO_CLIENT_SECRET='short'),
                         dict(TOA_SSO_REDIRECT_URI='http://toa.sudindikju2.com/callback'),
                         dict(TOA_SSO_START_URL='https://evil.example/start')]:
            original = self.app.config.copy()
            self.app.config.update(settings)
            with self.subTest(settings=settings):
                self.assertEqual(self.authorize().status_code, 503)
                self.assertEqual(self.exchange('c' * 43).status_code, 503)
            self.app.config.update(original)

    def test_launch_starts_at_toa_so_toa_can_bind_its_browser_session(self):
        response = self.client.get('/auth/sso/toa?redirect_uri=https://evil.example')
        self.assertEqual(response.location, self.app.config['TOA_SSO_START_URL'])

    def test_local_http_requires_opt_in_and_all_hosts_to_be_loopback(self):
        self.app.config.update(
            TOA_SSO_ISSUER='http://127.0.0.1:5002',
            TOA_SSO_START_URL='http://127.0.0.1:8000/auth/sso/admin/redirect',
            TOA_SSO_REDIRECT_URI='http://127.0.0.1:8000/auth/sso/admin/callback',
        )
        with self.app.app_context():
            self.assertFalse(toa_sso.sso_ready())
            self.app.config['TOA_SSO_ALLOW_LOCAL_HTTP'] = True
            self.assertTrue(toa_sso.sso_ready())
            self.app.config['TOA_SSO_ISSUER'] = 'http://admin.sudindikju2.com'
            self.assertFalse(toa_sso.sso_ready())
            self.app.config['TOA_SSO_ISSUER'] = 'http://127.0.0.1:5002'
            self.app.config['TOA_SSO_START_URL'] = 'http://toa.sudindikju2.com/auth/sso/admin/redirect'
            self.app.config['TOA_SSO_REDIRECT_URI'] = 'http://toa.sudindikju2.com/auth/sso/admin/callback'
            self.assertFalse(toa_sso.sso_ready())

    def test_lan_http_requires_explicit_host_opt_in_and_debug_environment(self):
        self.app.config.update(
            TOA_SSO_ALLOW_LOCAL_HTTP=True,
            TOA_SSO_ISSUER='http://192.168.1.10:5002',
            TOA_SSO_START_URL='http://192.168.1.10:8000/auth/sso/admin/redirect',
            TOA_SSO_REDIRECT_URI='http://192.168.1.10:8000/auth/sso/admin/callback',
        )
        with self.app.app_context():
            self.assertFalse(toa_sso.sso_ready())
            self.app.config['TOA_SSO_LOCAL_HTTP_HOSTS'] = ['192.168.1.10']
            self.assertFalse(toa_sso.sso_ready())
            self.app.debug = True
            self.assertTrue(toa_sso.sso_ready())
            self.app.config['TOA_SSO_ISSUER'] = 'http://192.168.1.11:5002'
            self.assertFalse(toa_sso.sso_ready())
            self.app.config['TOA_SSO_ISSUER'] = 'http://192.168.1.10:5002'
            self.app.config['TOA_SSO_ALLOW_LOCAL_HTTP'] = False
            self.assertFalse(toa_sso.sso_ready())

    def test_app_factory_exempts_only_token_exchange_from_csrf(self):
        from dashboard import create_app
        with patch.dict(os.environ, {'ASKA_DASHBOARD_AUTO_INIT': '0'}):
            app = create_app()
        app.config.update(self.app.config)
        app.add_url_rule('/test-csrf', 'test_csrf', lambda: 'ok', methods=['POST'])
        with patch.object(toa_sso, 'redeem_code', return_value=None) as redeem:
            response = app.test_client().post('/api/sso/toa/token', headers=self.auth, data={
                'grant_type': 'authorization_code', 'code': 'c' * 43,
                'code_verifier': self.verifier, 'redirect_uri': self.params['redirect_uri'],
            })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json, {'error': 'invalid_grant'})
        redeem.assert_called_once()
        self.assertEqual(app.test_client().post('/test-csrf').status_code, 400)

    def test_school_service_card_opens_archive(self):
        from dashboard.portal import routes
        from dashboard.toa.routes import toa_bp
        app = Flask(__name__)
        app.secret_key = 'test'
        app.config.update(self.app.config)
        app.register_blueprint(routes.portal_bp)
        app.register_blueprint(toa_sso.toa_sso_bp)
        app.register_blueprint(toa_bp)
        for endpoint in ['hospitality.school_home', 'daftar_tamu.sekolah_guestbook',
                         'adiwiyata.sekolah_adiwiyata', 'laporan.sekolah_laporan_list',
                         'monev_bos.index']:
            app.add_url_rule('/' + endpoint.replace('.', '/'), endpoint, lambda: '')
        client = app.test_client()
        with client.session_transaction() as session:
            session['user'] = {'id': 7, 'role': 'sekolah'}
        with patch.object(routes, '_fetch_user_school', return_value={
            'id': 10, 'npsn': '00123456', 'name': 'Sekolah', 'metadata': {},
        }), patch.object(routes, '_school_guest_rating', return_value=None), patch.object(
            routes, '_school_gallery', return_value=[]
        ), patch.object(
            routes, 'render_template', return_value='services'
        ) as render:
            for enabled in [False, True]:
                app.config['TOA_SSO_ENABLED'] = enabled
                response = client.get('/portal/sekolah')
                self.assertEqual(response.status_code, 200)
                cards = render.call_args.kwargs['cards']
                toa_cards = [card for card in cards if card['title'] == 'Try Out / TOA']
                self.assertEqual(len(toa_cards), 1)
                self.assertFalse(toa_cards[0]['disabled'])
                self.assertEqual(toa_cards[0]['href'], '/toa/')
                self.assertIsNone(toa_cards[0]['badge_text'])


@unittest.skipUnless(os.getenv('TOA_SSO_DB_TEST') == '1', 'Opt-in PostgreSQL tests with temporary tables and rollback')
class ToaSSODatabaseTests(ToaSSOValidationTests):
    def setUp(self):
        super().setUp()
        self.db_context = get_cursor()
        self.cur = self.db_context.__enter__()
        def close_transaction():
            self.cur.connection.rollback()
            self.db_context.__exit__(None, None, None)
        self.addCleanup(close_transaction)
        # Names shadow real tables only on this connection. Never modify application data.
        self.cur.execute('''CREATE TEMP TABLE dashboard_users (
            id INTEGER PRIMARY KEY, email TEXT, full_name TEXT, role TEXT,
            school_id INTEGER, account_status TEXT) ON COMMIT DROP''')
        self.cur.execute('''CREATE TEMP TABLE portal_schools (
            id INTEGER PRIMARY KEY, npsn TEXT, name TEXT, jenjang TEXT, kelurahan_id INTEGER,
            status TEXT, alamat TEXT, latitude NUMERIC, longitude NUMERIC, logo_url TEXT, metadata JSONB,
            active BOOLEAN DEFAULT TRUE, updated_at TIMESTAMPTZ DEFAULT NOW()) ON COMMIT DROP''')
        self.cur.execute('''CREATE TEMP TABLE portal_kelurahan (
            id INTEGER PRIMARY KEY, name TEXT, kecamatan_id INTEGER) ON COMMIT DROP''')
        self.cur.execute('''CREATE TEMP TABLE portal_kecamatan (
            id INTEGER PRIMARY KEY, name TEXT) ON COMMIT DROP''')
        self.cur.execute(_TOA_SSO_CODES_SQL.replace('CREATE TABLE IF NOT EXISTS', 'CREATE TEMP TABLE'))
        self.cur.execute("INSERT INTO portal_kecamatan VALUES (1000, 'CILINCING')")
        self.cur.execute("INSERT INTO portal_kelurahan VALUES (100, 'Semper Barat', 1000)")
        self.cur.execute("INSERT INTO portal_schools (id,npsn,name,jenjang,kelurahan_id) VALUES (10, '00123456', 'Sekolah Contoh', 'SD', 100)")
        self.cur.execute("INSERT INTO dashboard_users VALUES (7, 'operator@example.test', 'Operator', 'sekolah', 10, 'approved')")

        @contextmanager
        def transaction_cursor(commit=False):
            yield self.cur
        db_patch = patch.object(toa_sso, 'get_cursor', transaction_cursor)
        db_patch.start()
        self.addCleanup(db_patch.stop)
        with self.client.session_transaction() as session:
            session['user'] = {'id': 7, 'role': 'sekolah'}

    def new_code(self):
        response = self.authorize()
        self.assertEqual(response.status_code, 302)
        params = parse_qs(urlsplit(response.location).query)
        self.assertEqual(params['state'], [self.params['state']])
        return params['code'][0]

    def test_identity_exchange_and_replay(self):
        code = self.new_code()
        self.cur.execute('SELECT code_hash FROM dashboard_toa_sso_codes')
        self.assertNotEqual(self.cur.fetchone()['code_hash'], code)
        response = self.exchange(code)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json['user']['role'], 'operator')
        self.assertEqual(response.json['user']['sub'], 'dashboard:7')
        self.assertEqual(response.json['school']['npsn'], '00123456')
        self.assertEqual(response.json['school']['subdistrict'], 'CILINCING')
        self.assertEqual(response.json['school']['source_id'], 10)
        self.assertIs(response.json['school']['active'], True)
        self.assertTrue(response.json['school']['source_updated_at'])
        self.assertNotIn('password', str(response.json))
        self.assertEqual(self.exchange(code).json, {'error': 'invalid_grant'})

    def test_expired_code_rejected(self):
        code = self.new_code()
        self.cur.execute("UPDATE dashboard_toa_sso_codes SET expires_at = NOW() - INTERVAL '1 second'")
        self.assertEqual(self.exchange(code).status_code, 400)

    def test_school_without_region_can_still_login(self):
        self.cur.execute('UPDATE portal_schools SET kelurahan_id = NULL')
        response = self.exchange(self.new_code())
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json['school']['subdistrict'])

    def test_inactive_or_unset_school_status_cannot_issue_a_code(self):
        for active in (False, None):
            with self.subTest(active=active):
                self.cur.execute('UPDATE portal_schools SET active=%s', (active,))
                self.assertEqual(self.authorize().status_code, 403)
        self.cur.execute('SELECT COUNT(*) AS total FROM dashboard_toa_sso_codes')
        self.assertEqual(self.cur.fetchone()['total'], 0)

    def test_school_disabled_after_authorization_cannot_redeem_code(self):
        code = self.new_code()
        self.cur.execute('UPDATE portal_schools SET active=FALSE')
        self.assertEqual(self.exchange(code).json, {'error': 'invalid_grant'})
        self.cur.execute('UPDATE portal_schools SET active=TRUE')
        self.assertEqual(self.exchange(code).status_code, 400)

    def test_source_updated_at_is_current_and_iso_formatted_at_exchange(self):
        code = self.new_code()
        self.cur.execute("UPDATE portal_schools SET updated_at='2026-11-29T10:00:00+00:00'::timestamptz")
        profile = self.exchange(code).json['school']
        from datetime import datetime
        self.assertEqual(datetime.fromisoformat(profile['source_updated_at']).timestamp(),
                         datetime.fromisoformat('2026-11-29T10:00:00+00:00').timestamp())

    def test_school_profile_includes_principal_and_counts_but_excludes_unrelated_metadata(self):
        metadata = {'headmaster_name': 'Kepala Sekolah Uji', 'headmaster_nip': '001234567890123456',
                    'student_count': 300, 'empty_seats': 0, 'coordinator_phone': '081234567890',
                    'guestbook_qr': 'private-qr-setting', 'unrelated_secret': 'must-not-export'}
        self.cur.execute('UPDATE portal_schools SET metadata=%s::jsonb, alamat=%s, status=%s',
                         (json.dumps(metadata), 'Jalan Uji 1', 'Negeri'))
        profile = self.exchange(self.new_code()).json['school']
        self.assertEqual(profile['headmaster_name'], metadata['headmaster_name'])
        self.assertEqual(profile['headmaster_nip'], metadata['headmaster_nip'])
        self.assertEqual(profile['empty_seats'], 0)
        self.assertEqual(profile['student_count'], 300)
        self.assertEqual(profile['village'], 'Semper Barat')
        self.assertEqual(profile['address'], 'Jalan Uji 1')
        self.assertNotIn('guestbook_qr', profile)
        self.assertNotIn('unrelated_secret', profile)

    def test_wrong_verifier_or_redirect_cannot_redeem(self):
        code = self.new_code()
        self.assertEqual(self.exchange(code, code_verifier='x' * 64).status_code, 400)
        self.assertEqual(self.exchange(code, redirect_uri='https://evil.example/callback').status_code, 400)
        self.assertEqual(self.exchange(code).status_code, 200)

    def test_revocation_role_or_school_change_before_exchange(self):
        for sql in ["account_status = 'suspended'", "account_status = 'pending'", "role = 'admin'", 'school_id = 11']:
            self.cur.execute("UPDATE dashboard_users SET account_status = 'approved', role = 'sekolah', school_id = 10")
            code = self.new_code()
            self.cur.execute('UPDATE dashboard_users SET ' + sql)
            with self.subTest(sql=sql):
                self.assertEqual(self.exchange(code).status_code, 400)

    def test_unapproved_or_unlinked_operator_cannot_authorize(self):
        for sql in ["account_status = 'disabled'", "role = 'staff'", 'school_id = NULL']:
            self.cur.execute("UPDATE dashboard_users SET account_status = 'approved', role = 'sekolah', school_id = 10")
            self.cur.execute('UPDATE dashboard_users SET ' + sql)
            with self.subTest(sql=sql):
                self.assertEqual(self.authorize().status_code, 403)

    def test_missing_npsn_cannot_authorize(self):
        self.cur.execute("UPDATE portal_schools SET npsn = ' '")
        self.assertEqual(self.authorize().status_code, 403)

    def test_login_round_trip_retains_authorization_parameters(self):
        with self.client.session_transaction() as session:
            session.clear()
        super().test_login_round_trip_retains_authorization_parameters()
