"""Search the signed-in school's services and records without indexing private data."""
from __future__ import annotations

import re
import unicodedata
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from difflib import get_close_matches

from flask import current_app, url_for

from dashboard.db_access import get_cursor
from utils import format_indonesian_date, to_jakarta
from .queries import _score_pct_sql
from .school_search_language import ACTIVITY_STATUS, expand_aliases, canonical_query, parse_intent


def normalize(value):
    text = unicodedata.normalize("NFKD", str(value or "").casefold())
    return " ".join(re.findall(r"[^\W_]+", "".join(c for c in text if not unicodedata.combining(c))))


def relevance(words, title, context, *, fuzzy=False):
    name = normalize(title)
    phrase = " ".join(words)
    if not phrase:
        return 1
    if phrase == name:
        return 0
    if name.startswith(phrase):
        return 1
    if phrase in name:
        return 2
    searchable = name + " " + normalize(context)
    if all(word in searchable for word in words):
        return 3 if all(word in name for word in words) else 4
    if fuzzy and all(word in searchable or (
        word.isalpha() and len(word) >= 4 and get_close_matches(word, searchable.split(), n=1, cutoff=.78)
    ) for word in words):
        return 5
    return None


# A period is a filter, never a loose match on a vendor, BKU or activity code.
_QUARTERS = {"i": 1, "ii": 2, "iii": 3, "iv": 4,
             "satu": 1, "dua": 2, "tiga": 3, "empat": 4}
_QUARTER = re.compile(r"\b(?:tw|triwulan|kuartal|q)\s*(?:ke\s*)?(\d+|i{1,3}|iv|satu|dua|tiga|empat)\b")
_YEAR = re.compile(r"\b(?:tahun\s*|ta\s*)?(20\d{2})\b")
_FUND = re.compile(r"\b(bos|bop)\b")


def _monev_filters(text):
    quarter = _QUARTER.search(text)
    year = _YEAR.search(text)
    funds = set(_FUND.findall(text))
    tw = None
    if quarter:
        value = quarter[1]
        tw = int(value) if value.isdigit() else _QUARTERS[value]
    return dict(tw=tw, year=int(year[1]) if year else None,
                fund=next(iter(funds)).upper() if len(funds) == 1 else None)


