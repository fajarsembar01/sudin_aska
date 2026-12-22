"""Panberss team regression tests; database fixtures are always rolled back."""
import json
import os
import unittest
import uuid
from contextlib import contextmanager
from unittest.mock import patch
from flask import Flask
from dashboard.portal import queries, routes, team_assessments as team, team_routes, performance
from dashboard.db_access import get_cursor


class ModeFilterTests(unittest.TestCase):
    def test_mode_filter_is_parameterized_and_combined_has_no_restriction(self):
        app = Flask(__name__)
        for mode in ['individual', 'team', 'all', "team' OR 1=1"]:
            with self.subTest(mode=mode), app.test_request_context('/?assessment_mode=' + mode):
                clauses, params = [], []
                queries._apply_period_filter(clauses, params, period_id=7, column='a.period_id')
                if mode in {'individual', 'team'}:
                    self.assertEqual(clauses, ['a.assessment_mode = %s', 'a.period_id = %s'])
                    self.assertEqual(params, [mode, 7])
                else:
                    self.assertEqual(params, [7])

    def test_login_keeps_team_mode_and_explicit_draft_link(self):
        app = Flask(__name__); app.secret_key = 'test'
        app.add_url_rule('/login', 'auth.login', lambda: 'login')
        app.register_blueprint(routes.portal_bp)
        with patch.object(routes, 'current_user', return_value=None):
            response = app.test_client().get('/portal/assess/7?mode=team&assessment_id=9')
        from urllib.parse import urlparse, parse_qs
        self.assertEqual(response.status_code, 302)
        self.assertEqual(parse_qs(urlparse(response.location).query)['next'],
                         ['/portal/assess/7?mode=team&assessment_id=9'])

    def test_mode_picker_routes_each_assessor_role_to_the_right_list(self):
        app = Flask(__name__); app.secret_key = 'test'; app.register_blueprint(routes.portal_bp)
        app.add_url_rule('/admin/select-role', 'main.admin_select_role', lambda: 'OSS')
        for role, individual_url in [('staff', '/portal/staff/assignments'),
                                     ('coordinator', '/portal/coordinator/assessments'),
                                     ('admin', '/portal/schools')]:
            with self.subTest(role=role), patch.object(routes, 'current_user', return_value={'id': 1, 'role': role}), \
                    patch.object(team_routes, 'current_user', return_value={'id': 1, 'role': role}), \
                    patch.object(team_routes, 'render_template', return_value='mode picker') as render:
                response = app.test_client().get('/portal/pilih-penilaian')
                self.assertEqual(response.status_code, 200)
                cards = render.call_args.kwargs['cards']
                self.assertEqual(cards[0]['href'], '/portal/penilaian-tim')
                self.assertEqual(cards[1]['href'], individual_url)

    def test_school_account_does_not_enter_assessor_mode_picker(self):
        app = Flask(__name__); app.secret_key = 'test'; app.register_blueprint(routes.portal_bp)
        user = {'id': 1, 'role': 'sekolah'}
        with patch.object(routes, 'current_user', return_value=user), patch.object(team_routes, 'current_user', return_value=user):
            response = app.test_client().get('/portal/pilih-penilaian')
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.location, '/portal/sekolah')


