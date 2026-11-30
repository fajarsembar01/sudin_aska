import unittest
from unittest.mock import patch
from flask import Flask
from dashboard.monev_bos import monev_bos_bp, queries
from dashboard.monev_bos.routes import _resolve_school_report_vendor, _resolve_school_report_vendors


class RequiredVendorTests(unittest.TestCase):
    def test_empty_single_or_multiple_selection_is_rejected(self):
        with patch.object(queries, 'get_vendor_by_id') as lookup:
            for value in [None, '', ' ']:
                self.assertIn('wajib', _resolve_school_report_vendor(value)[2])
            for values in [[], [''], [' ']]:
                self.assertIn('wajib', _resolve_school_report_vendors(values)[2])
            lookup.assert_not_called()

    def test_one_or_more_pending_or_verified_vendors_are_allowed(self):
        for status in ['pending', 'verified']:
            with patch.object(queries, 'get_vendor_by_id', side_effect=lambda vendor_id: {'id': vendor_id, 'status': status}), \
                    patch.object(queries, 'get_vendor_display_name', side_effect=lambda vendor: str(vendor['id'])):
                self.assertEqual(_resolve_school_report_vendors(['1', '2', '1']), ([1, 2], ['1', '2'], None))

    def test_invalid_unknown_and_rejected_vendors_are_rejected(self):
        for value, vendor in [('abc', None), ('12', None), ('12', {'id': 12, 'status': 'rejected'})]:
            with patch.object(queries, 'get_vendor_by_id', return_value=vendor):
                self.assertIsNotNone(_resolve_school_report_vendors([value])[2])

    def test_add_and_edit_cannot_save_without_vendor_even_if_browser_validation_is_bypassed(self):
        app = Flask(__name__)
        app.secret_key = 'required-vendor-test'
        app.register_blueprint(monev_bos_bp)
        client = app.test_client()
        with client.session_transaction() as session:
            session['user'] = {'id': 12, 'role': 'sekolah'}
        with patch.object(queries, 'get_active_periods', return_value=[{'id': 7}]), \
                patch.object(queries, 'get_school_report', return_value={'id': 30, 'status': 'draft'}), \
                patch.object(queries, 'get_activity_by_id', return_value={'id': 8, 'report_id': 30, 'status': 'pending'}), \
                patch.object(queries, 'get_activity_post_links', return_value=[]), \
                patch.object(queries, 'count_valid_field_photos', return_value=0), \
                patch.object(queries, 'create_activity') as create, \
                patch.object(queries, 'update_activity') as update:
            for action in ['add_activity', 'edit_activity']:
                result = client.post('/monev-bos/sekolah/activities?period_id=7&fund_source=BOS',
                                     data={'action': action, 'activity_id': '8', 'bku_number': '0048'})
                self.assertEqual(result.status_code, 302)
                with client.session_transaction() as session:
                    self.assertTrue(any('Vendor / Narasumber wajib dipilih' in message for _, message in session['_flashes']))
            create.assert_not_called()
            update.assert_not_called()


if __name__ == '__main__':
    unittest.main()