def _shortcuts(cards, school, meta, user_id, expanded, monev_access):
    # The group also makes a page discoverable inside its service filter.
    groups = {"Try Out / TOA": "TOA", "MONEV BOS/BOP": "MONEV"}
    aliases = {"TOA": "arsip nilai siswa paket ujian", "PANBERSS": "atur kelas ruang",
               "Buku Tamu": "tambah catat tamu sudin instansi", "Laporan": "daftar formulir isi"}
    for card in cards:
        group = groups.get(card["title"], card["title"])
        yield group, card["title"], card["description"] + " " + aliases.get(group, ""), card["href"]
    yield "Menu", "Profil sekolah", " ".join(str(x or "") for x in (
        "pengaturan edit logo kepala sekolah operator whatsapp kontak telepon alamat NPSN",
        school.get("name"), school.get("npsn"), school.get("alamat"),
        meta.get("headmaster_name"), meta.get("coordinator_phone"),
    )), url_for("portal.sekolah_profile")
    yield "Menu", "Ganti password", "kata sandi akun", url_for("portal.sekolah_change_password")
    yield "PANBERSS", "Tindak lanjut PANBERSS", "tiket perbaikan ruangan", url_for("portal.sekolah_follow_ups")
    yield "Buku Tamu", "Riwayat kunjungan", "verifikasi", url_for("daftar_tamu.sekolah_riwayat")
    yield "Buku Tamu", "Buku Tamu umum dan kode QR", "barcode cetak link tautan web publik riwayat kunjungan", url_for("daftar_tamu.sekolah_public_web")
    yield "Hospitality", "Ulasan tamu umum", "rating bintang skor pelayanan", url_for("hospitality.guestbook_review_dashboard")
    yield "Laporan", "Riwayat laporan", "jawaban kiriman formulir terkirim", url_for("laporan.sekolah_laporan_history")
    yield "Adiwiyata", "Pengelolaan sampah", "lingkungan bank sampah daur ulang", url_for(
        "adiwiyata.sekolah_adiwiyata_feed", category="pengelolaan-sampah"
    )
    if not expanded:
        return
    yield "Buku Tamu", "Rekap harian kunjungan Sudin", "per hari tanggal", url_for(
        "daftar_tamu.sekolah_riwayat_harian")
    for kind, name in (("sudin", "Sudin"), ("umum", "instansi pemerintah lainnya")):
        yield "Buku Tamu", f"Riwayat kunjungan {name}", "sudindik" if kind == "sudin" else "", url_for(
            "daftar_tamu.sekolah_riwayat", guest_scope=kind)
    yield "Buku Tamu", "Rekap harian instansi pemerintah", "riwayat kunjungan per hari tanggal", url_for(
        "daftar_tamu.sekolah_riwayat_harian", guest_scope="umum")
    for status, label in _VISIT_STATUS.items():
        yield "Buku Tamu", f"Kunjungan umum · {label}", "web publik riwayat " + status, url_for(
            "daftar_tamu.sekolah_public_web", public_status=status)
        yield "Buku Tamu", f"Kunjungan Sudin · {label}", "riwayat " + status, url_for(
            "daftar_tamu.sekolah_riwayat", guest_scope="sudin", status=status)
    if monev_access:
        yield "MONEV", "Vendor dan penyedia", "penyedia rekanan toko tambah vendor bos bop", url_for("monev_bos.sekolah_vendors")
        for status, label in (("verified", "Terverifikasi"), ("pending", "Menunggu"), ("rejected", "Ditolak")):
            yield "MONEV", f"Vendor · {label}", "penyedia rekanan " + status, url_for(
                "monev_bos.sekolah_vendors", status=status)
        yield "MONEV", "Dokumentasi kegiatan sekolah", "galeri foto postingan bos bop", url_for(
            "monev_bos.school_posts_profile", school_user_id=user_id)


_VISIT_STATUS = {"approved": "Disetujui", "pending": "Menunggu verifikasi", "rejected": "Ditolak"}


def _monev_pages(cur, params, terms):
    cur.execute("""
        SELECT p.id, p.year, p.tw, r.id
        FROM monev_bos_periods p
        LEFT JOIN monev_bos_reports r ON r.period_id=p.id AND r.school_id=%(user)s
        WHERE p.is_active AND (%(tw)s IS NULL OR p.tw=%(tw)s)
          AND (%(year)s IS NULL OR p.year=%(year)s)
        ORDER BY p.year DESC, p.tw ASC
    """, params)
    years = set()
    for period_id, year, tw, report_id in cur.fetchall():
        period = f"TW {tw} · {year}"
        years.add(year)
        if report_id:
            for fund in ("BOS", "BOP"):
                if params["fund"] and fund != params["fund"]:
                    continue
                yield (f"Kegiatan {fund} · {period}", "daftar kegiatan realisasi belanja transaksi laporan dana input triwulan",
                       url_for("monev_bos.sekolah_activities", period_id=period_id, fund_source=fund))
            if not params["fund"] or set(terms) & {"ringkasan", "saldo", "sumber"}:
                yield f"Ringkasan dana · {period}", "pilih sumber dana saldo", url_for(
                    "monev_bos.sekolah_funds", period_id=period_id)
        if not report_id or not params["fund"] or set(terms) & {"penerimaan", "anggaran", "total"}:
            yield (f"Penerimaan dana · {period}", "input total anggaran isi laporan bos bop",
                   url_for("monev_bos.sekolah_report_form", period_id=period_id))
    if not params["tw"] and not params["fund"]:
        for year in sorted(years, reverse=True):
            yield f"Dasbor MONEV {year}", "dashboard rekap tahunan", url_for("monev_bos.sekolah_dashboard", year=year)


