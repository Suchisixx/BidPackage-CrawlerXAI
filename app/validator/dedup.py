import hashlib
import re
import unicodedata

from app.models.tender import TenderMasterRecord


def _strip_accents(text: str) -> str:
    text = unicodedata.normalize("NFD", text or "")
    text = text.replace("đ", "d").replace("Đ", "D")
    return "".join(ch for ch in text if unicodedata.category(ch) != "Mn")


def normalize_for_fingerprint(text: str | None) -> str:
    """Chuẩn hóa chuỗi tiếng Việt: bỏ dấu, bỏ tiền tố Mã TBMT/KHLCNT, lowercase, chỉ giữ chữ và số."""
    if not text:
        return ""
    clean = _strip_accents(text).lower()
    # Bỏ tiền tố mã thông báo mời thầu / KHLCNT (VD: IB2600612727-00, PL2600409937)
    clean = re.sub(r"^(?:ib|pl|tbmt|khlcnt)\s*\d{6,14}(?:-\d+)?[\s:-]*", "", clean)
    clean = re.sub(r"[^a-z0-9]+", " ", clean).strip()
    return clean


def compute_fingerprint(tender_name: str | None, investor: str | None) -> str:
    """Tạo mã định danh chống trùng lặp từ Tên gói thầu + Chủ đầu tư."""
    norm_name = normalize_for_fingerprint(tender_name)
    norm_inv = normalize_for_fingerprint(investor)
    raw_key = f"{norm_name}|{norm_inv}"
    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]


def merge_two_records(
    existing: TenderMasterRecord, incoming: TenderMasterRecord
) -> TenderMasterRecord:
    """
    Gộp 2 bản ghi trùng fingerprint_hash:
    - Giữ bản ghi từ nguồn có priority nhỏ hơn (Ưu tiên 1 > 2 > 3).
    - Nếu cùng priority, giữ bản mới hơn nhưng bảo toàn ghi chú thủ công (`etc_notes`).
    - Bổ sung URL nguồn phụ vào `additional_urls`.
    """
    if incoming.source_priority < existing.source_priority:
        primary, secondary = incoming.model_copy(deep=True), existing
    else:
        primary, secondary = existing.model_copy(deep=True), incoming

    urls: list[str] = []
    for u in [
        *primary.additional_urls,
        secondary.source_url,
        *secondary.additional_urls,
    ]:
        if u and u != primary.source_url and u not in urls:
            urls.append(u)
    primary.additional_urls = urls

    # Gộp document_urls không trùng lặp
    doc_urls = list(primary.document_urls)
    for d in secondary.document_urls:
        if d and d not in doc_urls:
            doc_urls.append(d)
    primary.document_urls = doc_urls

    # Bảo toàn ghi chú thủ công của nhân viên ETC
    if existing.etc_notes and not primary.etc_notes:
        primary.etc_notes = existing.etc_notes

    return primary


def deduplicate_records(
    records: list[TenderMasterRecord],
) -> tuple[list[TenderMasterRecord], int]:
    """Khử trùng lặp danh sách bản ghi, trả về (danh_sách_duy_nhất, số_lượng_gộp)."""
    by_fp: dict[str, TenderMasterRecord] = {}
    merged_count = 0
    for rec in records:
        fp = rec.fingerprint_hash
        if fp in by_fp:
            by_fp[fp] = merge_two_records(by_fp[fp], rec)
            merged_count += 1
        else:
            by_fp[fp] = rec
    return list(by_fp.values()), merged_count
