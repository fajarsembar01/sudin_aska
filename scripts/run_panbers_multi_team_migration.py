"""Add the Panberss collaboration snapshot column using deployment DB config."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.db_access import get_cursor


def run_migration():
    migration = PROJECT_ROOT / "dashboard/migrations/066_panbers_multi_team_snapshot.sql"
    with get_cursor(commit=True) as cursor:
        cursor.execute("SET LOCAL lock_timeout = '10s'")
        cursor.execute(migration.read_text(encoding="utf-8"))
    print("Migrasi Panberss berhasil: identitas semua tim kolaborasi dapat disimpan.")


if __name__ == "__main__":
    run_migration()