# Each source returns title, detail, searchable text, date and URL parameters.
# Filter ownership before matching. Only return the small projection needed for links.
_SOURCES = {
    "PANBERSS": f"""
        WITH finals AS (
            SELECT id, score_scale_max FROM portal_assessments
            WHERE school_id=%(school)s AND status IN ('submitted','verified')
        ), scores AS (
            SELECT sc.school_room_id, a.id, AVG({_score_pct_sql("sc.score", "a.score_scale_max")}) AS score
            FROM finals a JOIN portal_assessment_scores sc ON sc.assessment_id=a.id
            GROUP BY sc.school_room_id, a.id
        ), averages AS (
            SELECT school_room_id, ROUND(AVG(score), 1) AS score, COUNT(score) AS n
            FROM scores GROUP BY school_room_id
        ), photos AS (
            SELECT DISTINCT ON (p.school_room_id) p.school_room_id, p.photo_path
            FROM finals a JOIN portal_assessment_photos p ON p.assessment_id=a.id
            WHERE NULLIF(BTRIM(p.photo_path), '') IS NOT NULL
            ORDER BY p.school_room_id, COALESCE(p.captured_at, p.created_at) DESC NULLS LAST, p.photo_path
        )
        SELECT r.name, 'Ruangan', 'konfigurasi ruang', NULL::timestamp,
               'room', r.id, json_build_object('score', av.score, 'n', av.n, 'photo', ph.photo_path)
        FROM portal_school_rooms sr JOIN portal_rooms r ON r.id=sr.room_id
        LEFT JOIN averages av ON av.school_room_id=sr.id
        LEFT JOIN photos ph ON ph.school_room_id=sr.id
        WHERE sr.school_id=%(school)s
        UNION ALL
        SELECT concat_ws(' · ', ticket_code, room_name_snapshot), status, 'tindak lanjut tiket',
               updated_at, 'ticket', id, NULL::json
        FROM portal_room_follow_up_tickets WHERE school_id=%(school)s
        ORDER BY 4 DESC NULLS LAST, 1
    """,
    "Buku Tamu": """
        SELECT coalesce(guest_name, 'Tamu'), concat_ws(' · ', scope, purpose), status, visit_at,
               scope, id, 1 + (row_number() OVER
                  (PARTITION BY scope ORDER BY visit_at DESC, id DESC, guest_name) - 1) / 10,
               json_build_object('photo', CASE WHEN status='approved' THEN photo_path END, 'n', 1)
        FROM (
            SELECT t.id, t.visit_at, t.purpose, t.status, t.photo_path,
                   CASE WHEN g.guest_type='umum' THEN 'umum' ELSE 'sudin' END AS scope,
                   CASE WHEN g.guest_type='umum' THEN gg.full_name ELSE u.full_name END AS guest_name
            FROM daftar_tamu_transactions t
            JOIN daftar_tamu_transaction_guests g ON g.transaction_id=t.id
            LEFT JOIN dashboard_users u ON u.id=g.user_id
            LEFT JOIN daftar_tamu_general_guests gg ON gg.id=g.general_guest_id
            WHERE t.school_id=%(school)s
              AND (CASE WHEN g.guest_type='umum' THEN gg.id ELSE u.id END) IS NOT NULL
        ) visits
        UNION ALL
        SELECT coalesce((SELECT string_agg(g.full_name, ', ' ORDER BY g.full_name)
                         FROM daftar_tamu_general_transaction_guests g WHERE g.transaction_id=t.id),
                         'Tamu umum'), concat_ws(' · ', 'Tamu umum', t.purpose), t.status, t.visit_at,
               'web', t.id, 1 + (row_number() OVER (ORDER BY t.visit_at DESC, t.id DESC)-1)/5,
               json_build_object('n', (SELECT count(*) FROM daftar_tamu_general_transaction_guests g
                                       WHERE g.transaction_id=t.id))
        FROM daftar_tamu_general_transactions t WHERE t.school_id=%(school)s
        ORDER BY 4 DESC NULLS LAST, 6 DESC, 1
    """,
    "Hospitality": """
        SELECT concat(r.rating, ' bintang'), coalesce(nullif(r.comment,''), 'Ulasan tamu umum'),
               'rating ulasan tamu umum', r.completed_at, 'review', r.id, json_build_object('score', r.rating)
        FROM hospitality_guestbook_reviews r
        WHERE r.school_id=%(school)s AND NOT coalesce(r.is_deleted,false)
          AND r.status='completed' AND r.rating IS NOT NULL
        UNION ALL
        SELECT coalesce(u.full_name, 'Penilaian'), 'Penilaian Hospitality', a.status,
               a.created_at, 'assessment', a.id, NULL::json
        FROM (SELECT id, staff_id, status, created_at FROM hospitality_assessments
              WHERE school_id=%(school)s AND NOT coalesce(is_deleted,false)
              ORDER BY created_at DESC LIMIT 100) a
        LEFT JOIN dashboard_users u ON u.id=a.staff_id
        ORDER BY 4 DESC NULLS LAST
    """,
    "Laporan": """
        SELECT f.title, 'Formulir', f.description, f.created_at, 'form', f.id, NULL::json
        FROM laporan_forms f
        WHERE f.is_active AND f.status='published' AND f.target_audience='sekolah'
        AND (f.target_scope='all' OR (f.target_scope='jenjang' AND f.target_jenjang=%(level)s)
          OR (f.target_scope='specific' AND EXISTS (
              SELECT 1 FROM laporan_form_targets t WHERE t.form_id=f.id AND t.school_id=%(school)s)))
        UNION ALL
        SELECT f.title, 'Riwayat pengiriman', 'jawaban terkirim', s.submitted_at, 'submission', s.id, NULL::json
        FROM laporan_submissions s JOIN laporan_forms f ON f.id=s.form_id
        WHERE s.school_id=%(school)s AND s.status='submitted'
        ORDER BY 4 DESC NULLS LAST
    """,
    "Adiwiyata": """
        SELECT coalesce(nullif(description,''),'Dokumentasi'), replace(category,'-',' '),
               'lingkungan', created_at, 'post', id, category, NULL::json
        FROM portal_adiwiyata_posts WHERE school_id=%(school)s ORDER BY created_at DESC
    """,
    "MONEV": """
        SELECT a.activity_name, concat_ws(' · ', a.fund_source, concat('TW ',p.tw,' ',p.year),
               a.activity_code, a.vendor_name), concat_ws(' ', 'kegiatan transaksi', a.item_name,
               a.bku_number,a.account_code,a.status),
               NULL, 'activity', a.id, p.id, a.fund_source,
               json_build_object('amount', a.realized_amount::text, 'status', a.status,
                                 'year', p.year, 'quarter', p.tw)
        FROM monev_bos_reports r JOIN monev_bos_periods p ON p.id=r.period_id
        JOIN monev_bos_activities a ON a.report_id=r.id
        WHERE r.school_id=%(user)s AND p.is_active
          AND (%(tw)s IS NULL OR p.tw=%(tw)s)
          AND (%(year)s IS NULL OR p.year=%(year)s)
          AND (%(fund)s IS NULL OR a.fund_source=%(fund)s)
        ORDER BY p.year DESC,p.tw DESC,a.id DESC
    """,
    "TOA": """
        SELECT d.student_name, d.assessment_title, d.student_identifier, d.submitted_at,
               'result', d.public_id,
               json_build_object('score', ROUND(d.score * 100.0 / NULLIF(d.max_score,0), 1),
                                 'raw', d.score, 'max', d.max_score)
        FROM dashboard_toa_results d
        JOIN portal_schools s ON s.npsn=d.school_npsn
        JOIN dashboard_users u ON u.school_id=s.id
        WHERE s.id=%(school)s AND s.active AND trim(s.npsn)<>''
          AND u.id=%(user)s AND u.role='sekolah' AND coalesce(u.account_status,'approved')='approved'
        ORDER BY d.submitted_at DESC NULLS LAST
    """,
}


