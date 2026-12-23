"""School-scoped, read-only TOA result archive."""

from __future__ import annotations

import io
import json
import os
import zlib
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
from urllib.error import URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

from flask import Blueprint, abort, current_app, jsonify, render_template, request, send_file, send_from_directory, url_for

from dashboard.auth import current_user, role_required
from dashboard.db_access import get_cursor
from dashboard.toa.sso import sso_ready
from .formatting import format_stimulus
toa_bp = Blueprint("toa", __name__, url_prefix="/toa", template_folder="templates")

SORT_COLUMNS = {
    "paket": "assessment_title",
    "nama": "student_name",
    "identitas": "student_identifier",
    "nilai": "score",
    "persen": "(score * 100 / NULLIF(max_score, 0))",
    "selesai": "submitted_at",
}


def _school_npsn() -> str:
    user = current_user()
    with get_cursor() as cur:
        cur.execute("""
            SELECT s.npsn FROM dashboard_users u
            JOIN portal_schools s ON s.id = u.school_id
            WHERE u.id = %s AND u.role = 'sekolah'
              AND COALESCE(u.account_status, 'approved') = 'approved'
              AND s.active IS TRUE
        """, (user["id"],))
        school = cur.fetchone()
    npsn = str(school[0] if school else "").strip()
    if not npsn:
        abort(403)
    return npsn


def _find_result(public_id: str, npsn: str) -> dict:
    with get_cursor() as cur:
        cur.execute("""
            SELECT public_id, student_name, student_identifier, assessment_title,
                   status, score, max_score, submitted_at, detail_compressed,
                   ROUND(score * 100 / NULLIF(max_score, 0), 1) AS percentage
            FROM dashboard_toa_results
            WHERE public_id = %s AND school_npsn = %s
        """, (public_id, npsn))
        row = cur.fetchone()
    if not row:
        abort(404)
    result = dict(row)
    result["percentage_label"] = f"{result['percentage']:g}" if result["percentage"] is not None else "—"
    result["questions"] = json.loads(zlib.decompress(bytes(result.pop("detail_compressed"))))
    return result


@toa_bp.get("/")
@role_required("sekolah")
def archive():
    npsn = _school_npsn()
    page = max(1, request.args.get("page", 1, type=int))
    search = (request.args.get("q") or "").strip()[:100]
    assessment = (request.args.get("paket") or "").strip()[:200]
    sort = request.args.get("sort", "paket")
    if sort not in SORT_COLUMNS:
        sort = "paket"
    direction = "desc" if request.args.get("dir") == "desc" else "asc"
    order = f"{SORT_COLUMNS[sort]} {direction.upper()} NULLS LAST, public_id"
    with get_cursor() as cur:
        cur.execute("""
            SELECT DISTINCT assessment_title FROM dashboard_toa_results
            WHERE school_npsn = %s ORDER BY assessment_title
        """, (npsn,))
        packages = [row[0] for row in cur.fetchall()]
        cur.execute("""
            SELECT COUNT(*) AS attempt_count,
                   COUNT(DISTINCT COALESCE(NULLIF(BTRIM(student_identifier), ''), student_name)) AS student_count,
                   COUNT(DISTINCT assessment_title) AS package_count,
                   ROUND(AVG(score * 100 / NULLIF(max_score, 0)), 1) AS average_percentage,
                   ROUND(AVG(score), 1) AS average_score,
                   MIN(max_score) AS minimum_max_score,
                   MAX(max_score) AS maximum_max_score,
                   ROUND(MIN(score * 100 / NULLIF(max_score, 0)), 1) AS lowest_percentage,
                   ROUND(MAX(score * 100 / NULLIF(max_score, 0)), 1) AS highest_percentage
            FROM dashboard_toa_results
            WHERE school_npsn = %s AND (%s = '' OR assessment_title = %s)
              AND (%s = '' OR student_name ILIKE %s OR student_identifier ILIKE %s)
        """, (npsn, assessment, assessment, search, f"%{search}%", f"%{search}%"))
        stats = dict(cur.fetchone())
        count = stats["attempt_count"]
        cur.execute("""
            SELECT public_id, student_name, student_identifier, assessment_title,
                   score, max_score, submitted_at,
                   ROUND(score * 100 / NULLIF(max_score, 0), 1) AS percentage
            FROM dashboard_toa_results
            WHERE school_npsn = %s AND (%s = '' OR assessment_title = %s)
              AND (%s = '' OR student_name ILIKE %s OR student_identifier ILIKE %s)
            ORDER BY """ + order + """
            LIMIT 50 OFFSET %s
        """, (npsn, assessment, assessment, search, f"%{search}%", f"%{search}%", (page-1)*50))
        results = [dict(row) for row in cur.fetchall()]
    for row in results:
        row["percentage_label"] = f"{row['percentage']:g}" if row["percentage"] is not None else "—"
    for key in ("average_percentage", "lowest_percentage", "highest_percentage"):
        value = stats[key]
        stats[key + "_label"] = f"{value:g}%" if value is not None else "—"
    stats["average_score_label"] = (
        f"{stats['average_score']:g} dari {stats['maximum_max_score']:g} poin"
        if stats["average_score"] is not None
        and stats["minimum_max_score"] == stats["maximum_max_score"]
        else None
    )
    return render_template("toa/archive.html", results=results,
                           packages=packages, page=page, count=count, stats=stats,
                           search=search, assessment=assessment, npsn=npsn,
                           sort=sort, direction=direction)


