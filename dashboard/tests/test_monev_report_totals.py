import unittest
from decimal import Decimal
from unittest.mock import patch, MagicMock

from flask import Flask, render_template
from jinja2 import ChoiceLoader, DictLoader

from dashboard.monev_bos import monev_bos_bp, queries
from dashboard.monev_bos.report_totals import activity_input_progress, parse_report_totals


class ReportTotalsTests(unittest.TestCase):
    def setUp(self):
        self.data = {"bosp_amount": "1.250.000", "bop_amount": "0",
                     "bosp_activity_count": "10", "bop_activity_count": "0"}
        self.app = Flask(__name__)
        self.app.secret_key = "report-totals-test"
        self.app.register_blueprint(monev_bos_bp)
        self.app.jinja_loader = ChoiceLoader([
            DictLoader({"monev_bos/base_monev_bos.html":
                        "{% for category, message in get_flashed_messages(with_categories=true) %}{{ message }}{% endfor %}"
                        "{% block monev_bos_content %}{% endblock %}"
                        "{% include 'monev_bos/sekolah/_required_activity_counts.html' %}"}),
            self.app.jinja_loader,
        ])
        self.app.jinja_env.globals["csrf_token"] = lambda: "test"
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session["user"] = {"id": 12, "role": "sekolah"}
        self.report = {"id": 30, "school_id": 12, "status": "draft",
                       "bosp_receipt_amount": Decimal("1250000"), "bop_receipt_amount": 0,
                       "bosp_activity_count": 10, "bop_activity_count": 0}
        for name, value in [("get_active_periods", [{"id": 7, "tw": 1, "year": 2026}]),
                            ("get_school_report", self.report)]:
            patcher = patch.object(queries, name, return_value=value)
            patcher.start()
            self.addCleanup(patcher.stop)
        missing_patcher = patch.object(queries, "list_school_reports_missing_activity_counts", return_value=[])
        self.missing = missing_patcher.start()
        self.addCleanup(missing_patcher.stop)
        self.save = patch.object(queries, "save_school_report_receipts")
        self.save_mock = self.save.start()
        self.addCleanup(self.save.stop)
        self.url = "/monev-bos/sekolah/report?period_id=7"
        self.activities_url = "/monev-bos/sekolah/activities?period_id=7&fund_source=BOS"

    def test_localized_amounts_and_explicit_zero_are_saved_with_both_counts(self):
        self.assertEqual(parse_report_totals(self.data), (Decimal("1250000"), Decimal("0"), 10, 0))
        response = self.client.post(self.url, data=self.data)
        self.assertEqual(response.status_code, 302)
        self.assertIn("/sekolah/funds", response.location)
        self.save_mock.assert_called_once_with(12, 7, Decimal("1250000"), Decimal("0"), 10, 0)

    def test_missing_blank_and_invalid_fields_do_not_save(self):
        for field in self.data:
            for value in [None, "", " ", "-1", "abc"]:
                with self.subTest(field=field, value=value):
                    data = dict(self.data)
                    if value is None:
                        data.pop(field)
                    else:
                        data[field] = value
                    self.assertEqual(self.client.post(self.url, data=data).status_code, 400)
        for field, value in [("bosp_activity_count", "1.5"), ("bop_activity_count", "2,5"),
                             ("bop_activity_count", "2147483648"), ("bosp_amount", "NaN"),
                             ("bop_amount", "Infinity"), ("bosp_amount", "10000000000000")]:
            with self.subTest(field=field, value=value):
                self.assertEqual(self.client.post(self.url, data={**self.data, field: value}).status_code, 400)
        self.save_mock.assert_not_called()

    def test_form_starts_blank_and_preserves_input_after_validation_error(self):
        with patch.object(queries, "get_school_report", return_value=None):
            html = self.client.get(self.url).get_data(as_text=True)
            self.assertEqual(html.count('value=""'), 4)
            self.assertEqual(html.count('required'), 4)
            html = self.client.post(self.url, data={**self.data, "bop_activity_count": ""}).get_data(as_text=True)
            self.assertIn('value="1.250.000"', html)
            self.assertIn('value="10"', html)
            self.assertIn("Total kegiatan BOP wajib diisi", html)

    def test_activity_modal_update_validates_and_saves_both_funds(self):
        response = self.client.post(self.activities_url, data={**self.data, "action": "update_receipts"})
        self.assertEqual(response.status_code, 302)
        self.save_mock.assert_called_once_with(12, 7, Decimal("1250000"), Decimal("0"), 10, 0)
        self.save_mock.reset_mock()
        data = {**self.data, "action": "update_receipts"}
        data.pop("bop_activity_count")
        response = self.client.post(self.activities_url, data=data)
        self.assertIn("/sekolah/report", response.location)
        self.save_mock.assert_not_called()

    def test_locked_report_totals_cannot_be_changed(self):
        self.report["status"] = "submitted"
        for url in [self.url, self.activities_url]:
            self.assertEqual(self.client.post(url, data={**self.data, "action": "update_receipts"}).status_code, 302)
        self.save_mock.assert_not_called()

    def test_legacy_report_requires_declared_counts_before_submission(self):
        self.report["bop_activity_count"] = None
        with patch.object(queries, "submit_school_report") as submit:
            response = self.client.post(self.activities_url, data={"action": "submit_report"})
            self.assertIn("/sekolah/report", response.location)
            submit.assert_not_called()
            self.report["bop_activity_count"] = 0
            self.assertEqual(self.client.post(self.activities_url, data={"action": "submit_report"}).status_code, 302)
            submit.assert_called_once_with(30)

    def test_completion_distinguishes_missing_matching_excess_and_unknown(self):
        activities = [{"fund_source": "BOS"}, {"fund_source": "BOS"}, {"fund_source": "BOP"}]
        for expected, text in [(3, "Kurang 1 kegiatan"), (2, "Jumlah sesuai"),
                               (1, "Melebihi total 1 kegiatan"), (None, "Total kegiatan belum diisi")]:
            with self.subTest(expected=expected), self.app.test_request_context():
                progress = activity_input_progress({"bosp_activity_count": expected, "bop_activity_count": 1}, activities)
                self.assertEqual(progress[0]["entered"], 2)
                self.assertEqual(progress[1]["difference"], 0)
                html = render_template("monev_bos/_activity_completion.html", activity_completion=progress)
                self.assertIn(text, html)
        self.assertEqual(activity_input_progress({"bosp_activity_count": 0}, [])[0]["difference"], 0)

    def test_popup_remains_until_all_legacy_reports_have_counts(self):
        self.missing.return_value = [
            {"id": 30, "year": 2024, "tw": 4, "bosp_activity_count": None, "bop_activity_count": 0},
            {"id": 31, "year": 2025, "tw": 1, "bosp_activity_count": None, "bop_activity_count": None},
        ]
        html = self.client.get(self.url).get_data(as_text=True)
        self.missing.assert_called_with(12)
        self.assertIn('id="requiredActivityCountsModal"', html)
        self.assertIn('data-bs-backdrop="static"', html)
        self.assertIn('data-bs-keyboard="false"', html)
        self.assertIn('event.preventDefault()', html)
        self.assertIn('Ada 2 laporan', html)
        self.assertIn('Tahun 2024', html)
        self.assertIn('/reports/30/complete-activity-counts', html)
        self.assertNotIn('data-bs-dismiss="modal"', html)
        self.missing.return_value = [self.missing.return_value[1]]
        self.assertIn('/reports/31/complete-activity-counts', self.client.get(self.url).get_data(as_text=True))
        self.missing.return_value = []
        self.assertNotIn('id="requiredActivityCountsModal"', self.client.get(self.url).get_data(as_text=True))

    def test_backfill_allowed_for_closed_reports_and_preserves_existing_counts(self):
        url = "/monev-bos/sekolah/reports/30/complete-activity-counts"
        for status in ["draft", "submitted", "in_review", "completed", "completed_with_notes", "needs_revision"]:
            with self.subTest(status=status):
                report = {**self.report, "status": status, "bosp_activity_count": None}
                with patch.object(queries, "get_report_by_id", return_value=report), \
                        patch.object(queries, "fill_missing_school_activity_counts") as fill:
                    result = self.client.post(url, data={"bosp_activity_count": "8", "bop_activity_count": "999"},
                                              headers={"Accept": "application/json"})
                    self.assertEqual(result.status_code, 200)
                    self.assertTrue(result.json["success"])
                    fill.assert_called_once_with(30, 12, 8, 0)
        self.save_mock.assert_not_called()

    def test_backfill_missing_invalid_or_foreign_report_is_rejected(self):
        url = "/monev-bos/sekolah/reports/30/complete-activity-counts"
        with patch.object(queries, "get_report_by_id", return_value={**self.report, "bosp_activity_count": None}), \
                patch.object(queries, "fill_missing_school_activity_counts") as fill:
            for value in [None, "", "-1", "1.5", "NaN", "2147483648"]:
                result = self.client.post(url, data={} if value is None else {"bosp_activity_count": value},
                                          headers={"Accept": "application/json"})
                self.assertEqual(result.status_code, 400)
                self.assertFalse(result.json["success"])
            fill.assert_not_called()
        for report, status in [(None, 404), ({**self.report, "school_id": 99}, 403)]:
            with patch.object(queries, "get_report_by_id", return_value=report), \
                    patch.object(queries, "fill_missing_school_activity_counts") as fill:
                self.assertEqual(self.client.post(url, headers={"Accept": "application/json"}).status_code, status)
                fill.assert_not_called()

    def test_backfill_requires_school_session_and_csrf(self):
        from flask_wtf.csrf import CSRFProtect
        CSRFProtect(self.app)
        self.app.config["WTF_CSRF_ENABLED"] = False
        url = "/monev-bos/sekolah/reports/30/complete-activity-counts"
        with self.client.session_transaction() as session:
            session.clear()
        self.assertEqual(self.client.post(url, headers={"Accept": "application/json"}).status_code, 401)
        with self.client.session_transaction() as session:
            session["user"] = {"id": 12, "role": "sekolah"}
        self.app.config["WTF_CSRF_ENABLED"] = True
        with patch.object(queries, "fill_missing_school_activity_counts") as fill:
            self.assertEqual(self.client.post(url, data=self.data).status_code, 400)
            fill.assert_not_called()

    def test_other_roles_do_not_receive_required_popup(self):
        from dashboard.monev_bos.routes import _required_school_activity_totals
        for role in ["staff", "admin"]:
            with self.app.test_request_context():
                from flask import session
                session["user"] = {"id": 99, "role": role}
                self.assertEqual(_required_school_activity_totals(), {"reports_missing_activity_counts": []})
        self.missing.assert_not_called()

    def test_backfill_query_only_fills_null_counts_for_owned_report(self):
        cursor = MagicMock()
        context = MagicMock()
        context.__enter__.return_value = cursor
        with patch.object(queries, "get_cursor", return_value=context):
            queries.fill_missing_school_activity_counts(30, 12, 8, 0)
        sql, params = cursor.execute.call_args.args
        self.assertIn("COALESCE(bosp_activity_count, %s)", sql)
        self.assertIn("COALESCE(bop_activity_count, %s)", sql)
        self.assertIn("WHERE id = %s AND school_id = %s", sql)
        self.assertNotIn("receipt_amount", sql)
        self.assertNotIn("status =", sql)
        self.assertEqual(params, (8, 0, 30, 12))


if __name__ == "__main__":
    unittest.main()
