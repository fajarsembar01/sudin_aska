"""School homepage access, template and PostgreSQL gallery behavior."""

import os
import unittest
from contextlib import contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import patch

from dashboard import create_app
from dashboard.daftar_tamu import queries as guest_queries
from dashboard.db_access import get_cursor
from dashboard.portal import queries, routes


class SchoolHomeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with patch.dict(os.environ, {"ASKA_DASHBOARD_AUTO_INIT": "0"}):
            cls.app = create_app()
        cls.app.config.update(TESTING=True, SECRET_KEY="test")

    def setUp(self):
        self.client = self.app.test_client()
        with self.client.session_transaction() as session:
            session["user"] = {"id": 5, "role": "sekolah", "phone": "08123"}

    def test_school_data_and_only_own_galleries(self):
        school = {
            "id": 9, "name": "SD Contoh", "npsn": "00012345",
            "metadata": {"headmaster_name": "Ibu Ani", "coordinator_phone": "081234"},
        }
        room = {"photo_path": "uploads/portal/a.jpg", "room_name": "Ruang A",
                "room_score_pct": Decimal("87.5"), "assessment_count": 2}
        visit = {"photo_path": "uploads/portal/daftar_tamu/f.jpg", "guest_name": "Budi, S.Pd.",
                 "captured_at": datetime(2026, 7, 31, 18, tzinfo=timezone.utc)}
        with patch.object(routes, "_fetch_user_school", return_value=school), \
             patch("dashboard.hospitality.queries.fetch_guestbook_review_rating_distribution",
                   return_value=[{"rating": 5, "total": 81}, {"rating": 4, "total": 9}]) as rating, \
             patch.object(routes, "fetch_school_room_highlights", return_value=[room]) as rooms, \
             patch.object(routes, "fetch_school_sudin_highlights", return_value=[visit]) as visits, \
             patch.dict(self.app.template_context_processors, {None: [], "portal": []}):
            response = self.client.get("/portal/sekolah?school_id=77")
        self.assertEqual(response.status_code, 200)
        rating.assert_called_once_with(school_id=9)
        rooms.assert_called_once_with(9)
        visits.assert_called_once_with(9)
        html = response.get_data(as_text=True)
        for value in ("SD Contoh", "Ibu Ani", "wa.me/6281234", "/buku-tamu/00012345",
                      "Ruang A", "87,5", "Budi, S.Pd.", "1 Agustus 2026", 'data-dialog="headmaster"'):
            self.assertIn(value, html)
        self.assertEqual(html.count('class="panel app"'), 7)
        self.assertNotIn("/100", html)
        self.assertIn("4,9</strong>", html)
        self.assertIn("90 ulasan", html)
        self.assertIn("guestbook-reviews?review_status=completed", html)

    def test_hospitality_badge_uses_public_top_ten(self):
        school = {"id": 9, "name": "SD Al-Amin & Co.", "npsn": "00012345", "metadata": {}}
        with patch.object(routes, "_fetch_user_school", return_value=school), \
             patch.object(routes, "_school_gallery", return_value=[]), \
             patch("dashboard.hospitality.queries.fetch_guestbook_review_rating_distribution") as ratings, \
             patch("dashboard.hospitality.queries.fetch_guestbook_review_top_schools") as top, \
             patch.dict(self.app.template_context_processors, {None: [], "portal": []}):
            for count, position in [(300, 1), (310, 10), (310, 11), (299, 1)]:
                with self.subTest(count=count, position=position):
                    ratings.return_value = [{"rating": 5, "total": count}]
                    top.reset_mock()
                    top.return_value = [
                        {"school_id": 9 if i == position else 100 + i} for i in range(1, 11)
                    ]
                    html = self.client.get("/portal/sekolah").get_data(as_text=True)
                    if count < 300:
                        top.assert_not_called()
                    else:
                        top.assert_called_once_with(limit=10, min_reviews=300)
                    if count >= 300 and position <= 10:
                        self.assertIn(f"#{position} · Top 10 Hospitality", html)
                        self.assertIn(
                            'href="https://sudindikju2.com/#hospitality:~:text=SD%20Al%2DAmin%20%26%20Co.'
                            '&amp;text=Minimum%20review%20selesai"', html
                        )
                    else:
                        self.assertNotIn("https://sudindikju2.com/#hospitality", html)
                    self.assertIn(f"{count} ulasan", html)

    def test_school_navbar_uses_portal_controls(self):
        school = {"id": 9, "name": "SD Contoh", "logo_url": "/logo.png"}
        context = {
            "current_user": {"role": "sekolah", "full_name": "SD Contoh", "email": "sd@example.test"},
            "user_school": school,
            "user_app_notifications": {"unread_count": 5},
        }
        with patch.object(routes, "_fetch_user_school", return_value=school), \
             patch("dashboard.hospitality.queries.fetch_guestbook_review_rating_distribution", return_value=[]), \
             patch.object(routes, "_school_gallery", return_value=[]), \
             patch.dict(self.app.template_context_processors, {None: [], "portal": [lambda: context]}):
            html = self.client.get("/portal/sekolah").get_data(as_text=True)
        self.assertIn("Belum ada ulasan", html)
        for control in ("open-school-search", "school-search", "themeToggle", "userGuestbookNotifRoot", "userGuestbookNotifMarkAll",
                        "userGuestbookNotifRefresh", "areaContactModal"):
            self.assertEqual(html.count(f'id="{control}"'), 1)
        for label in ("Pengaturan Sekolah", "Ganti Password", "Bantuan", "Logout",
                      'id="userGuestbookNotifBadge" data-count="5"', "sd@example.test"):
            self.assertIn(label, html)

    def test_mobile_camera_choices_respect_monev_profile(self):
        school = {"id": 9, "name": "SD Contoh", "metadata": {"headmaster_name": "Ibu Ani"}}
        with patch.object(routes, "_fetch_user_school", return_value=school), \
             patch.object(routes, "_school_guest_rating", return_value=None), \
             patch.object(routes, "_school_gallery", return_value=[]), \
             patch.dict(self.app.template_context_processors, {None: [], "portal": []}):
            incomplete = self.client.get("/portal/sekolah").get_data(as_text=True)
            school["metadata"]["headmaster_nip"] = "123"
            complete = self.client.get("/portal/sekolah").get_data(as_text=True)

        self.assertIn('href="/monev-bos/sekolah" data-dialog="headmaster"', incomplete)
        self.assertIn('href="/daftar-tamu/sekolah" data-camera-start', incomplete)
        self.assertNotIn('href="/monev-bos/sekolah" data-camera-start', incomplete)
        self.assertIn('href="/monev-bos/sekolah" data-camera-start', complete)
        self.assertIn('href="/daftar-tamu/sekolah" data-camera-start', complete)
        self.assertIn('aria-controls="camera-options"', complete)
        self.assertEqual(complete.count('id="camera-options"'), 1)
        dock = complete.split('class="school-dock"', 1)[1].split('</nav>', 1)[0]
        self.assertIn('href="/daftar-tamu/sekolah"', dock)
        self.assertIn('class="panel app" href="/daftar-tamu/sekolah"', complete)
        self.assertNotIn('data-camera-start', dock)
        self.assertNotIn('/daftar-tamu/sekolah/riwayat', dock)
        self.assertEqual(dock.count('<a '), 4)
        self.assertEqual(dock.split('class="dock-camera"', 1)[0].count('<a '), 2)
        self.assertIn('href="#mini-app"', dock)
        self.assertIn('</i>App</a>', dock)
        self.assertIn('<h2>App</h2>', complete)
        self.assertNotIn('Mini App', complete)

    def test_search_shortcuts_and_role(self):
        with patch.dict(self.app.config, WTF_CSRF_ENABLED=False), \
             patch.object(routes, "_fetch_user_school", return_value={"id": 9}) as school, \
             patch("dashboard.portal.school_search.get_cursor") as cursor:
            response = self.client.post("/portal/sekolah/cari", data={
                "q": "hospitlity", "scope": "Menu", "school_id": 77,
            })
            self.assertEqual(response.json["items"][0]["title"], "Hospitality")
            self.assertTrue(response.cache_control.no_store)
            school.assert_called_once_with(5)
            self.assertTrue(all(item["is_page"] for item in response.json["items"]))
            cursor.reset_mock()
            school.reset_mock()
            blocked = self.client.post("/portal/sekolah/cari", data={"q": "monev 2026 tw 1"})
            self.assertEqual(blocked.json["items"], [])
            cursor.assert_not_called()
            with self.client.session_transaction() as session:
                session["user"] = {"id": 5, "role": "staff"}
            self.assertEqual(self.client.post("/portal/sekolah/cari").status_code, 302)
            school.assert_called_once_with(5)

    def test_calendar_windows_and_comparisons(self):
        from dashboard.portal.school_search_language import parse_intent
        today = date(2026, 1, 1)
        for query, start, end in [
            ("tamu bulan lalu", date(2025, 12, 1), date(2025, 12, 31)),
            ("tamu minggu lalu", date(2025, 12, 22), date(2025, 12, 28)),
            ("tamu februari 2024", date(2024, 2, 1), date(2024, 2, 29)),
            ("tamu 7 hari terakhir", date(2025, 12, 26), today),
        ]:
            intent = parse_intent(query, "", today=today)
            self.assertEqual((intent.start, intent.end), (start, end))
        self.assertTrue(parse_intent("tamu 31 februari", "", today=today).error)
        self.assertFalse(parse_intent("nilai toa di bawah 80", "").accepts_score(80))
        self.assertTrue(parse_intent("nilai toa maksimal 80", "").accepts_score(80))

    def test_smart_guest_answer_counts_group_once_in_wib(self):
        from dashboard.portal.school_search import search_school
        rows = [
            (name, "sudin", "approved", datetime(2026, 7, 31, 18, tzinfo=timezone.utc),
             "sudin", 1, 1, {"n": 1})
            for name in ["Tamu A", "Tamu B"]
        ]
        rows.append(("Tamu C", "web", "pending", datetime(2026, 7, 31, 16, tzinfo=timezone.utc),
                     "web", 1, 1, {"n": 1}))
        with self.app.test_request_context(), patch("dashboard.portal.school_search.get_cursor") as cursor:
            cursor.return_value.__enter__.return_value.fetchall.return_value = rows
            data = search_school("siapa yang berkunjung 1 agustus 2026", "", {"id": 9}, 5, {}, [])
            self.assertEqual(data["answer"]["title"], "1 kunjungan · 2 tamu tercatat")
            self.assertEqual(data["total"], 2)
            self.assertEqual(search_school("tamu 2026", "", {"id": 9}, 5, {}, [])["answer"]["title"],
                             "2 kunjungan · 3 tamu tercatat")
            self.assertFalse(search_school("tamu sudin ditolak 2026", "", {"id": 9}, 5, {}, [])["total"])

    def test_search_scores_synonyms_actions_and_full_aggregation(self):
        from dashboard.portal.school_search import search_school
        with self.app.test_request_context(), patch("dashboard.portal.school_search.get_cursor") as cursor:
            cursor.return_value.__enter__.return_value.fetchall.return_value = [
                (f"Toilet {n}", "Ruangan", "ruang", None, "room", n, {"score": n, "n": 2})
                for n in range(60, 85)
            ]
            data = search_school("nilai kamar mandi < 80", "", {"id": 9}, 5, {}, [])
            self.assertEqual(data["answer"]["title"], "20 ruangan · Rata-rata 69,5")
            self.assertEqual(len(data["items"]), 15)
            self.assertNotIn("meta", data["items"][0])
            data = search_school("nilai toilet tertinggi", "", {"id": 9}, 5, {}, [])
            self.assertEqual(data["items"][0]["title"], "Toilet 84")
            data = search_school("nilai toilet paling rendah", "", {"id": 9}, 5, {}, [])
            self.assertEqual(data["items"][0]["title"], "Toilet 60")
            cursor.return_value.__enter__.return_value.fetchall.return_value = []
            school = {"id": 9, "npsn": "12345678"}
            data = search_school("salin link buku tamu", "Buku Tamu", school, 5, {}, [])
            self.assertEqual(data["items"][0]["action"], "copy")
            data = search_school("download QR", "Buku Tamu", school, 5, {}, [])
            self.assertEqual(data["items"][0]["action"], "qr")

    def test_no_linked_school_does_not_query_other_schools(self):
        with patch.object(routes, "_fetch_user_school", return_value=None), \
             patch.object(routes, "fetch_school_room_highlights") as rooms, \
             patch.object(routes, "fetch_school_sudin_highlights") as visits, \
             patch.dict(self.app.template_context_processors, {None: [], "portal": []}):
            response = self.client.get("/portal/sekolah")
        self.assertIn("Akun belum terhubung", response.get_data(as_text=True))
        self.assertNotIn('class="school-dock"', response.get_data(as_text=True))
        rooms.assert_not_called()
        visits.assert_not_called()

    def test_staff_cannot_load_school_highlights(self):
        with self.client.session_transaction() as session:
            session["user"]["role"] = "staff"
            session.modified = True
        with patch.object(routes, "_fetch_user_school") as school:
            self.assertEqual(self.client.get("/portal/sekolah").status_code, 302)
        school.assert_not_called()


