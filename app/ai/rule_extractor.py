import re
import unicodedata
from typing import Optional

from app.config import KeywordsConfig
from app.models.tender import (
    CategoryCode,
    OpportunityType,
    RawArticle,
    ScoreBreakdown,
    TenderAIResult,
)

PROVINCE_MAP = {
    "tp.hcm": "TP.HCM",
    "hồ chí minh": "TP.HCM",
    "bình dương": "Bình Dương",
    "đồng nai": "Đồng Nai",
    "bà rịa": "Bà Rịa - Vũng Tàu",
    "vũng tàu": "Bà Rịa - Vũng Tàu",
    "tây ninh": "Tây Ninh",
    "bình phước": "Bình Phước",
    "long an": "Long An",
    "tiền giang": "Tiền Giang",
    "bến tre": "Bến Tre",
    "trà vinh": "Trà Vinh",
    "vĩnh long": "Vĩnh Long",
    "đồng tháp": "Đồng Tháp",
    "an giang": "An Giang",
    "kiên giang": "Kiên Giang",
    "cần thơ": "Cần Thơ",
    "hậu giang": "Hậu Giang",
    "sóc trăng": "Sóc Trăng",
    "bạc liêu": "Bạc Liêu",
    "cà mau": "Cà Mau",
}

DEADLINE_PATTERNS = [
    # VD: "trước 17h00 ngày 25/11/2026", "14 giờ 00 phút, ngày 27 tháng 11 năm 2026", "09:30 ngày 25.11.2026"
    re.compile(
        r"(?:hạn|trước|đến|chậm nhất|đóng thầu|nộp hồ sơ|nộp báo giá|thời điểm đóng thầu|hạn cuối)[^.\n]{0,50}?"
        r"(\d{1,2})\s*(?:giờ|[h:])\s*(\d{2})?\s*(?:phút)?[,\s]*(?:ngày)?\s*"
        r"(\d{1,2})(?:[/-]|\.|(?:\s*tháng\s*))(\d{1,2})(?:[/-]|\.|(?:\s*năm\s*))(\d{4})",
        re.IGNORECASE,
    ),
    # VD: "trước ngày 25/11/2026", "ngày 27 tháng 11 năm 2026", "27.11.2026"
    re.compile(
        r"(?:hạn|trước|đến|chậm nhất|đóng thầu|nộp hồ sơ|nộp báo giá|thời điểm đóng thầu|hạn cuối)[^.\n]{0,50}?"
        r"(\d{1,2})(?:[/-]|\.|(?:\s*tháng\s*))(\d{1,2})(?:[/-]|\.|(?:\s*năm\s*))(\d{4})",
        re.IGNORECASE,
    ),
]

BUDGET_PATTERN = re.compile(
    r"(?:giá gói thầu|dự toán|kinh phí|giá trị|tổng mức)[^.\n]{0,30}?:\s*"
    r"([\d.,]+\s*(?:đồng|vnđ|vnd|triệu|tỷ)[^.\n]{0,15})",
    re.IGNORECASE,
)

INVESTOR_PATTERN = re.compile(
    r"(?:chủ đầu tư|bên mời thầu|đơn vị mời)\s*:\s*([^\n]{5,120})",
    re.IGNORECASE,
)

PUBLISHED_DATE_PATTERN = re.compile(
    r"(\d{1,2})(?:[/-]|\.|(?:\s*tháng\s*))(\d{1,2})(?:[/-]|\.|(?:\s*năm\s*))(\d{4})(?:\s+(\d{1,2})\s*(?:giờ|[h:])\s*(\d{2}))?",
    re.IGNORECASE,
)

ISO_DATE_PATTERN = re.compile(
    r"(\d{4})-(\d{2})-(\d{2})(?:[T\s](\d{2}):(\d{2})(?::(\d{2}))?)?"
)


def _extract_published_date(raw_date: Optional[str], text: str) -> Optional[str]:
    if raw_date:
        m_iso = ISO_DATE_PATTERN.search(raw_date)
        if m_iso:
            yyyy, mo, dd = int(m_iso.group(1)), int(m_iso.group(2)), int(m_iso.group(3))
            hh = int(m_iso.group(4)) if m_iso.group(4) else 0
            mm = int(m_iso.group(5)) if m_iso.group(5) else 0
            if 1 <= mo <= 12 and 1 <= dd <= 31:
                return f"{yyyy:04d}-{mo:02d}-{dd:02d}T{hh:02d}:{mm:02d}:00"

    for source in [raw_date or "", text[:800]]:
        m = PUBLISHED_DATE_PATTERN.search(source)
        if m:
            dd, mo, yyyy = int(m.group(1)), int(m.group(2)), int(m.group(3))
            hh = int(m.group(4)) if m.group(4) else 0
            mm = int(m.group(5)) if m.group(5) else 0
            if 1 <= mo <= 12 and 1 <= dd <= 31 and 0 <= hh <= 23 and 0 <= mm <= 59:
                if m.group(4):
                    return f"{yyyy:04d}-{mo:02d}-{dd:02d}T{hh:02d}:{mm:02d}:00"
                return f"{yyyy:04d}-{mo:02d}-{dd:02d}T00:00:00"
    return None


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").lower()


