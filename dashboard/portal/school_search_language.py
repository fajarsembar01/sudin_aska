"""Indonesian phrases supported by school search. No generated SQL or external API."""
from __future__ import annotations

import operator
import re
from calendar import monthrange
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from utils import INDONESIAN_MONTH_NAMES, current_jakarta_time, format_indonesian_date


def canonical_query(query):
    # Preserve comparisons and decimal commas before punctuation is stripped.
    for symbol, phrase in ((">=", "minimal"), ("<=", "maksimal"), ("≥", "minimal"),
                           ("≤", "maksimal"), (">", "diatas"), ("<", "dibawah")):
        query = query.replace(symbol, f" {phrase} ")
    return re.sub(r"(?<=\d)[.,](\d)(?!\d)", r" koma \1", query)


def expand_aliases(text):
    text = re.sub(r"\b(\d{1,3}) ke bawah\b", r"maksimal \1", text)
    text = re.sub(r"\b(\d{1,3}) ke atas\b", r"minimal \1", text)
    text = re.sub(r"\bpaling rendah\b(?! \d)", "terendah", text)
    text = re.sub(r"\bpaling tinggi\b(?! \d)", "tertinggi", text)
    for pattern, replacement in (
        (r"wc|kamar mandi|jamban", "toilet"),
        (r"perpus", "perpustakaan"), (r"keseluruhan|seluruh", "semua"),
        (r"rata2|rerata", "rata rata"), (r"totalnya|jumlahnya", "total"),
        (r"berapakah", "berapa"), (r"siapakah", "siapa"),
        (r"ruangannya", "ruangan"), (r"skornya|nilainya", "nilai"),
        (r"mushola|musala|mushalla|masjid", "musholla"),
        (r"wifi", "wi fi"),
        (r"ruang tu", "ruang tata usaha"),
        (r"pengunjung|berkunjung|mengunjungi|bertamu|datang", "kunjungan"),
        (r"sudindik", "sudin"), (r"review", "ulasan"),
        (r"triwulan ke", "triwulan"),
        (r"direvisi|perlu diperbaiki|belum sesuai", "revisi"),
        (r"minggu yang lalu", "minggu lalu"), (r"skor akhir", "skor"),
        (r"kopi link|copy", "salin"), (r"download", "unduh"),
        (r"tautan", "link"), (r"barcode|qrcode", "qr"),
    ):
        text = re.sub(rf"\b(?:{pattern})\b", replacement, text)
    return " ".join(text.split())


_MONTHS = {v.lower(): k for k, v in INDONESIAN_MONTH_NAMES.items()}
_DATE = re.compile(r"\b(?:(\d{1,2}) )?(" + "|".join(_MONTHS) + r")(?: (20\d{2}))?\b")
_RELATIVE = re.compile(r"\b(hari ini|kemarin|(?:minggu|pekan|bulan|tahun) (?:ini|lalu|kemarin)|\d{1,3} hari terakhir)\b")
_COMPARE = re.compile(
    r"\b(di ?bawah|kurang dari|lebih kecil dari|di ?atas|lebih dari|lebih besar dari|"
    r"maksimal|paling tinggi|minimal|setidaknya|paling rendah|sama dengan) (\d{1,3})(?: koma (\d))?\b"
)
_OPERATORS = {"<": operator.lt, ">": operator.gt, "≤": operator.le, "≥": operator.ge, "=": operator.eq}
ACTIVITY_STATUS = {"valid": "Sesuai", "invalid": "Revisi", "pending": "Pending", "in_review": "Dalam pemeriksaan"}


def _window(phrase, today):
    unit = phrase.split()[0]
    previous = not phrase.endswith("ini")
    if unit in ("minggu", "pekan"):
        start = today - timedelta(days=today.weekday() + 7 * previous)
        return start, start + timedelta(days=6)
    if unit == "bulan":
        first = today.replace(day=1)
        if previous:
            first = (first - timedelta(days=1)).replace(day=1)
        return first, first.replace(day=monthrange(first.year, first.month)[1])
    if unit == "tahun":
        year = today.year - previous
        return date(year, 1, 1), date(year, 12, 31)
    if unit.isdigit():
        return today - timedelta(days=max(0, int(unit) - 1)), today
    day = today - timedelta(days=previous)
    return day, day


@dataclass
class Intent:
    group: str
    terms: list[str]
    start: date | None = None
    end: date | None = None
    statuses: tuple[str, ...] = ()
    guest_type: str = ""
    comparison: str = ""
    limit: Decimal | None = None
    order: str = ""
    latest: bool = False
    count: bool = False
    error: str = ""

    def accepts_score(self, value):
        return value is not None and (not self.comparison or _OPERATORS[self.comparison](value, self.limit))

    def label(self):
        labels = []
        if self.start:
            labels.append(format_indonesian_date(self.start))
            if self.end != self.start:
                labels[-1] += " – " + format_indonesian_date(self.end)
        if self.comparison:
            labels.append(f"{self.comparison} {self.limit}".replace(".", ","))
        if self.order:
            labels.append(self.order.capitalize())
        return " · ".join(labels)