def _link(kind, key, *extra):
    if kind == "room":
        return url_for("portal.sekolah_rooms", room=key)
    if kind == "ticket":
        return url_for("portal.follow_up_detail", follow_up_id=key)
    if kind == "web":
        return url_for("daftar_tamu.sekolah_public_web", public_page=extra[0], _anchor=f"visit-{key}")
    if kind in ("sudin", "umum"):
        return url_for("daftar_tamu.sekolah_riwayat", guest_scope=kind, page=extra[0], _anchor=f"visit-{key}")
    if kind == "review":
        return url_for("hospitality.guestbook_review_detail", review_id=key)
    if kind == "assessment":
        return url_for("hospitality.school_home", _anchor=f"assessment-{key}")
    if kind == "form":
        return url_for("laporan.sekolah_laporan_fill", form_id=key)
    if kind == "submission":
        return url_for("laporan.sekolah_laporan_detail", submission_id=key)
    if kind == "post":
        return url_for("adiwiyata.sekolah_adiwiyata_feed", category=extra[0], _anchor=f"post-{key}")
    if kind == "activity":
        return url_for("monev_bos.sekolah_activities", period_id=extra[0], fund_source=extra[1],
                       _anchor=f"activity-{key}")
    if kind == "result":
        return url_for("toa.result", public_id=key)
    raise ValueError("Unknown search result")