@toa_bp.get("/<uuid:public_id>")
@role_required("sekolah")
def result(public_id):
    result = _find_result(str(public_id), _school_npsn())
    for item in result["questions"]:
        snapshot = item.get("snapshot") or {}
        item["stimulus_html"] = format_stimulus(snapshot.get("stimulus"))
        response = item.get("response") or {}
        item["selected_ids"] = {str(id) for id in response.get("option_ids", [])}
        metadata = snapshot.get("metadata") or {}
        columns = {str(col["id"]): col.get("label", "") for col in metadata.get("matrix_columns", [])}
        answers = response.get("matrix_answers") or {}
        item["matrix_rows"] = [
            {"statement": row.get("statement", ""),
             "chosen": columns.get(str(answers.get(str(row.get("id")))), "Belum dijawab"),
             "correct": columns.get(str(row.get("correct_column_id")), "")}
            for row in metadata.get("matrix_rows", [])
        ]
    return render_template("toa/result.html", result=result)


@toa_bp.get("/unduh.xlsx")
@role_required("sekolah")
def download():
    from openpyxl import Workbook
    def safe_text(value):
        text = str(value) if value is not None else ""
        return "'" + text if text.startswith(("=", "+", "-", "@")) else text
    npsn = _school_npsn()
    search = (request.args.get("q") or "").strip()[:100]
    assessment = (request.args.get("paket") or "").strip()[:200]
    book = Workbook(write_only=True)
    sheet = book.create_sheet("Hasil TOA")
    sheet.append(["NPSN", "Paket", "Nama siswa", "Identitas siswa", "Nilai", "Nilai maksimum", "Persentase (%)", "Waktu selesai"])
    with get_cursor() as cur:
        cur.execute("""
            SELECT assessment_title, student_name, student_identifier,
                   score, max_score, submitted_at,
                   ROUND(score * 100 / NULLIF(max_score, 0), 1) AS percentage
            FROM dashboard_toa_results
            WHERE school_npsn = %s AND (%s = '' OR assessment_title = %s)
              AND (%s = '' OR student_name ILIKE %s OR student_identifier ILIKE %s)
            ORDER BY assessment_title, student_name
        """, (npsn, assessment, assessment, search, f"%{search}%", f"%{search}%"))
        for row in cur:
            sheet.append([safe_text(npsn), safe_text(row[0]), safe_text(row[1]),
                          safe_text(row[2]), float(row[3]) if row[3] is not None else None,
                          float(row[4]) if row[4] is not None else None,
                          float(row[6]) if row[6] is not None else None,
                          str(row[5]) if row[5] is not None else ""])
    output = io.BytesIO()
    book.save(output)
    output.seek(0)
    return send_file(output, as_attachment=True, download_name="hasil-toa.xlsx",
                     mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")


@toa_bp.get("/status")
@role_required("sekolah")
def status():
    _school_npsn()
    available = False
    if sso_ready():
        start = urlsplit(current_app.config["TOA_SSO_START_URL"])
        health_url = f"{start.scheme}://{start.netloc}/up"
        try:
            with urlopen(Request(health_url, method="GET"), timeout=3) as response:
                available = response.status == 200
        except (OSError, URLError):
            available = False
    return jsonify(available=available, url=url_for("toa_sso.launch") if available else None,
                   shutdown_message=datetime.now(ZoneInfo("Asia/Jakarta")).date().isoformat() >= "2026-12-29")


@toa_bp.get("/media/<path:filename>")
@role_required("sekolah")
def media(filename):
    _school_npsn()
    root = current_app.config.get("TOA_ARCHIVE_MEDIA_DIR") or os.getenv("TOA_ARCHIVE_MEDIA_DIR") or Path(__file__).resolve().parents[2] / "data" / "toa"
    return send_from_directory(Path(root) / "public", filename)