def parse_intent(text, scope, *, today=None):
    """Only consume words when the question has a supported, unambiguous subject."""
    if scope == "Menu":
        return None
    words = set(text.split())
    if words & {"monev", "bos", "bop", "realisasi", "revisi", "triwulan", "tw"} or re.search(r"\btw\d", text):
        group = "MONEV"
    elif words & {"toa", "siswa", "murid", "ujian"}:
        group = "TOA"
    elif words & {"hospitality", "ulasan", "pelayanan", "rating", "bintang"}:
        group = "Hospitality"
    elif words & {"tamu", "kunjungan", "sudin"}:
        group = "Buku Tamu"
    elif words & {"ruang", "ruangan", "panberss", "toilet", "kelas", "kebersihan", "perpustakaan"}:
        group = "PANBERSS"
    elif "kegiatan" in words:
        group = "MONEV"
    elif "laporan" in words:
        group = "Laporan"
    elif "adiwiyata" in words:
        group = "Adiwiyata"
    else:
        group = scope
    if not group or (scope and scope != group):
        return None

    intent = Intent(group, [], count=bool(words & {"berapa", "jumlah", "total", "banyak"}))
    today = today or current_jakarta_time().date()
    relative, explicit = _RELATIVE.search(text), _DATE.search(text)
    if relative:
        intent.start, intent.end = _window(relative[0], today)
        text = _RELATIVE.sub("", text, count=1)
    elif explicit:
        day, month, year = explicit.groups()
        month, year = _MONTHS[month], int(year or today.year)
        try:
            intent.start = date(year, month, int(day or 1))
            intent.end = intent.start if day else date(year, month, monthrange(year, month)[1])
        except ValueError:
            intent.error = "Tanggal tidak valid. Periksa hari dan bulan."
            return intent
        text = _DATE.sub("", text, count=1)
    elif group not in ("MONEV", "PANBERSS") and (year := re.search(r"\b(?:tahun )?(20\d\d)\b", text)):
        intent.start, intent.end = date(int(year[1]), 1, 1), date(int(year[1]), 12, 31)
        text = text.replace(year[0], "", 1)

    generic = {"siapa", "saja", "apa", "yang", "dengan", "di", "pada", "untuk", "dari", "dan",
               "berapa", "jumlah", "banyak", "total", "semua", "daftar", "ada", "sekolah",
               "tolong", "tampilkan", "sebutkan", "selama", "tanggal", "bulan", "per", "data"}
    if group == "MONEV":
        if "vendor" in words and not words.intersection({"kegiatan", "realisasi", "transaksi"}):
            return None
        if words & {"revisi", "invalid", "perbaikan"} or "tidak sesuai" in text:
            intent.statuses = ("invalid",)
        elif words & {"pending", "menunggu"} or "belum diperiksa" in text:
            intent.statuses = ("pending", "in_review")
        elif words & {"sesuai", "valid"}:
            intent.statuses = ("valid",)
        if not (intent.statuses or intent.count or intent.start or words & {"realisasi", "belanja", "pengeluaran"}):
            return None
        if intent.start and relative and relative[0].startswith("tahun"):
            text += " " + str(intent.start.year)
            intent.start = intent.end = None
        if intent.start:
            intent.error = "Realisasi tersedia per triwulan atau tahun. Coba “realisasi BOS TW 1”."
        generic.update("monev realisasi dana kegiatan belanja transaksi pengeluaran rupiah nominal anggaran perlu harus "
                       "direvisi revisi perbaikan invalid pending belum diperiksa menunggu sesuai valid tidak status".split())
        if not intent.statuses and "realisasi" not in words and words & {"anggaran", "penerimaan", "saldo", "sisa"}:
            return None
    elif group == "Buku Tamu":
        intent.latest = bool(words & {"terbaru", "terakhir"}) and not relative
        if not (intent.start or intent.count or intent.latest or "siapa" in words):
            return None
        if "sudin" in words:
            intent.guest_type = "sudin"
        elif "umum" in words:
            intent.guest_type = "web"
        elif "instansi" in words:
            intent.guest_type = "umum"
        if "belum disetujui" in text or "belum verifikasi" in text:
            intent.statuses = ("pending",)
        elif "disetujui" in words:
            intent.statuses = ("approved",)
        elif "ditolak" in words:
            intent.statuses = ("rejected",)
        elif words & {"pending", "menunggu"}:
            intent.statuses = ("pending",)
        generic.update("buku tamu kunjungan sudin umum instansi pemerintah lainnya disetujui ditolak menunggu pending belum verifikasi orang ke riwayat rekap harian terakhir terbaru".split())
    elif group in ("PANBERSS", "TOA", "Hospitality"):
        comparison = _COMPARE.search(text)
        if comparison:
            op, number, fraction = comparison.groups()
            if op in ("maksimal", "paling tinggi"):
                intent.comparison = "≤"
            elif op in ("minimal", "paling rendah", "setidaknya"):
                intent.comparison = "≥"
            elif op == "sama dengan":
                intent.comparison = "="
            else:
                intent.comparison = "<" if re.search("bawah|kurang|kecil", op) else ">"
            intent.limit = Decimal(number + "." + fraction if fraction else number)
            text = _COMPARE.sub("", text, count=1)
        if words & {"tertinggi", "terbaik"}:
            intent.order = "tertinggi"
        elif words & {"terendah", "terburuk"}:
            intent.order = "terendah"
        if not (intent.start or intent.count or intent.order or comparison or
                words & {"nilai", "skor", "rata", "kebersihan", "penilaian", "toilet"}):
            return None
        if group == "PANBERSS" and intent.start:
            intent.error = "Nilai ruangan memakai seluruh penilaian final. Coba “nilai ruangan di bawah 80”."
        generic.update("nilai skor rata penilaian tertinggi terbaik terendah terburuk persen paling hasil".split())
        if group == "PANBERSS":
            generic.update("panberss ruang ruangan kebersihan final".split())
        elif group == "TOA":
            generic.update("toa ujian siswa murid".split())
        else:
            generic.update("hospitality ulasan rating pelayanan tamu umum bintang".split())
            if exact := re.search(r"\b([1-5]) bintang\b", text):
                generic.add(exact[1])
    elif not intent.start:
        return None
    intent.terms = [word for word in text.split() if word not in generic]
    return intent