def _number(value):
    rounded = Decimal(str(value)).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)
    return str(rounded).removesuffix(".0").replace(".", ",")


def _rupiah(value):
    label = f"{Decimal(value):,.2f}".removesuffix(".00")
    return "Rp" + label.translate(str.maketrans(".,", ",."))


def _matches(rows, group, terms, intent, stars):
    matches = []
    for title, detail, keywords, timestamp, *target, meta in rows:
        meta = meta or {}
        kind = target[0]
        local = to_jakarta(timestamp)
        day = local.date() if isinstance(local, datetime) else local
        when = format_indonesian_date(day) if day else ""
        if intent:
            if intent.start and (not day or not intent.start <= day <= intent.end):
                continue
            if intent.guest_type and kind != intent.guest_type:
                continue
            if intent.statuses and meta.get("status", keywords) not in intent.statuses:
                continue
            if group in ("PANBERSS", "TOA", "Hospitality"):
                value = meta.get("score")
                if value is None or not intent.accepts_score(Decimal(str(value))):
                    continue
            if group == "Laporan" and kind != "submission":
                continue
        if group == "Hospitality" and stars and title != f"{stars} bintang":
            continue

        if group == "Buku Tamu":
            status = _VISIT_STATUS.get(keywords, "")
            keywords = f"kunjungan {keywords} {status}"
            if kind == "umum":
                detail = detail.replace("umum", "Instansi", 1)
            if kind == "sudin":
                detail = detail.replace("sudin", "Sudin", 1)
            detail = f"{status} · {detail}" if status else detail
        elif kind == "activity":
            state = ACTIVITY_STATUS.get(meta["status"], meta["status"])
            keywords += f" {state}"
        elif kind == "room":
            keywords += " ruangan"
            if meta.get("score") is not None:
                detail = f"Nilai {_number(meta['score'])} · {meta['n']} penilaian final"
        elif kind == "result" and meta.get("score") is not None:
            detail = f"{_number(meta['score'])}% · {detail}"

        rank = relevance(terms, title, f"{group} {detail} {keywords} {when}")
        if rank is None:
            continue
        if kind == "activity":
            amount = _rupiah(meta["amount"]) if meta["amount"] is not None else "Belum ada nominal"
            detail = f"{amount} · {state} · {detail}"
        description = " · ".join(filter(None, [str(detail or "")[:130], when]))
        matches.append((rank, dict(group=group, title=str(title)[:120], detail=description,
                                   target=target, meta=meta)))
    if intent and intent.latest and matches:
        first = matches[0][1]["target"]
        return [(rank, item) for rank, item in matches if item["target"][1] == first[1]
                and (item["target"][0] == "web") == (first[0] == "web")]
    if intent and intent.order:
        matches.sort(key=lambda pair: pair[1]["meta"]["score"], reverse=intent.order == "tertinggi")
    else:
        matches.sort(key=lambda pair: pair[0])
    return matches


