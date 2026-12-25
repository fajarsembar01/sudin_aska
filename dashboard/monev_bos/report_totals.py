"""Required school report totals and activity input progress."""
import re
from decimal import Decimal


REPORT_TOTAL_FIELDS = (
    ("bosp_amount", "bosp_receipt_amount", "Total dana BOSP", False),
    ("bop_amount", "bop_receipt_amount", "Total dana BOP", False),
    ("bosp_activity_count", "bosp_activity_count", "Total kegiatan BOSP", True),
    ("bop_activity_count", "bop_activity_count", "Total kegiatan BOP", True),
)


def parse_activity_count(raw, label):
    raw = str(raw if raw is not None else "").strip()
    if not raw:
        raise ValueError(f"{label} wajib diisi. Isi 0 jika tidak ada.")
    if not re.fullmatch(r"[0-9]+", raw) or len(raw) > 10 or int(raw) > 2147483647:
        raise ValueError(f"{label} harus berupa bilangan bulat 0–2.147.483.647.")
    return int(raw)


def parse_report_totals(form):
    values = []
    for field, _column, label, is_count in REPORT_TOTAL_FIELDS:
        raw = str(form.get(field) or "").strip()
        if not raw:
            raise ValueError(f"{label} wajib diisi. Isi 0 jika tidak ada.")
        if is_count:
            values.append(parse_activity_count(raw, label))
        else:
            if not re.fullmatch(r"(?:[0-9]+|[0-9]{1,3}(?:\.[0-9]{3})+)(?:,[0-9]{1,2})?", raw):
                raise ValueError(f"{label} harus berupa nominal rupiah yang valid dan tidak negatif.")
            value = Decimal(raw.replace(".", "").replace(",", "."))
            if value > Decimal("9999999999999.99"):
                raise ValueError(f"{label} melebihi batas nominal yang dapat disimpan.")
            values.append(value)
    return tuple(values)


def counts_as_activity(item):
    for key in ("expense_type_code", "expense_type_name"):
        value = (item.get(key) or "").strip().upper()
        if re.match(r"^STS\b", value) or value in ("SURAT TANDA SETORAN", "SURAT TANDA SETORAN (STS)"):
            return False
    return True


def activity_input_progress(report, activities):
    progress = []
    for fund, column in (("BOS", "bosp_activity_count"), ("BOP", "bop_activity_count")):
        expected = report.get(column)
        entered = sum(1 for item in activities if counts_as_activity(item) and (item.get("fund_source") or "BOS").upper() == fund)
        progress.append({"fund": fund, "expected": expected, "entered": entered,
                         "difference": entered - expected if expected is not None else None})
    return progress
