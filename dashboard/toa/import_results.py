"""Import a frozen TOA PostgreSQL backup into ASKA's school result archive.

Set TOA_ARCHIVE_SOURCE_DSN to a restored TOA database. Never point it at a live
database that is still changing while this import runs.
"""

from __future__ import annotations

import json
import os
import sys
import zlib
from pathlib import Path

import psycopg2
from psycopg2.extras import RealDictCursor, execute_values

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from dashboard.db_access import get_cursor  # noqa: E402
from dashboard.toa.schema import TOA_ARCHIVE_SQL  # noqa: E402


def main() -> None:
    dsn = os.environ.get("TOA_ARCHIVE_SOURCE_DSN")
    if not dsn:
        raise SystemExit("Set TOA_ARCHIVE_SOURCE_DSN to the restored TOA database")
    source = psycopg2.connect(dsn, cursor_factory=RealDictCursor)
    source.set_session(readonly=True, autocommit=True)
    last_id = 0
    imported = 0
    with get_cursor(commit=True) as target:
        target.execute(TOA_ARCHIVE_SQL)
    try:
        while True:
            with source.cursor() as cur:
                cur.execute("""
                    SELECT a.id, a.public_id, a.status, a.score, a.max_score,
                           a.submitted_at, u.name AS student_name,
                           u.student_identifier, s.npsn AS school_npsn,
                           p.title AS assessment_title
                    FROM attempts a
                    JOIN users u ON u.id = a.user_id
                    JOIN schools s ON s.id = u.school_id
                    JOIN assessments p ON p.id = a.assessment_id
                    WHERE a.id > %s AND a.status = 'submitted'
                      AND NULLIF(BTRIM(s.npsn), '') IS NOT NULL
                    ORDER BY a.id LIMIT 100
                """, (last_id,))
                attempts = [dict(row) for row in cur.fetchall()]
                if not attempts:
                    break
                ids = [row["id"] for row in attempts]
                cur.execute("""
                    SELECT aq.attempt_id, aq.position, aq.points,
                           aq.snapshot, aa.response, aa.is_correct,
                           aa.points_awarded
                    FROM attempt_question aq
                    LEFT JOIN attempt_answers aa
                      ON aa.attempt_id = aq.attempt_id
                     AND aa.question_id = aq.question_id
                    WHERE aq.attempt_id = ANY(%s)
                    ORDER BY aq.attempt_id, aq.position, aq.id
                """, (ids,))
                details = {id: [] for id in ids}
                for row in cur:
                    item = dict(row)
                    details[item.pop("attempt_id")].append(item)
            values = []
            for row in attempts:
                blob = zlib.compress(json.dumps(
                    details[row["id"]], ensure_ascii=False, default=str,
                    separators=(",", ":"),
                ).encode("utf-8"), 6)
                values.append((row["public_id"], row["school_npsn"],
                               row["student_name"], row["student_identifier"],
                               row["assessment_title"], row["status"], row["score"],
                               row["max_score"], row["submitted_at"],
                               psycopg2.Binary(blob)))
            with get_cursor(commit=True) as target:
                execute_values(target, """
                    INSERT INTO dashboard_toa_results
                      (public_id, school_npsn, student_name, student_identifier,
                       assessment_title, status, score, max_score, submitted_at,
                       detail_compressed)
                    VALUES %s
                    ON CONFLICT (public_id) DO UPDATE SET
                      school_npsn = EXCLUDED.school_npsn,
                      student_name = EXCLUDED.student_name,
                      student_identifier = EXCLUDED.student_identifier,
                      assessment_title = EXCLUDED.assessment_title,
                      status = EXCLUDED.status, score = EXCLUDED.score,
                      max_score = EXCLUDED.max_score,
                      submitted_at = EXCLUDED.submitted_at,
                      detail_compressed = EXCLUDED.detail_compressed,
                      imported_at = NOW()
                """, values)
            imported += len(values)
            last_id = ids[-1]
            print(f"Imported {imported} attempts", flush=True)
    finally:
        source.close()
    print(f"Done: {imported} results")


if __name__ == "__main__":
    main()
