import re
import unicodedata
from dataclasses import dataclass, field

from app.config import KeywordsConfig

SHORT_ABBREVIATIONS = {"đtm", "dtm", "gpmt", "đmc", "dmc", "tbmt", "khlcnt"}


@dataclass
class PreFilterResult:
    passed: bool
    matched_signals: list[str] = field(default_factory=list)
    matched_domains: dict[str, list[str]] = field(default_factory=dict)
    reason: str = ""


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").lower()


def _strip_accents(text: str) -> str:
    nfd = unicodedata.normalize("NFD", text or "")
    nfd = nfd.replace("đ", "d").replace("Đ", "D")
    return "".join(ch for ch in nfd if unicodedata.category(ch) != "Mn").lower()


def match_keyword(kw: str, norm_text: str, unaccent_text: str) -> bool:
    """
    So khớp từ khóa linh hoạt:
    - Dùng ranh giới từ cho từ viết tắt ngắn (đtm, gpmt, đmc, tbmt, khlcnt).
    - So khớp song song bản có dấu và bản đã bỏ dấu.
    """
    kw_norm = _normalize_text(kw).strip()
    if not kw_norm:
        return False
    kw_unaccent = _strip_accents(kw_norm)

    if kw_norm in SHORT_ABBREVIATIONS or len(kw_unaccent) <= 5:
        pat_norm = rf"(?<!\w){re.escape(kw_norm)}(?!\w)"
        pat_unaccent = rf"(?<!\w){re.escape(kw_unaccent)}(?!\w)"
        return bool(
            re.search(pat_norm, norm_text) or re.search(pat_unaccent, unaccent_text)
        )

    return (kw_norm in norm_text) or (kw_unaccent in unaccent_text)


def should_process_article(
    title: str,
    content: str,
    keywords_cfg: KeywordsConfig,
    skip_tender_signal: bool = False,
) -> PreFilterResult:
    """
    Bộ lọc cấp 1 trước khi gọi Gemini/Extractor:
    1. Loại ngay nếu tiêu đề chứa hard_exclude_title_keywords.
    2. Nếu skip_tender_signal=False: phải chứa ít nhất 1 từ khóa tender_signals.
    3. Phải chứa ít nhất 1 từ khóa domain_keywords (hỗ trợ có dấu & không dấu).
    """
    norm_title = _normalize_text(title)
    unaccent_title = _strip_accents(norm_title)
    norm_body = _normalize_text(f"{title}\n{content}")
    unaccent_body = _strip_accents(norm_body)

    for excl in keywords_cfg.hard_exclude_title_keywords:
        if match_keyword(excl, norm_title, unaccent_title):
            return PreFilterResult(
                passed=False,
                reason=f"Loại cứng theo tiêu đề: '{excl}'",
            )

    matched_signals: list[str] = []
    if not skip_tender_signal:
        matched_signals = [
            sig
            for sig in keywords_cfg.tender_signals
            if match_keyword(sig, norm_body, unaccent_body)
        ]
        if not matched_signals:
            return PreFilterResult(
                passed=False,
                reason="Không có từ khóa tín hiệu đấu thầu/chào giá",
            )

    matched_domains: dict[str, list[str]] = {}
    for domain_code, kw_list in keywords_cfg.domain_keywords.items():
        hits = [kw for kw in kw_list if match_keyword(kw, norm_body, unaccent_body)]
        if hits:
            matched_domains[domain_code] = hits

    if not matched_domains:
        return PreFilterResult(
            passed=False,
            matched_signals=matched_signals,
            reason="Không thuộc nhóm từ khóa chuyên môn môi trường",
        )

    return PreFilterResult(
        passed=True,
        matched_signals=matched_signals,
        matched_domains=matched_domains,
        reason="Đạt bộ lọc sơ bộ",
    )