def _extract_closing_date(text: str) -> Optional[str]:
    m_time = DEADLINE_PATTERNS[0].search(text)
    if m_time:
        hh = int(m_time.group(1))
        mm = int(m_time.group(2) or 0)
        dd, mo, yyyy = int(m_time.group(3)), int(m_time.group(4)), int(m_time.group(5))
        if 1 <= mo <= 12 and 1 <= dd <= 31 and 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{yyyy:04d}-{mo:02d}-{dd:02d}T{hh:02d}:{mm:02d}:00"

    m_date = DEADLINE_PATTERNS[1].search(text)
    if m_date:
        dd, mo, yyyy = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
        if 1 <= mo <= 12 and 1 <= dd <= 31:
            return f"{yyyy:04d}-{mo:02d}-{dd:02d}T17:00:00"
    return None


def _extract_categories(norm_body: str, keywords_cfg: KeywordsConfig) -> list[CategoryCode]:
    cats: list[CategoryCode] = []
    valid_codes = {"DTM", "GPMT", "WATER", "AIR", "CLIMATE", "ENV_GENERAL"}
    for code, kw_list in keywords_cfg.domain_keywords.items():
        if code in valid_codes and any(_norm(kw) in norm_body for kw in kw_list):
            cats.append(code)  # type: ignore[arg-type]
    return cats or ["ENV_GENERAL"]


def _detect_opportunity_type(norm_body: str) -> OpportunityType:
    if any(k in norm_body for k in ("kế hoạch lựa chọn nhà thầu", "khlcnt")):
        return "PROCUREMENT_PLAN"
    if any(k in norm_body for k in ("chào giá", "báo giá", "mời quan tâm")):
        return "REQUEST_FOR_QUOTATION"
    if any(k in norm_body for k in ("mời thầu", "tbmt", "hồ sơ mời thầu")):
        return "INVITATION_TO_BID"
    return "OTHER"


def _extract_location(norm_body: str, default_region: str) -> str:
    for kw, label in PROVINCE_MAP.items():
        if kw in norm_body:
            return label
    return default_region


def _extract_evidence(text: str) -> list[str]:
    lines = [ln.strip() for ln in text.splitlines() if len(ln.strip()) > 20]
    for ln in lines:
        low = ln.lower()
        if any(k in low for k in ("hạn", "báo giá", "mời thầu", "tư vấn", "môi trường")):
            return [ln[:240]]
    return [lines[0][:240]] if lines else []


class RuleBasedExtractor:
    """Trích xuất & chấm điểm gói thầu hoàn toàn bằng Regex + Quy tắc (không cần LLM)."""

    def __init__(self, keywords_cfg: KeywordsConfig) -> None:
        self.keywords_cfg = keywords_cfg

    def extract(self, article: RawArticle) -> TenderAIResult:
        full_text = f"{article.title}\n{article.html_text}"
        norm_body = _norm(full_text)

        categories = _extract_categories(norm_body, self.keywords_cfg)
        opp_type = _detect_opportunity_type(norm_body)
        closing_date = _extract_closing_date(full_text)
        published_date = _extract_published_date(article.published_date_raw, full_text)
        location = _extract_location(norm_body, article.region)

        budget_match = BUDGET_PATTERN.search(full_text)
        budget = budget_match.group(1).strip() if budget_match else None

        inv_match = INVESTOR_PATTERN.search(full_text)
        investor = inv_match.group(1).strip() if inv_match else article.source_name

        # Heuristic chấm điểm 5 tiêu chí
        domain_fit = 26 if any(c in ("DTM", "GPMT", "WATER") for c in categories) else 20
        technical_fit = 22 if any(k in norm_body for k in ("tư vấn", "lập", "báo cáo")) else 14
        capacity_fit = 16
        feasibility = 13 if opp_type in ("INVITATION_TO_BID", "REQUEST_FOR_QUOTATION") else 9
        data_reliability = 8 if closing_date else 4

        breakdown = ScoreBreakdown(
            domain_fit=domain_fit,
            technical_fit=technical_fit,
            capacity_fit=capacity_fit,
            feasibility=feasibility,
            data_reliability=data_reliability,
        )

        verification_status = "VERIFIED_OPEN" if closing_date else "INSUFFICIENT_DATA"
        if "quan trắc" in norm_body and any(
            k in norm_body for k in ("đtm", "đánh giá tác động", "giấy phép môi trường", "gpmt")
        ):
            verification_status = "NEEDS_REVIEW"

        return TenderAIResult(
            tender_name=article.title.strip(),
            project_name=None,
            category=categories,
            opportunity_type=opp_type,
            investor=investor,
            location=location,
            budget=budget,
            published_date=published_date,
            closing_date=closing_date,
            expertise=list(categories),
            source_url=article.url,
            document_urls=article.document_urls,
            evidence=_extract_evidence(article.html_text),
            is_excluded=False,
            exclusion_reason=None,
            score_breakdown=breakdown,
            relevance_score=breakdown.total(),
            ai_explanation="[Chế độ Quy tắc] Bóc tách tự động theo từ khóa chuyên môn & biểu mẫu.",
            verification_status=verification_status,  # type: ignore[arg-type]
        )