@unittest.skipUnless(os.getenv("SCHOOL_HOME_DB_TEST") == "1", "Requires PostgreSQL")
class SchoolGalleryQueries(unittest.TestCase):
    def test_search_ownership_and_pagination(self):
        with get_cursor() as cur:
            @contextmanager
            def cursor():
                yield cur

            cur.execute("""
                CREATE TEMP TABLE portal_rooms (id int, name text);
                CREATE TEMP TABLE portal_school_rooms (school_id int, room_id int, id serial);
                INSERT INTO portal_rooms SELECT n, 'Ruang ' || n FROM generate_series(1,17) n;
                INSERT INTO portal_school_rooms SELECT CASE WHEN n=17 THEN 77 ELSE 9 END, n
                FROM generate_series(1,17) n;
            """)
            with patch.dict(os.environ, {"ASKA_DASHBOARD_AUTO_INIT": "0"}):
                app = create_app()
            app.config.update(TESTING=True, SECRET_KEY="test", WTF_CSRF_ENABLED=False)
            client = app.test_client()
            with client.session_transaction() as session:
                session["user"] = {"id": 5, "role": "sekolah", "phone": "08123"}
            with patch.object(routes, "_fetch_user_school", return_value={"id": 9}), \
                 patch("dashboard.portal.school_search.get_cursor", cursor):
                pages = [client.post("/portal/sekolah/cari", data={
                    "q": "ruang", "scope": "PANBERSS", "page": page, "school_id": 77,
                }).json for page in (1, 2)]
            cur.connection.rollback()
        self.assertEqual(len(pages[0]["items"]), 15)
        items = [item for page in pages for item in page["items"]]
        self.assertEqual(pages[0]["total"], len(items))
        self.assertEqual(len([item for item in items if not item.get("is_page")]), 16)
        self.assertEqual({item["title"] for item in items if not item.get("is_page")},
                         {f"Ruang {n}" for n in range(1, 17)})

    def test_monev_period_pages_and_records(self):
        from dashboard.portal.school_search import search_school

        with patch.dict(os.environ, {"ASKA_DASHBOARD_AUTO_INIT": "0"}):
            app = create_app()
        with app.test_request_context(), get_cursor() as cur:
            @contextmanager
            def cursor():
                yield cur

            cur.execute("""
                CREATE TEMP TABLE monev_bos_periods (id int, year int, tw int, is_active bool);
                CREATE TEMP TABLE monev_bos_reports (id int, school_id int, period_id int);
                CREATE TEMP TABLE monev_bos_activities (id int, report_id int, fund_source text,
                    activity_name text, activity_code text, vendor_name text, item_name text,
                    bku_number text, account_code text, status text, realized_amount numeric);
                INSERT INTO monev_bos_periods VALUES (82,2026,1,true),(83,2026,3,true),
                    (84,2026,4,true),(99,2025,1,false);
                INSERT INTO monev_bos_reports VALUES (10,5,82),(11,5,83),(12,77,82),(13,77,84),(14,5,99);
                INSERT INTO monev_bos_activities (id,report_id,fund_source,activity_name,activity_code)
                    VALUES (1,10,'BOS','Buku','001'),(2,10,'BOP','Pensil','003'),
                           (3,11,'BOS','TW lain','001'),(4,12,'BOS','Akun lain','001');
                UPDATE monev_bos_activities SET realized_amount=id * 1000, status='valid';
                UPDATE monev_bos_activities SET status='invalid' WHERE id IN (1,4);
            """)

            def search(q, scope=""):
                res = search_school(q, scope, {"id": 9}, 5, {}, routes._school_cards(False))
                self.assertFalse(res["unavailable"])
                return [item["href"] for item in res["items"]]

            with patch("dashboard.portal.school_search.get_cursor", cursor):
                bos = "/monev-bos/sekolah/activities?period_id=82&fund_source=BOS"
                bop = bos.replace("BOS", "BOP")
                links = search("monev 2026 tw 1")
                self.assertEqual(links[:2], [bos, bop])
                self.assertEqual(links[4:], [bop + "#activity-2", bos + "#activity-1"])
                self.assertEqual(search("BOS triwulan I 2026", "Menu"), [bos])
                self.assertEqual(search("2026 bop TW1", "MONEV"), [bop, bop + "#activity-2"])
                self.assertEqual(search("tw1 2026 buku"), [bos + "#activity-1"])
                self.assertEqual(search("monev 2026 tw 4"), ["/monev-bos/sekolah/report?period_id=84"])
                self.assertFalse(search("monev 2025 tw 1"))
                self.assertFalse(search("monev 2026 tw 9"))
                res = search_school("berapa total realisasi BOS 2026", "", {"id": 9}, 5, {}, routes._school_cards(False))
                self.assertEqual(res["answer"]["title"], "Realisasi Rp4.000")
                self.assertEqual(res["answer"]["breakdown"][0]["href"], bos)
                self.assertEqual(res["answer"]["breakdown"][0]["amount"], "Rp1.000")
                revision = search_school("kegiatan perlu revisi", "", {"id": 9}, 5, {}, routes._school_cards(False))
                self.assertEqual(revision["answer"]["breakdown"][0]["href"], bos + "&status=invalid")
                self.assertEqual(search("kegiatan yang perlu revisi"), [bos + "#activity-1"])
                self.assertEqual(search("kegiatan sesuai TW 1 2026"), [bop + "#activity-2"])
            cur.connection.rollback()

    def test_averages_and_guest_scope(self):
        with get_cursor() as cur:
            @contextmanager
            def cursor():
                yield cur

            cur.execute("""
                CREATE TEMP TABLE portal_rooms (id int, name text);
                CREATE TEMP TABLE portal_school_rooms (id int, school_id int, room_id int);
                CREATE TEMP TABLE portal_assessments (id int, school_id int, status text, score_scale_max int);
                CREATE TEMP TABLE portal_assessment_scores (assessment_id int, school_room_id int, score int);
                CREATE TEMP TABLE portal_assessment_photos (
                    assessment_id int, school_room_id int, photo_path text, captured_at timestamp, created_at timestamp);
                INSERT INTO portal_rooms VALUES (1, 'UKS');
                INSERT INTO portal_school_rooms VALUES (1, 9, 1);
                INSERT INTO portal_assessments VALUES
                    (1,9,'submitted',3), (2,9,'verified',5), (3,9,'draft',5), (4,10,'submitted',5);
                INSERT INTO portal_assessment_scores VALUES (1,1,3),(2,1,2),(2,1,4),(3,1,0),(4,1,0);
                INSERT INTO portal_assessment_photos VALUES
                    (1,1,'first'),(1,1,'second'),(3,1,'draft'),(4,1,'another-school');
                CREATE TEMP TABLE daftar_tamu_transactions (
                    id int, school_id int, visit_at date, status text, photo_path text);
                CREATE TEMP TABLE daftar_tamu_transaction_guests (id int, transaction_id int, guest_type text, user_id int);
                CREATE TEMP TABLE dashboard_users (id int, full_name text);
                INSERT INTO dashboard_users VALUES (1,'Ana, M.Pd.'),(2,'Budi');
                INSERT INTO daftar_tamu_transactions
                    SELECT n, CASE WHEN n=9 THEN 10 ELSE 9 END, date '2026-01-01'+n,
                           CASE WHEN n=8 THEN 'pending' ELSE 'approved' END,
                           CASE WHEN n=6 THEN '5' ELSE n::text END
                    FROM generate_series(1,9) AS n;
                INSERT INTO daftar_tamu_transaction_guests
                    SELECT n,n,CASE WHEN n=7 THEN 'umum' ELSE 'sudin' END,1 FROM generate_series(1,9) AS n;
                INSERT INTO daftar_tamu_transaction_guests VALUES (10,6,'sudin',2);
            """)
            with patch.object(queries, "get_cursor", cursor), patch.object(guest_queries, "get_cursor", cursor):
                rooms = queries.fetch_school_room_highlights(9)
                visits = guest_queries.fetch_school_sudin_highlights(9)
            cur.connection.rollback()
        self.assertEqual({r["photo_path"] for r in rooms}, {"first", "second"})
        # 100 and 60 have equal weight, irrespective of photo and aspect counts.
        self.assertEqual([r["room_score_pct"] for r in rooms], [80, 80])
        self.assertEqual([v["photo_path"] for v in visits], ["5", "4", "3", "2"])
        self.assertEqual(visits[0]["guest_name"], "Ana, M.Pd.")