def _period_breakdown(items, intent):
    breakdown = {}
    for item in items:
        _, _, period_id, fund = item["target"]
        meta = item["meta"]
        key = (meta["year"], meta["quarter"], period_id, fund)
        breakdown.setdefault(key, []).append(meta["amount"])
    rows = []
    for (year, tw, period_id, fund), amounts in sorted(breakdown.items(), key=lambda x: (-x[0][0], x[0][1], x[0][3])):
        href = url_for("monev_bos.sekolah_activities", period_id=period_id, fund_source=fund,
                       status=intent.statuses[0] if intent.statuses else None)
        rows.append(dict(label=f"{fund} · TW {tw} {year}", count=len(amounts), href=href,
                         amount=_rupiah(sum(map(Decimal, amounts))) if None not in amounts else "Belum lengkap"))
    return rows


def _answer(intent, matches, filters):
    """Summarise all matches, never just the visible page."""
    items = [item for _, item in matches]
    group = intent.group
    context = [intent.label()]
    breakdown = []
    if group == "MONEV":
        context.append(filters["fund"] or "BOS + BOP")
        if filters["tw"]:
            context.append(f"TW {filters['tw']}")
        context.append(str(filters["year"] or "Semua tahun"))
        context.append(ACTIVITY_STATUS[intent.statuses[0]] if intent.statuses else "Semua status")
        if not items:
            title = "Tidak ada kegiatan yang cocok"
        else:
            amounts = [item["meta"]["amount"] for item in items]
            title = ("Realisasi " + _rupiah(sum(map(Decimal, amounts)))
                     if None not in amounts else "Nominal belum lengkap")
            breakdown = _period_breakdown(items, intent)
            periods = sorted({(item["meta"]["year"], item["meta"]["quarter"]) for item in items})
            context.append(f"{len(items)} kegiatan")
            if not filters["tw"] and filters["year"]:
                context.append("TW " + ", ".join(str(tw) for _, tw in periods))
        context.append("Periode aktif")
    elif group == "Buku Tamu":
        # One Sudin transaction may have several guests. Public visits use a separate ID space.
        visits = {(item["target"][0] == "web", item["target"][1]) for item in items}
        guests = sum(item["meta"]["n"] for item in items)
        title = f"{len(visits)} kunjungan · {guests} tamu tercatat"
        if intent.latest:
            context.append("Kunjungan terakhir")
        context.append({"web": "Tamu umum", "sudin": "Sudin", "umum": "Instansi"}.get(intent.guest_type))
        context.append(_VISIT_STATUS[intent.statuses[0]] if intent.statuses else "Semua status")
    elif group in ("PANBERSS", "TOA", "Hospitality"):
        noun = {"PANBERSS": "ruangan", "TOA": "hasil TOA", "Hospitality": "ulasan tamu umum"}[group]
        title = f"{len(items)} {noun}"
        if items:
            scores = [Decimal(str(item["meta"]["score"])) for item in items]
            suffix = {"TOA": "%", "Hospitality": " bintang"}.get(group, "")
            if intent.order:
                context.append(title)
                title = f"{items[0]['title']} · {_number(scores[0])}{suffix}"
            else:
                title += f" · Rata-rata {_number(sum(scores) / len(scores))}{suffix}"
        if group == "PANBERSS":
            context.append("Rata-rata final per ruangan")
        elif group == "TOA":
            context.append("Persentase nilai per pengerjaan")
    else:
        title = f"{len(items)} " + ("laporan terkirim" if group == "Laporan" else "postingan")
    return dict(title=title, detail=" · ".join(filter(None, context)), group=group, breakdown=breakdown)


