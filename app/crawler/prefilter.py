import unicodedata
from dataclasses import dataclass, field

from app.config import KeywordsConfig


@dataclass
class PreFilterResult:
    passed: bool
    matched_signals: list[str] = field(default_factory=list)
    matched_domains: dict[str, list[str]] = field(default_factory=dict)
    reason: str = ""


def _normalize_text(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").lower()


def should_process_article(
    title: str,
    content: str,
    keywords_cfg: KeywordsConfig,
) -> PreFilterResult:
    """
    Bộ lọc cấp 1 trước khi gọi Gemini:
    1. Loại ngay nếu tiêu đề chứa hard_exclude_title_keywords.
    2. Phải chứa ít nhất 1 từ khóa tender_signals VÀ 1 từ khóa domain_keywords.
    """
    norm_title = _normalize_text(title)
    norm_body = _normalize_text(f"{title}\n{content}")

    for excl in keywords_cfg.hard_exclude_title_keywords:
        excl_norm = _normalize_text(excl)
        if excl_norm and excl_norm in norm_title:
            return PreFilterResult(
                passed=False,
                reason=f"Loại cứng theo tiêu đề: '{excl}'",
            )

    matched_signals = [
        sig
        for sig in keywords_cfg.tender_signals
        if _normalize_text(sig) in norm_body
    ]
    if not matched_signals:
        return PreFilterResult(
            passed=False,
            reason="Không có từ khóa tín hiệu đấu thầu/chào giá",
        )

    matched_domains: dict[str, list[str]] = {}
    for domain_code, kw_list in keywords_cfg.domain_keywords.items():
        hits = [kw for kw in kw_list if _normalize_text(kw) in norm_body]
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