@unittest.skipUnless(os.getenv('PANBERS_TEAM_DB_TEST') == '1', 'Opt-in PostgreSQL tests; all writes rolled back')
class TeamDatabaseTests(unittest.TestCase):
    def setUp(self):
        self.context = get_cursor()
        self.cur = self.context.__enter__()
        self.addCleanup(self.close_transaction)
        @contextmanager
        def transaction_cursor(commit=False):
            yield self.cur
        for module in [team, queries, routes, team_routes, performance]:
            p = patch.object(module, 'get_cursor', transaction_cursor)
            p.start(); self.addCleanup(p.stop)
        token = uuid.uuid4().hex
        self.users = []
        for index in range(4):
            self.cur.execute("""INSERT INTO dashboard_users (email, full_name, password_hash, role)
                VALUES (%s, %s, 'unused-test', 'staff') RETURNING id""", (f'{token}-{index}@panbers.test', f'Test member {index}'))
            self.users.append({'id': self.cur.fetchone()['id'], 'role':'staff', 'email':f'{token}-{index}@panbers.test'})
        self.owner, self.member, self.outsider, self.old_member = self.users
        self.cur.execute("INSERT INTO portal_schools (npsn, name, user_id) VALUES (%s, %s, %s) RETURNING id", (token[:8], 'Team Test School', self.outsider['id']))
        self.school = self.cur.fetchone()['id']
        self.cur.execute("UPDATE dashboard_users SET school_id = %s WHERE id = %s", (self.school, self.outsider['id']))
        self.cur.execute("INSERT INTO monev_bos_teams (name, leader_id) VALUES ('Team Test', %s) RETURNING id", (self.owner['id'],))
        self.team_id = self.cur.fetchone()['id']
        self.cur.execute('INSERT INTO monev_bos_team_members (team_id, staff_id) VALUES (%s, %s)', (self.team_id, self.member['id']))
        self.cur.execute("INSERT INTO monev_bos_teams (name, leader_id) VALUES ('Older Team', %s) RETURNING id", (self.old_member['id'],))
        self.old_team = self.cur.fetchone()['id']
        for tw, tid in [(1, self.old_team), (2, self.team_id)]:
            self.cur.execute("INSERT INTO monev_bos_periods (year, tw, start_date, end_date, is_active) VALUES (9998, %s, '2026-01-01', '2026-12-31', TRUE) RETURNING id", (tw,))
            pid = self.cur.fetchone()['id']
            self.cur.execute('INSERT INTO monev_bos_assignments (team_id, school_id, period_id) VALUES (%s, %s, %s)', (tid, self.outsider['id'], pid))
        self.cur.execute('UPDATE portal_assessment_periods SET is_active = FALSE WHERE is_active = TRUE')
        self.cur.execute("INSERT INTO portal_assessment_periods (name, start_date, end_date, is_active) VALUES ('Final period test', '2026-11-01', '2026-11-30', TRUE) RETURNING id")
        self.period_id = self.cur.fetchone()['id']
        self.cur.execute('INSERT INTO portal_rooms (name) VALUES (%s) RETURNING id', ('Test '+token,))
        room_type = self.cur.fetchone()['id']
        self.cur.execute('INSERT INTO portal_aspects (room_id, name, is_required) VALUES (%s, %s, TRUE) RETURNING id', (room_type, 'Test aspect'))
        self.aspect = self.cur.fetchone()['id']
        self.cur.execute('INSERT INTO portal_school_rooms (school_id, room_id) VALUES (%s, %s) RETURNING id', (self.school, room_type))
        self.room = self.cur.fetchone()['id']
        self.draft = team.get_or_create_draft(self.school, self.owner)

    def close_transaction(self):
        self.cur.connection.rollback()
        self.context.__exit__(None, None, None)

    def test_monev_assignment_is_automatic_without_panbers_settings(self):
        self.cur.execute('SELECT COUNT(*) AS count FROM portal_team_assessment_settings WHERE school_id = %s', (self.school,))
        self.assertEqual(self.cur.fetchone()['count'], 0)
        assignment = team.assignment_for(self.school, self.member)
        self.assertEqual(assignment['team_id'], self.team_id)
        self.assertTrue(assignment['enabled'])
        self.assertEqual(team.get_or_create_draft(self.school, self.member)['id'], self.draft['id'])

    def test_unfilled_aspects_contribute_zero_to_room_and_final_scores(self):
        self.cur.execute('SELECT room_id FROM portal_aspects WHERE id = %s', (self.aspect,))
        room_type = self.cur.fetchone()['room_id']
        self.cur.execute("INSERT INTO portal_aspects (room_id, name, is_required) VALUES (%s, 'Second required', TRUE) RETURNING id", (room_type,))
        missing = self.cur.fetchone()['id']
        self.cur.execute("INSERT INTO portal_aspects (room_id, name, is_required) VALUES (%s, 'Unselected optional', FALSE) RETURNING id", (room_type,))
        optional = self.cur.fetchone()['id']
        for mode, max_score in [('team', 5), ('individual', 5), ('individual', 3)]:
            with self.subTest(mode=mode, scale=max_score):
                draft = self.draft if mode == 'team' else queries.create_assessment(self.school, self.owner['id'])
                self.cur.execute('UPDATE portal_assessments SET score_scale_max = %s WHERE id = %s', (max_score, draft['id']))
                if mode == 'team':
                    team.save_field(draft['id'], self.room, f'score:{self.aspect}', max_score, 0, self.member)
                else:
                    queries.save_assessment_score(draft['id'], self.room, self.aspect, max_score, actor=self.owner)
                self.assertEqual(queries.get_assessment_room_score_pct(draft['id'], self.room), 50.0)
                self.assertTrue(queries.submit_assessment(draft['id'], actor=self.owner))
                result = queries.get_assessment_by_id(draft['id'])
                self.assertEqual(float(result['total_score']), max_score / 2)
                self.cur.execute('SELECT aspect_id, score FROM portal_assessment_scores WHERE assessment_id = %s', (draft['id'],))
                scores = {row['aspect_id']: row['score'] for row in self.cur.fetchall()}
                self.assertEqual(scores[missing], 0)
                self.assertNotIn(optional, scores)

    def test_performance_tracks_actual_actor_separates_modes_and_deduplicates(self):
        draft_id = self.draft['id']
        field = f'score:{self.aspect}'
        team.save_field(draft_id, self.room, field, 4, 0, self.member)
        team.save_field(draft_id, self.room, field, 4, 1, self.member)
        team.save_field(draft_id, self.room, field, 5, 2, self.member)
        individual = queries.create_assessment(self.school, self.owner['id'])
        for score in [4, 4, 5]:
            queries.save_assessment_score(individual['id'], self.room, self.aspect, score, actor=self.owner)
        queries.save_room_details(individual['id'], self.room, 'Catatan', actor=self.owner)
        queries.save_room_details(individual['id'], self.room, 'Catatan', actor=self.owner)
        queries.save_assessment_photo(individual['id'], self.room, 'test.jpg', actor=self.owner)
        self.cur.execute("SELECT id FROM portal_assessment_photos WHERE assessment_id = %s", (individual['id'],))
        queries.delete_photo(self.cur.fetchone()['id'], individual['id'], self.room, actor=self.owner)
        rows, events = performance.performance_data('all', None, None, None, self.owner['id'])
        owner = next(row for row in rows if row['staff_id'] == self.owner['id'])
        member = next(row for row in rows if row['staff_id'] == self.member['id'])
        self.assertEqual((owner['scores'], owner['notes'], owner['photos']), (1, 1, 1))
        self.assertEqual((owner['team_assessments'], owner['individual_assessments']), (0, 1))
        self.assertEqual((member['scores'], member['actions']), (1, 2))
        self.assertEqual(len(events), 5)
        self.assertIn('photo_delete', [event['field_key'] for event in events])
        rows, _ = performance.performance_data('team', None, None, None, self.owner['id'])
        self.assertNotIn(self.owner['id'], [row['staff_id'] for row in rows])
        rows, _ = performance.performance_data('individual', None, None, None, self.member['id'])
        self.assertNotIn(self.member['id'], [row['staff_id'] for row in rows])
        rows, _ = performance.performance_data('all', None, None, self.period_id, self.member['id'])
        self.assertNotIn(self.member['id'], [row['staff_id'] for row in rows])

    def test_performance_date_filter_and_staff_detail_access(self):
        from datetime import date
        team.save_field(self.draft['id'], self.room, 'note', 'First contribution', 0, self.member)
        self.cur.execute("UPDATE portal_assessment_team_events SET created_at = '2026-11-17 17:00:00+00' WHERE assessment_id = %s", (self.draft['id'],))
        _, events = performance.performance_data('all', date(2026, 11, 18), date(2026, 11, 18), None, self.member['id'])
        self.assertEqual(len(events), 1)
        _, events = performance.performance_data('all', date(2026, 11, 17), date(2026, 11, 17), None, self.member['id'])
        self.assertEqual(len(events), 0)
        app = Flask(__name__); app.secret_key = 'test'; app.register_blueprint(routes.portal_bp)
        with patch.object(routes, 'current_user', return_value=self.member), patch.object(performance, 'current_user', return_value=self.member):
            client = app.test_client()
            self.assertEqual(client.get(f"/portal/staff/performance?staff_id={self.owner['id']}").status_code, 403)
            self.assertEqual(client.get('/portal/staff/performance?from=2026-12-01&to=2026-11-01').status_code, 400)
            self.assertEqual(client.get('/portal/staff/performance?assessment_mode=invalid').status_code, 400)

    def test_performance_default_includes_team_and_unique_score(self):
        from datetime import date
        team.save_field(self.draft['id'], self.room, f'score:{self.aspect}', 4, 0, self.member)
        team.save_field(self.draft['id'], self.room, f'score:{self.aspect}', 5, 1, self.member)
        team.save_field(self.draft['id'], self.room, 'note', 'Contribution', 0, self.member)
        app = Flask(__name__)
        with app.test_request_context('/portal/staff/performance?period_scope=all'), patch.object(performance, 'current_user', return_value=self.member):
            _, mode, selected, _, _, period = performance._selection()
            self.assertEqual(mode, 'all')
            rows, personal = performance._page_data(mode, period, None, selected)
        summary = personal['summary']
        self.assertEqual((summary['scores'], summary['notes'], summary['score']), (1, 1, 2))
        self.assertEqual(summary['team_assessments'], 1)
        self.assertEqual(sum(row['count'] for row in personal['action_counts']), 3)
        self.assertEqual(len(personal['recent_actions']), 3)
        self.assertEqual(personal['school_summaries'][0]['assessments'], 1)
        self.assertGreater(summary['rank'], 0)

    def test_performance_point_pagination_matches_unique_leaderboard(self):
        from datetime import date
        for index in range(12):
            for repeat in range(2):
                team.record_event(self.cur, self.draft['id'], self.room, f'score:{90000000 + index}', self.member['id'])
        self.cur.execute("UPDATE portal_assessment_team_events SET created_at = '2026-10-31 17:00:00+00' WHERE assessment_id = %s", (self.draft['id'],))
        app = Flask(__name__); app.secret_key = 'test'; app.register_blueprint(routes.portal_bp)
        with patch.object(routes, 'current_user', return_value=self.member), patch.object(performance, 'current_user', return_value=self.member):
            client = app.test_client()
            url = f"/portal/staff/performance/point-details/{self.member['id']}?kind=scores&month=2026-11"
            first, second, empty = [client.get(url + f'&page={page}').get_json() for page in (1, 2, 3)]
            self.assertEqual((first['total'], len(first['items']), first['has_more']), (12, 10, True))
            self.assertEqual((second['total'], len(second['items']), second['has_more']), (12, 2, False))
            self.assertEqual((empty['total'], empty['items']), (12, []))
            self.assertEqual(client.get(url.replace('2026-11', '2026-10')).get_json()['total'], 0)
            self.assertEqual(client.get(url.replace('kind=scores', 'kind=invalid')).status_code, 400)
        rows, _ = performance.performance_data('all', date(2026, 11, 1), date(2026, 11, 30), None, self.member['id'])
        row = next(row for row in rows if row['staff_id'] == self.member['id'])
        self.assertEqual((row['scores'], row['active_days']), (12, 1))

    def test_performance_routes_reject_school_and_other_personal_reports(self):
        app = Flask(__name__); app.secret_key = 'test'; app.register_blueprint(routes.portal_bp)
        for user in [self.member, {**self.member, 'role': 'sekolah'}]:
            with patch.object(routes, 'current_user', return_value=user), patch.object(performance, 'current_user', return_value=user):
                client = app.test_client()
                self.assertEqual(client.get(f"/portal/staff/performance/pdf?staff_id={self.owner['id']}").status_code, 403)
                if user['role'] == 'sekolah':
                    self.assertEqual(client.get('/portal/staff/performance').status_code, 403)
                    self.assertEqual(client.get(f"/portal/staff/performance/point-details/{self.member['id']}?kind=scores").status_code, 403)

    def test_settings_database_default_is_enabled(self):
        self.cur.execute('INSERT INTO portal_team_assessment_settings (school_id) VALUES (%s) RETURNING enabled', (self.school,))
        self.assertTrue(self.cur.fetchone()['enabled'])

    def test_admin_only_stores_exclusions_and_can_restore_automatic_access(self):
        app = Flask(__name__); app.secret_key = 'test'; app.register_blueprint(routes.portal_bp)
        client = app.test_client()
        admin = {**self.owner, 'role': 'admin'}
        url = '/portal/admin/penugasan-tim'
        with patch('dashboard.auth.current_user', return_value=admin), \
                patch.object(team_routes, 'current_user', return_value=admin), \
                patch.object(team, 'list_assignments', return_value=[{'school_id': self.school}]):
            self.assertEqual(client.post(url, data={}).status_code, 302)
        self.assertIsNone(team.assignment_for(self.school, self.member))
        with self.assertRaises(PermissionError):
            team.save_field(self.draft['id'], self.room, 'note', 'No access', 0, self.member)
        with patch('dashboard.auth.current_user', return_value=admin), \
                patch.object(team_routes, 'current_user', return_value=admin), \
                patch.object(team, 'list_assignments', return_value=[{'school_id': self.school}]):
            self.assertEqual(client.post(url, data={'school_ids': str(self.school)}).status_code, 302)
        self.assertIsNotNone(team.assignment_for(self.school, self.member))
        self.cur.execute('SELECT COUNT(*) AS count FROM portal_team_assessment_settings WHERE school_id = %s', (self.school,))
        self.assertEqual(self.cur.fetchone()['count'], 0)

    def test_newest_assignment_wins_before_membership_check(self):
        self.assertEqual(team.assignment_for(self.school, self.member)['team_id'], self.team_id)
        self.assertIsNone(team.assignment_for(self.school, self.old_member))
        self.assertIsNone(team.assignment_for(self.school, self.outsider))

    def add_collaborating_team(self):
        self.cur.execute('''INSERT INTO monev_bos_assignments (team_id, school_id, period_id)
            SELECT %s, school_id, period_id FROM monev_bos_assignments
            WHERE team_id = %s AND school_id = %s''',
            (self.old_team, self.team_id, self.outsider['id']))

    def test_two_teams_share_one_card_draft_and_conflict_protection(self):
        self.add_collaborating_team()
        for user in [self.member, self.old_member]:
            assignments = [a for a in team.list_assignments(user) if a['school_id'] == self.school]
            self.assertEqual(len(assignments), 1)
            self.assertEqual(set(assignments[0]['team_ids']), {self.team_id, self.old_team})
            self.assertEqual(assignments[0]['team_name'], 'Team Test + Older Team')
            draft = team.get_or_create_draft(self.school, user)
            self.assertEqual(draft['id'], self.draft['id'])
            self.assertEqual(draft['team_name_snapshot'], 'Team Test + Older Team')
        team.save_field(self.draft['id'], self.room, 'note', 'First team', 0, self.member)
        self.assertEqual(team.state(self.draft['id'], self.old_member)['notes'][0]['notes'], 'First team')
        with self.assertRaises(team.TeamConflict):
            team.save_field(self.draft['id'], self.room, 'note', 'Stale second team', 0, self.old_member)
        team.save_field(self.draft['id'], self.room, 'note', 'Both teams', 1, self.old_member)
        self.cur.execute('DELETE FROM monev_bos_assignments WHERE team_id = %s AND school_id = %s',
                         (self.old_team, self.outsider['id']))
        self.assertFalse(team.can_access(self.old_member, self.draft, edit=True))
        self.assertTrue(team.can_access(self.member, self.draft, edit=True))

    def test_collaborating_members_are_snapshotted_and_can_reopen(self):
        self.add_collaborating_team()
        # Belonging to both teams must not duplicate the member snapshot.
        self.cur.execute('INSERT INTO monev_bos_team_members (team_id, staff_id) VALUES (%s, %s)',
                         (self.old_team, self.member['id']))
        self.assertTrue(queries.submit_assessment(self.draft['id'], actor=self.old_member))
        final = queries.get_assessment_by_id(self.draft['id'])
        self.assertEqual(set(final['team_ids_snapshot']), {self.team_id, self.old_team})
        self.assertEqual(final['team_name_snapshot'], 'Team Test + Older Team')
        self.assertEqual(sorted(m['id'] for m in final['team_members_snapshot']),
                         sorted(u['id'] for u in [self.owner, self.member, self.old_member]))
        self.assertTrue(queries.reopen_assessment(final['id']))
        reopened = queries.get_assessment_by_id(final['id'])
        self.assertTrue(team.can_access(self.member, reopened, edit=True))
        self.assertTrue(team.can_access(self.old_member, reopened, edit=True))
        self.assertIn(final['id'], [r['id'] for r in team.list_reopened_drafts(self.member)])
        self.assertIn(final['id'], [r['id'] for r in team.list_reopened_drafts(self.old_member)])
        # A newly assigned third team may edit new drafts, not this reopened result.
        self.cur.execute("INSERT INTO monev_bos_teams (name, leader_id) VALUES ('New third team', %s) RETURNING id", (self.outsider['id'],))
        new_team = self.cur.fetchone()['id']
        self.cur.execute('''INSERT INTO monev_bos_assignments (team_id, school_id, period_id)
            SELECT %s, school_id, period_id FROM monev_bos_assignments
            WHERE team_id = %s AND school_id = %s''', (new_team, self.team_id, self.outsider['id']))
        self.assertFalse(team.can_access(self.outsider, reopened, edit=True))
        self.assertTrue(queries.submit_assessment(final['id'], actor=self.old_member))
        self.cur.execute('DELETE FROM monev_bos_teams WHERE id = ANY(%s)', ([self.team_id, self.old_team],))
        final = queries.get_assessment_by_id(final['id'])
        for user in [self.owner, self.member, self.old_member]:
            self.assertTrue(team.can_access(user, final))
            self.assertIn(final['id'], [r['id'] for r in team.list_history(user)])
        self.assertFalse(team.can_access(self.outsider, final))

    def test_legacy_reopened_result_stays_limited_to_original_team(self):
        self.assertTrue(queries.submit_assessment(self.draft['id'], actor=self.member))
        self.cur.execute("UPDATE portal_assessments SET team_ids_snapshot = '{}' WHERE id = %s", (self.draft['id'],))
        self.add_collaborating_team()
        self.assertTrue(queries.reopen_assessment(self.draft['id']))
        reopened = queries.get_assessment_by_id(self.draft['id'])
        self.assertTrue(team.can_access(self.member, reopened, edit=True))
        self.assertFalse(team.can_access(self.old_member, reopened, edit=True))
        self.assertNotIn(self.draft['id'], [r['id'] for r in team.list_reopened_drafts(self.old_member)])

    def test_shared_draft_and_individual_draft_are_separate(self):
        other = team.get_or_create_draft(self.school, self.member)
        individual = queries.create_assessment(self.school, self.owner['id'])
        self.assertEqual(other['id'], self.draft['id'])
        self.assertNotEqual(individual['id'], self.draft['id'])
        self.assertIsNone(individual['period_id'])
        self.assertEqual(queries.get_active_assessment(self.school, self.owner['id'])['id'], individual['id'])

    def test_individual_assignment_card_keeps_unperiodized_draft_visible(self):
        queries.assign_staff_to_school(self.owner['id'], self.school, self.owner['id'])
        individual = queries.create_assessment(self.school, self.owner['id'])
        schools = queries.get_staff_assigned_schools(self.owner['id'], period_id=self.period_id)
        self.assertEqual(schools[0]['draft_assessment_id'], individual['id'])
        self.assertNotEqual(schools[0]['draft_assessment_id'], self.draft['id'])

    def test_member_can_save_and_stale_same_field_conflicts(self):
        version = team.save_field(self.draft['id'], self.room, f'score:{self.aspect}', 4, 0, self.member)
        self.assertEqual(version, 1)
        with self.assertRaises(team.TeamConflict):
            team.save_field(self.draft['id'], self.room, f'score:{self.aspect}', 2, 0, self.owner)
        self.assertEqual(team.state(self.draft['id'], self.owner)['scores'][0]['score'], 4)
        self.assertEqual(team.save_field(self.draft['id'], self.room, 'note', 'Independent field', 0, self.owner), 1)
        self.assertEqual(len(team.contributors(self.draft['id'])), 2)

    def test_invalid_room_aspect_and_score_cannot_be_saved(self):
        for room,field,value in [(self.room+999999,'note','bad'), (self.room,'score:99999999',3), (self.room,f'score:{self.aspect}',9)]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                team.save_field(self.draft['id'],room,field,value,0,self.member)

    def test_outsider_cannot_write_read_or_create(self):
        with self.assertRaises(PermissionError):
            team.save_field(self.draft['id'], self.room, 'note', 'forbidden', 0, self.outsider)
        with self.assertRaises(PermissionError):
            team.state(self.draft['id'], self.outsider)
        with self.assertRaises(PermissionError):
            team.get_or_create_draft(self.school, self.outsider)

    def test_presence_is_per_tab_and_expires(self):
        snapshot = team.state(self.draft['id'], self.member, 'tab-a', self.room)
        self.assertEqual(snapshot['presence'][0]['user_id'], self.member['id'])
        snapshot = team.state(self.draft['id'], self.member, 'tab-b', self.room)
        self.assertEqual(len(snapshot['presence']), 2)
        self.cur.execute("UPDATE portal_assessment_presence SET seen_at = NOW() - INTERVAL '1 minute' WHERE assessment_id = %s", (self.draft['id'],))
        self.assertEqual(team.state(self.draft['id'], self.owner)['presence'], [])

    def test_assignment_change_revokes_old_member_and_keeps_draft(self):
        self.cur.execute('DELETE FROM monev_bos_team_members WHERE team_id = %s AND staff_id = %s', (self.team_id, self.member['id']))
        self.assertFalse(team.can_access(self.member, self.draft, edit=True))
        self.assertEqual(team.get_or_create_draft(self.school, self.owner)['id'], self.draft['id'])

    def test_any_member_can_submit_to_active_period_and_snapshot_is_preserved(self):
        self.assertTrue(queries.submit_assessment(self.draft['id'], actor=self.member))
        final = queries.get_assessment_by_id(self.draft['id'])
        self.assertEqual(final['period_id'], self.period_id)
        self.assertEqual(final['submitted_by'], self.member['id'])
        self.assertTrue(final['period_locked'])
        self.cur.execute('DELETE FROM monev_bos_team_members WHERE team_id = %s', (self.team_id,))
        self.assertTrue(team.can_access(self.member, final))
        with self.assertRaises(team.TeamConflict):
            team.save_field(final['id'], self.room, 'note', 'late write', 0, self.owner)
        self.assertFalse(queries.submit_assessment(final['id'], actor=self.owner))

    def test_reopened_final_preserves_original_period_and_team_snapshot(self):
        self.assertTrue(queries.submit_assessment(self.draft['id'], actor=self.member))
        final = queries.get_assessment_by_id(self.draft['id'])
        self.assertTrue(queries.reopen_assessment(final['id']))
        self.cur.execute('UPDATE portal_assessment_periods SET is_active = FALSE WHERE id = %s', (self.period_id,))
        self.assertTrue(queries.submit_assessment(final['id'], actor=self.owner))
        resubmitted = queries.get_assessment_by_id(final['id'])
        self.assertEqual(resubmitted['period_id'], final['period_id'])
        self.assertEqual(resubmitted['team_members_snapshot'], final['team_members_snapshot'])

    def test_final_history_survives_team_deletion(self):
        self.assertTrue(queries.submit_assessment(self.draft['id'], actor=self.member))
        final = queries.get_assessment_by_id(self.draft['id'])
        self.cur.execute('DELETE FROM monev_bos_teams WHERE id = %s', (self.team_id,))
        for user in [self.member, self.owner]:
            self.assertTrue(team.can_access(user, final))
            self.assertFalse(team.can_access(user, final, edit=True))
            self.assertIn(final['id'], [row['id'] for row in team.list_history(user)])
        self.assertFalse(team.can_access(self.outsider, final))

    def test_final_history_survives_leader_and_membership_change(self):
        self.assertTrue(queries.submit_assessment(self.draft['id'], actor=self.owner))
        final = queries.get_assessment_by_id(self.draft['id'])
        self.cur.execute('UPDATE monev_bos_teams SET leader_id = %s WHERE id = %s', (self.outsider['id'], self.team_id))
        self.cur.execute('DELETE FROM monev_bos_team_members WHERE team_id = %s', (self.team_id,))
        for user in [self.owner, self.member]:
            self.assertTrue(team.can_access(user, final))
            self.assertIn(final['id'], [row['id'] for row in team.list_history(user)])
        self.assertFalse(team.can_access(self.outsider, final))

    def test_live_state_post_requires_csrf_and_rejects_invalid_payload(self):
        from flask_wtf import CSRFProtect
        from flask_wtf.csrf import generate_csrf
        app = Flask(__name__); app.secret_key = 'test'; app.register_blueprint(routes.portal_bp)
        CSRFProtect(app)
        app.add_url_rule('/token', 'token', lambda: generate_csrf())
        client = app.test_client()
        token = client.get('/token').get_data(as_text=True)
        url = f'/portal/assessment/{self.draft["id"]}/team-state'
        with patch.object(routes,'current_user',return_value=self.member), patch.object(team_routes,'current_user',return_value=self.member):
            self.assertEqual(client.post(url,json={'client_id':'tab'}).status_code,400)
            response = client.post(url,json={'client_id':'tab','school_room_id':self.room},headers={'X-CSRFToken':token})
            self.assertEqual(response.status_code,200)
            self.assertEqual(client.post(url,json=['invalid'],headers={'X-CSRFToken':token}).status_code,400)

    def test_reopen_approval_preserves_another_shared_draft(self):
        self.assertTrue(queries.submit_assessment(self.draft['id'], actor=self.owner))
        request = queries.create_reopen_request(self.draft['id'], self.owner['id'])
        other = team.get_or_create_draft(self.school, self.member)
        self.assertTrue(team.approve_reopen(self.draft['id'], request['id'], self.owner['id'], None))
        self.assertEqual(queries.get_assessment_by_id(self.draft['id'])['status'], 'draft')
        self.assertEqual(queries.get_assessment_by_id(other['id'])['status'], 'draft')
        self.assertTrue(queries.get_assessment_by_id(self.draft['id'])['period_locked'])
        self.assertEqual(queries.get_latest_reopen_request(self.draft['id'])['status'], 'approved')

    def test_no_active_period_blocks_final_and_keeps_draft(self):
        self.cur.execute('UPDATE portal_assessment_periods SET is_active = FALSE WHERE id = %s', (self.period_id,))
        with self.assertRaises(ValueError):
            queries.submit_assessment(self.draft['id'], actor=self.owner)
        self.assertEqual(queries.get_assessment_by_id(self.draft['id'])['status'], 'draft')

    def test_active_period_changes_at_final_not_draft_creation(self):
        self.cur.execute('UPDATE portal_assessment_periods SET is_active = FALSE WHERE id = %s', (self.period_id,))
        self.cur.execute("INSERT INTO portal_assessment_periods (name, start_date, end_date, is_active) VALUES ('Next test period', '2026-12-01', '2026-12-31', TRUE) RETURNING id")
        new_period = self.cur.fetchone()['id']
        with self.assertRaises(ValueError):
            queries.submit_assessment(self.draft['id'], actor=self.owner, expected_period_id=self.period_id)
        self.assertTrue(queries.submit_assessment(self.draft['id'], actor=self.owner, expected_period_id=new_period))
        self.assertEqual(queries.get_assessment_by_id(self.draft['id'])['period_id'], new_period)

    def test_multiple_final_results_and_mode_statistics(self):
        ids=[]
        for user in [self.owner, self.member]:
            draft=team.get_or_create_draft(self.school,user)
            self.assertTrue(queries.submit_assessment(draft['id'],actor=user));ids.append(draft['id'])
        individual=queries.create_assessment(self.school,self.owner['id'])
        self.assertTrue(queries.submit_assessment(individual['id'],actor=self.owner))
        self.assertNotEqual(ids[0],ids[1])
        app=Flask(__name__)
        for mode,count in [('team',2),('individual',1),('all',3)]:
            with app.test_request_context('/?assessment_mode='+mode):
                stats=queries.fetch_portal_stats(period_id=self.period_id)
                self.assertEqual(stats['assessments']['submitted'],count)
                exported=queries.fetch_export_data(group_by='staff', period_id=self.period_id)
                self.assertEqual(sum(r['Jumlah Penilaian'] for r in exported), count)
                if mode == 'team':
                    self.assertEqual(len(exported), 1)
                exported_school=queries.fetch_export_data(group_by='school', period_id=self.period_id)
                self.assertEqual(exported_school[0]['Jumlah Penilaian'], count)
                recent=queries.list_recent_assessments(period_id=self.period_id)
                self.assertEqual(len(recent),1) # one latest result per school in the existing overview

    def test_photo_conflict_and_actual_uploader(self):
        photo=queries.save_assessment_photo(self.draft['id'],self.room,'uploads/portal/test.jpg',actor=self.member,base_version=0)
        with self.assertRaises(team.TeamConflict):
            queries.save_assessment_photo(self.draft['id'],self.room,'uploads/portal/other.jpg',actor=self.owner,base_version=0)
        self.assertEqual(queries.get_assessment_photos(self.draft['id'])[0]['uploader_email'],self.member['email'])
        self.assertTrue(queries.delete_photo(photo['id'],self.draft['id'],self.room,actor=self.owner,base_version=1))

    def test_score_api_requires_team_membership_and_versions(self):
        app=Flask(__name__);app.secret_key='test';app.register_blueprint(routes.portal_bp)
        client=app.test_client()
        payload={'assessment_id':self.draft['id'],'school_room_id':self.room,'aspect_id':self.aspect,'score':4,'base_version':0}
        with patch.object(routes,'current_user',return_value=self.member):
            response=client.post(f'/portal/assess/{self.school}/score',json=payload)
            self.assertEqual(response.status_code,200,response.get_data(as_text=True))
            response=client.post(f'/portal/assess/{self.school}/score',json=payload)
            self.assertEqual(response.status_code,409)
        with patch.object(routes,'current_user',return_value=self.outsider):
            self.assertEqual(client.post(f'/portal/assess/{self.school}/score',json=payload).status_code,403)


if __name__=='__main__':
    unittest.main()
