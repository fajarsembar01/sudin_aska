"""Translate cached GitHub commit IDs after an authorized history rewrite."""

import sys
from pathlib import Path

from psycopg2.extras import execute_values

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.db_access import get_cursor
from dashboard.pengaturan.github_performance import DEFAULT_REPOSITORY


def load_mapping(path):
    rows = []
    for line in Path(path).read_text().splitlines()[1:]:
        old, new = line.split()
        if old != new:
            rows.append((old, new))
    if len(rows) < 400 or len({old for old, _ in rows}) != len(rows):
        raise ValueError("Pemetaan riwayat tidak lengkap atau mengandung duplikat.")
    return rows


def reconcile(path):
    mapping = load_mapping(path)
    with get_cursor(commit=True) as cur:
        cur.execute("SET LOCAL lock_timeout = '10s'")
        cur.execute("""CREATE TEMP TABLE rewrite_map (
            old_sha TEXT PRIMARY KEY, new_sha TEXT UNIQUE NOT NULL
        ) ON COMMIT DROP""")
        execute_values(cur, "INSERT INTO rewrite_map (old_sha, new_sha) VALUES %s", mapping)
        cur.execute("""SELECT COUNT(*) AS count FROM github_admin_commits c
            JOIN rewrite_map m ON m.old_sha = c.commit_sha
            WHERE c.repository = %s""", (DEFAULT_REPOSITORY,))
        matched = cur.fetchone()["count"]
        cur.execute("""DELETE FROM github_admin_commits old
            USING rewrite_map m
            WHERE old.repository = %s AND old.commit_sha = m.old_sha
              AND EXISTS (SELECT 1 FROM github_admin_commits newer
                          WHERE newer.repository = old.repository
                            AND newer.commit_sha = m.new_sha)""", (DEFAULT_REPOSITORY,))
        duplicates = cur.rowcount
        cur.execute("""UPDATE github_admin_commits c
            SET commit_sha = m.new_sha,
                commit_url = 'https://github.com/' || c.repository || '/commit/' || m.new_sha
            FROM rewrite_map m
            WHERE c.repository = %s AND c.commit_sha = m.old_sha""", (DEFAULT_REPOSITORY,))
        updated = cur.rowcount
        cur.execute("""SELECT COUNT(*) AS count FROM github_admin_commits c
            JOIN rewrite_map m ON m.old_sha = c.commit_sha
            WHERE c.repository = %s""", (DEFAULT_REPOSITORY,))
        remaining = cur.fetchone()["count"]
        if remaining or matched != updated + duplicates:
            raise RuntimeError("Pemetaan commit belum lengkap; transaksi dibatalkan.")
    print(f"Riwayat dashboard: {updated} SHA diperbarui, {duplicates} duplikat dihapus, {remaining} SHA lama tersisa.")


if __name__ == "__main__":
    reconcile(sys.argv[1])
