import unittest
from unittest.mock import patch

from flask import Flask

from dashboard.portal import routes


class SchoolProfileModalSaveTests(unittest.TestCase):
    def setUp(self):
        self.app = Flask(__name__)
        self.app.secret_key = "test-only"
        self.app.register_blueprint(routes.portal_bp)
        self.client = self.app.test_client()
        self.profile = {
            "alamat": "Jl. Sekolah No. 1",
            "kelurahan_id": "1",
            "gmaps_url": "https://maps.app.goo.gl/example",
            "rt": "001",
            "rw": "002",
            "postal_code": "14110",
            "student_count": "100",
            "inclusion_student_count": "0",
            "empty_seats_by_grade": '{"1":0,"2":0,"3":0,"4":0,"5":0,"6":0}',
            "rombel_count": "6",
            "teacher_count": "10",
            "staff_count": "2",
            "school_phone": "02112345678",
            "coordinator_phone": "081234567890",
            "cs_email": "sekolah@example.com",
            "headmaster_name": "Kepala Sekolah",
            "headmaster_nip": "-",
        }

    def test_modal_payload_saves_and_updates_session(self):
        with self.client.session_transaction() as session:
            session["user"] = {"id": 12, "role": "sekolah"}
        with patch.object(routes, "current_user", return_value={"id": 12, "role": "sekolah"}), \
             patch.object(routes, "_fetch_user_school", return_value={"id": 7, "jenjang": "SD"}), \
             patch.object(routes, "_save_school_profile") as save:
            response = self.client.post("/portal/api/sekolah/profile", json=self.profile)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json["success"])
        self.assertEqual(save.call_args.args[0], 7)
        self.assertEqual(save.call_args.args[1]["headmaster_nip"], "-")
        with self.client.session_transaction() as session:
            self.assertEqual(session["user"]["whatsapp_number"], "081234567890")

    def test_missing_headmaster_fields_returns_specific_errors(self):
        incomplete = {key: value for key, value in self.profile.items()
                      if key not in {"headmaster_name", "headmaster_nip"}}
        with patch.object(routes, "current_user", return_value={"id": 12, "role": "sekolah"}), \
             patch.object(routes, "_fetch_user_school", return_value={"id": 7, "jenjang": "SD"}), \
             patch.object(routes, "_save_school_profile") as save:
            response = self.client.post("/portal/api/sekolah/profile", json=incomplete)

        self.assertEqual(response.status_code, 400)
        self.assertIn("Nama Kepala Sekolah wajib diisi.", response.json["errors"])
        self.assertIn("NIP Kepala Sekolah wajib diisi (ketik '-' jika belum ada NIP/Swasta).", response.json["errors"])
        save.assert_not_called()


if __name__ == "__main__":
    unittest.main()
