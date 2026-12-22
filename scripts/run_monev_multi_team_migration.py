"""Apply the MONEV BOS multi-team migration using the deployment DB config."""

import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))

from dashboard.db_access import get_cursor


def run_migration():
    migration = PROJECT_ROOT / "dashboard/migrations/065_monev_multi_team_assignments.sql"
    with get_cursor(commit=True) as cursor:
        cursor.execute("SET LOCAL lock_timeout = '10s'")
        cursor.execute(migration.read_text(encoding="utf-8"))
    print("Migrasi berhasil: satu sekolah dapat ditugaskan ke beberapa tim pada periode yang sama.")


if __name__ == "__main__":
    run_migration()
