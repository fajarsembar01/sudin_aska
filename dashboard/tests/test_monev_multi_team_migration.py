"""Run with MONEV_MIGRATION_TEST_DSN pointing to a disposable PostgreSQL DB."""

import os
from pathlib import Path
import unittest

import psycopg2


@unittest.skipUnless(os.getenv("MONEV_MIGRATION_TEST_DSN"), "Requires disposable PostgreSQL DB")
class MultiTeamMigrationTests(unittest.TestCase):
    def test_legacy_restrictions_and_repeat_application(self):
        migration = (Path(__file__).resolve().parents[1] / "migrations" /
                     "065_monev_multi_team_assignments.sql").read_text()
        variants = [
            "UNIQUE (school_id, period_id)",
            "CONSTRAINT monev_bos_assignments_school_id_period_id_uniq UNIQUE (school_id, period_id)",
            "CONSTRAINT custom_legacy_name UNIQUE (period_id, school_id)",
            None,
            "UNIQUE (team_id, school_id, period_id)",
        ]
        for rule in variants:
            with self.subTest(rule=rule):
                connection = psycopg2.connect(os.environ["MONEV_MIGRATION_TEST_DSN"])
                try:
                    with connection.cursor() as cursor:
                        # pg_temp shadows any real application table. All writes roll back.
                        cursor.execute("""
                            CREATE TEMP TABLE monev_bos_assignments (
                                id SERIAL PRIMARY KEY, team_id INT NOT NULL,
                                school_id INT NOT NULL, period_id INT NOT NULL
                            )
                        """)
                        if rule:
                            cursor.execute("ALTER TABLE monev_bos_assignments ADD " + rule)
                        else:
                            cursor.execute("""CREATE UNIQUE INDEX idx_monev_bos_assignments_school_period
                                              ON monev_bos_assignments (school_id, period_id)""")
                        cursor.execute("INSERT INTO monev_bos_assignments (team_id, school_id, period_id) VALUES (1, 10, 20) RETURNING id")
                        original_id = cursor.fetchone()[0]
                        cursor.execute(migration)
                        cursor.execute(migration)
                        cursor.execute("""
                            INSERT INTO monev_bos_assignments (team_id, school_id, period_id)
                            VALUES (2, 10, 20), (2, 10, 20)
                            ON CONFLICT (team_id, school_id, period_id) DO NOTHING
                        """)
                        cursor.execute("SELECT id, team_id FROM monev_bos_assignments ORDER BY team_id")
                        rows = cursor.fetchall()
                        self.assertEqual(len(rows), 2)
                        self.assertEqual(rows[0], (original_id, 1))
                        self.assertEqual(rows[1][1], 2)
                        cursor.execute("DELETE FROM monev_bos_assignments WHERE id = %s", (original_id,))
                        cursor.execute("SELECT team_id FROM monev_bos_assignments")
                        self.assertEqual(cursor.fetchall(), [(2,)])
                finally:
                    connection.rollback()
                    connection.close()


if __name__ == "__main__":
    unittest.main()