def _quick_actions(text, school, meta):
    if not school.get("npsn") or not set(text.split()) & {"salin", "link", "qr", "unduh", "cetak", "png", "pdf"}:
        return []
    from dashboard.daftar_tamu.routes import school_guestbook_url

    actions = []
    words = text.split()
    url = school_guestbook_url(school["npsn"])
    qr = meta.get("guestbook_qr") or {}
    ready = isinstance(qr, dict) and qr.get("png_base64") and qr.get("url") == url
    options = [
        ("copy", "Salin link Buku Tamu", "publik umum"),
        ("qr", "Tampilkan kode QR Buku Tamu", "buka lihat publik umum"),
    ]
    if ready:
        options.extend([
            ("png", "Unduh QR Buku Tamu", "kode png gambar"),
            ("pdf", "Unduh QR Buku Tamu PDF", "kode cetak a4"),
        ])
    else:
        options.append(("qr", "Siapkan QR Buku Tamu", "kode unduh png pdf cetak"))
    for action, title, synonyms in options:
        rank = relevance(words, title, synonyms)
        if rank is not None:
            if not any(item["action"] == action for _, item in actions):
                actions.append((rank - 10, dict(group="Buku Tamu", title=title, action=action, detail="Aksi cepat")))
    return actions


def search_school(query, scope, school, user_id, meta, cards, page=1):
    text = expand_aliases(normalize(canonical_query(query[:100])))
    text = re.sub(r"\b(?:buka|cari|halaman|menu|lihat)\b", " ", text)
    if not set(text.split()) & {"vendor", "penyedia", "rekanan"}:
        text = re.sub(r"\bterverifikasi\b", "disetujui", text)
    text = re.sub(r"\bmtk\b", "matematika", text)
    text = re.sub(r"\bbahasa indonesia\b", "b indonesia", text)
    text = re.sub(r"\bpanbers\b", "panberss", text)
    text = re.sub(r"\b(bos|bop|monev)(20\d{2})\b", r"\1 \2", text)
    text = re.sub(r"\b(?:try out|tryout)\b", "toa", text)
    text = " ".join(text.split())
    rating = re.search(r"\b(?:bintang|rating)\s*([1-5])\b|\b([1-5])\s*bintang\b", text)
    stars = int(rating[1] or rating[2]) if rating else None
    if stars:
        text = text[:rating.start()] + f"{stars} bintang" + text[rating.end():]
    words = text.split()
    intent = parse_intent(text, scope)
    if intent and intent.error:
        return dict(items=[], total=0, unavailable=[], message=intent.error)
    filters = _monev_filters(" ".join(intent.terms) if intent and intent.group == "MONEV" else text)
    monev_access = not any(c.get("requires_headmaster") for c in cards)
    period_search = filters["tw"] is not None
    monev_only = period_search or "monev" in words
    fund_query = bool({"bos", "bop"} & set(words))
    if period_search and filters["tw"] not in range(1, 5):
        return dict(items=[], total=0, unavailable=[], message="Pilih triwulan 1 sampai 4.")
    if not monev_access and (monev_only or (intent and intent.group == "MONEV")):
        return dict(items=[], total=0, unavailable=[], message="Lengkapi data kepala sekolah untuk mengakses MONEV.")

    results, unavailable = [], []
    answer = None
    if scope in ("", "Buku Tamu"):
        results.extend(_quick_actions(text, school, meta))
    params = {"school": school["id"], "user": user_id, "level": school.get("jenjang") or "", **filters}

    def add_page(group, title, aliases, href, terms=words, *, fuzzy=False, priority=0):
        if scope and scope not in ("Menu", group):
            return
        if monev_only and group != "MONEV":
            return
        rank = relevance(terms, title, f"{group} {aliases}", fuzzy=fuzzy)
        if rank is not None:
            results.append((priority + rank, dict(group=group, title=title, detail="", href=href, is_page=True)))

    if not period_search and not intent:
        for group, title, aliases, href in _shortcuts(cards, school, meta, user_id, bool(words or scope), monev_access):
            add_page(group, title, aliases, href, fuzzy=True)

    if stars and not intent:
        add_page("Hospitality", f"Ulasan tamu umum · {stars} bintang", "rating pelayanan",
                 url_for("hospitality.guestbook_review_dashboard", review_status="completed", rating=stars),
                 priority=-6)

    if len("".join(words)) >= 2 or scope in _SOURCES or (scope == "Menu" and not words):
        for group, sql in _SOURCES.items():
            if scope and scope != group and not (scope == "Menu" and group in ("MONEV", "TOA")):
                continue
            if monev_only and group != "MONEV":
                continue
            if intent and group != intent.group:
                continue
            terms = intent.terms if intent else words
            if group == "MONEV":
                if not monev_access:
                    continue
                # SQL has already constrained the period and the source of funds.
                terms = _FUND.sub(" ", _YEAR.sub(" ", _QUARTER.sub(" ", " ".join(terms)))).split()
            try:
                with get_cursor() as cur:
                    if not intent and group == "MONEV" and (monev_only or fund_query or scope == group or not words or
                                             set(words) & {"dana", "kegiatan", "anggaran", "penerimaan", "realisasi",
                                                           "saldo", "belanja", "transaksi", "dasbor", "triwulan"}):
                        for title, aliases, href in _monev_pages(cur, params, terms):
                            specific = period_search or (fund_query and filters["year"])
                            add_page(group, title, aliases, href, terms, priority=-6 if specific else 0)
                    if group == "MONEV" and scope == "Menu":
                        continue
                    if scope == "Menu" and group == "TOA":
                        sql = "SELECT DISTINCT assessment_title FROM (" + sql + ") AS packages"
                    cur.execute(sql, params)
                    rows = cur.fetchall()
            except Exception:
                current_app.logger.exception("Pencarian %s gagal", group)
                unavailable.append(group)
                continue
            if group == "TOA" and not intent:
                package_col = 0 if scope == "Menu" else 1
                for package in sorted({r[package_col] for r in rows if r[package_col]}):
                    add_page(group, package, "paket ujian hasil siswa nilai arsip",
                             url_for("toa.archive", paket=package))
                if scope == "Menu":
                    continue
            matches = _matches(rows, group, terms, intent, stars)
            if intent:
                answer = _answer(intent, matches, filters)
            for i, (rank, item) in enumerate(matches):
                # Interleave services only for general searches.
                priority = i if intent else rank + (i // 4) * 6
                results.append((priority, item))
    # Keep the most useful destinations above individual transactions, but
    # let records appear on page one even for broad queries like "monev".
    results.sort(key=lambda entry: entry[0])
    pages, records, other = [], [], []
    for rank, item in results:
        if not item.get("is_page") and not item.get("action"):
            records.append(item)
        elif rank < 5 and len(pages) < 5:
            pages.append(item)
        else:
            other.append(item)
    results = pages + records[:5] + other + records[5:]
    start = (max(1, page) - 1) * 15
    items = results[start:start + 15]
    for item in items:
        if "target" in item:
            item["href"] = _link(*item.pop("target"))
            path = item.pop("meta").get("photo")
            if path and not path.startswith(("https:", "http:")):
                from dashboard.daftar_tamu.routes import _build_photo_thumb_url
                item["thumb"] = _build_photo_thumb_url(path, width=120)
    return dict(items=items, total=len(results), unavailable=unavailable, answer=answer)
