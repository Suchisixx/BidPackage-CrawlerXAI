import re
import unicodedata
from typing import Optional

from app.config import KeywordsConfig
from app.constants.regions import PROVINCE_MAP
from app.crawler.prefilter import _strip_accents, match_keyword
from app.models.tender import (
    CategoryCode,
    OpportunityType,
    RawArticle,
    ScoreBreakdown,
    TenderAIResult,
)

DEADLINE_PATTERNS = [
    # VD: "trước 17h00 ngày 25/11/2026", "14 giờ 00 phút, ngày 27 tháng 11 năm 2026", "09:30 ngày 25.11.2026"
    re.compile(
        r"(?:hạn|trước|đến|chậm nhất|đóng thầu|nộp hồ sơ|nộp báo giá|thời điểm đóng thầu|hạn cuối)[^.\n]{0,50}?"
        r"(\d{1,2})\s*(?:giờ|[h:])\s*(\d{2})?\s*(?:phút)?[,\s]*(?:ngày)?\s*"
        r"(\d{1,2})(?:[/-]|\.|(?:\s*tháng\s*))(\d{1,2})(?:[/-]|\.|(?:\s*năm\s*))(\d{4})",
        re.IGNORECASE,
    ),
    # VD: "trước 27/11/2026 14:00", "hạn nộp hồ sơ thầu trước ngày 27/11/2026 14h30" (ngày + giờ)
    re.compile(
        r"(?:hạn|trước|đến|chậm nhất|đóng thầu|nộp hồ sơ|nộp báo giá|thời điểm đóng thầu|hạn cuối)[^.\n]{0,50}?"
        r"(\d{1,2})(?:[/-]|\.|(?:\s*tháng\s*))(\d{1,2})(?:[/-]|\.|(?:\s*năm\s*))(\d{4})"
        r"[,\s]+(\d{1,2})\s*(?:giờ|[h:])\s*(\d{2})?",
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


def _norm(text: str) -> str:
    return unicodedata.normalize("NFC", text or "").lower()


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


def _extract_closing_date(text: str) -> Optional[str]:
    # Ưu tiên dạng giờ + ngày
    m_time_first = DEADLINE_PATTERNS[0].search(text)
    if m_time_first:
        hh = int(m_time_first.group(1))
        mm = int(m_time_first.group(2) or 0)
        dd, mo, yyyy = int(m_time_first.group(3)), int(m_time_first.group(4)), int(m_time_first.group(5))
        if 1 <= mo <= 12 and 1 <= dd <= 31 and 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{yyyy:04d}-{mo:02d}-{dd:02d}T{hh:02d}:{mm:02d}:00"

    # Dạng ngày + giờ (VD: "trước 27/11/2026 14:00")
    m_date_first = DEADLINE_PATTERNS[1].search(text)
    if m_date_first:
        dd, mo, yyyy = int(m_date_first.group(1)), int(m_date_first.group(2)), int(m_date_first.group(3))
        hh = int(m_date_first.group(4))
        mm = int(m_date_first.group(5) or 0)
        if 1 <= mo <= 12 and 1 <= dd <= 31 and 0 <= hh <= 23 and 0 <= mm <= 59:
            return f"{yyyy:04d}-{mo:02d}-{dd:02d}T{hh:02d}:{mm:02d}:00"

    # Chỉ có ngày -> mặc định 17:00:00
    m_date = DEADLINE_PATTERNS[2].search(text)
    if m_date:
        dd, mo, yyyy = int(m_date.group(1)), int(m_date.group(2)), int(m_date.group(3))
        if 1 <= mo <= 12 and 1 <= dd <= 31:
            return f"{yyyy:04d}-{mo:02d}-{dd:02d}T17:00:00"
    return None


def _extract_categories(norm_title: str, norm_body: str, keywords_cfg: KeywordsConfig) -> tuple[list[CategoryCode], bool]:
    """Trả về (danh_sách_lĩnh_vực, có_khớp_trong_tiêu_đề_không)."""
    valid_codes = {"DTM", "GPMT", "WATER", "AIR", "CLIMATE", "ENV_GENERAL"}
    unaccent_title = _strip_accents(norm_title)
    unaccent_body = _strip_accents(norm_body)
    title_cats: list[CategoryCode] = []
    body_cats: list[CategoryCode] = []
    for code, kw_list in keywords_cfg.domain_keywords.items():
        if code not in valid_codes:
            continue
        if any(match_keyword(kw, norm_title, unaccent_title) for kw in kw_list):
            title_cats.append(code)  # type: ignore[arg-type]
        elif any(match_keyword(kw, norm_body, unaccent_body) for kw in kw_list):
            body_cats.append(code)  # type: ignore[arg-type]

    if title_cats:
        combined = title_cats + [c for c in body_cats if c not in title_cats]
        return combined, True
    if body_cats:
        return body_cats, False
    return ["ENV_GENERAL"], False


def _detect_opportunity_type(norm_body: str, bid_form: Optional[str] = None) -> OpportunityType:
    if any(k in norm_body for k in ("kế hoạch lựa chọn nhà thầu", "khlcnt")):
        return "PROCUREMENT_PLAN"
    if any(k in norm_body for k in ("chào giá", "báo giá", "mời quan tâm")):
        return "REQUEST_FOR_QUOTATION"
    if bid_form or any(k in norm_body for k in ("mời thầu", "tbmt", "hồ sơ mời thầu")):
        return "INVITATION_TO_BID"
    return "OTHER"


def _extract_location(norm_body: str, default_region: str, structured_locs: list[str]) -> str:
    if structured_locs:
        return ", ".join(structured_locs)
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


def _classify_package_nature(
    norm_title: str,
    norm_body: str,
    keywords_cfg: KeywordsConfig,
) -> tuple[str, list[str]]:
    """
    Phân loại tính chất gói thầu: TU_VAN vs NON_CONSULTING (xây lắp / mua sắm / cung cấp thiết bị - hóa chất).
    Từ khóa trong tên gói (norm_title) quyết định chính.
    """
    neg_kws = [_norm(k) for k in keywords_cfg.negative_title_keywords]
    cons_kws = [_norm(k) for k in keywords_cfg.consulting_markers]
    if not cons_kws:
        cons_kws = ["tư vấn", "lập báo cáo", "lập hồ sơ", "đề án", "lập đtm", "lập gpmt"]

    title_neg = [k for k in neg_kws if k in norm_title]
    title_cons = [k for k in cons_kws if k in norm_title]
    body_cons = [k for k in cons_kws if k in norm_body]

    if title_neg and not title_cons:
        # Gói thi công / xây lắp / mua sắm thiết bị / hóa chất không phải tư vấn
        return "NON_CONSULTING", title_neg
    if title_cons:
        return "TU_VAN", title_cons
    if body_cons and not title_neg:
        return "TU_VAN_PARTIAL", body_cons
    return "UNCLEAR", []


class RuleBasedExtractor:
    """Trích xuất & chấm điểm gói thầu hoàn toàn bằng Regex + Quy tắc (không cần LLM)."""

    def __init__(self, keywords_cfg: KeywordsConfig) -> None:
        self.keywords_cfg = keywords_cfg

    def extract(self, article: RawArticle) -> TenderAIResult:
        full_text = f"{article.title}\n{article.html_text}"
        norm_title = _norm(article.title)
        norm_body = _norm(full_text)

        categories, domain_in_title = _extract_categories(norm_title, norm_body, self.keywords_cfg)
        opp_type = _detect_opportunity_type(norm_body, article.bid_form)

        # Ưu tiên trường có cấu trúc (VD: từ API Mua sắm công), chỉ fallback Regex khi thiếu
        closing_date = article.closing_date or _extract_closing_date(full_text)
        published_date = article.published_date or _extract_published_date(
            article.published_date_raw, full_text
        )
        location = _extract_location(norm_body, article.region, article.locations)

        budget = article.budget
        if not budget:
            budget_match = BUDGET_PATTERN.search(full_text)
            budget = budget_match.group(1).strip() if budget_match else None

        investor = article.investor
        if not investor:
            inv_match = INVESTOR_PATTERN.search(full_text)
            investor = inv_match.group(1).strip() if inv_match else article.source_name

        # Chấm điểm theo đúng thang 30 / 25 / 20 / 15 / 10 để ngưỡng 70 / 50 phân tách rõ ràng
        nature, matched_markers = _classify_package_nature(norm_title, norm_body, self.keywords_cfg)

        is_excluded = False
        exclusion_reason: Optional[str] = None

        if nature == "NON_CONSULTING":
            # Gói thi công / xây lắp / mua sắm hóa chất / thiết bị -> điểm rất thấp (< 50) & loại
            domain_fit = 10 if domain_in_title else 6
            technical_fit = 2
            capacity_fit = 6
            feasibility = 6
            is_excluded = True
            exclusion_reason = (
                f"Không phải gói tư vấn (chứa từ khóa thi công/mua sắm: {', '.join(matched_markers[:3])})."
            )
        else:
            # 1. Phù hợp lĩnh vực (0 - 30đ): từ khóa ở tiêu đề cao hơn ở mô tả
            if domain_in_title:
                domain_fit = 28 if any(c in ("DTM", "GPMT", "WATER", "AIR", "CLIMATE") for c in categories) else 24
            else:
                domain_fit = 18 if any(c in ("DTM", "GPMT", "WATER", "AIR", "CLIMATE") for c in categories) else 14

            # 2. Phù hợp chuyên môn kỹ thuật (0 - 25đ)
            if nature == "TU_VAN":
                technical_fit = 24
            elif nature == "TU_VAN_PARTIAL":
                technical_fit = 18
            else:
                technical_fit = 10

            # 3. Khả năng đáp ứng nhân sự, năng lực (0 - 20đ)
            if "quan trắc" in norm_body and not any(
                k in norm_body for k in ("đtm", "đánh giá tác động", "giấy phép môi trường", "gpmt")
            ):
                capacity_fit = 8
            elif nature == "TU_VAN":
                capacity_fit = 18
            elif nature == "TU_VAN_PARTIAL":
                capacity_fit = 14
            else:
                capacity_fit = 10

            # 4. Tính khả thi khi tham gia (0 - 15đ)
            if opp_type in ("INVITATION_TO_BID", "REQUEST_FOR_QUOTATION"):
                feasibility = 14 if closing_date else 10
            elif opp_type == "PROCUREMENT_PLAN":
                feasibility = 9
            else:
                feasibility = 7

        # 5. Độ tin cậy thông tin (0 - 10đ)
        data_reliability = 2  # Có tiêu đề & URL nguồn
        if closing_date:
            data_reliability += 4
        if published_date:
            data_reliability += 2
        if budget or article.document_urls:
            data_reliability += 2
        data_reliability = min(10, data_reliability)

        breakdown = ScoreBreakdown(
            domain_fit=domain_fit,
            technical_fit=technical_fit,
            capacity_fit=capacity_fit,
            feasibility=feasibility,
            data_reliability=data_reliability,
        )

        if is_excluded:
            verification_status = "EXCLUDED"
        elif "quan trắc" in norm_body and any(
            k in norm_body for k in ("đtm", "đánh giá tác động", "giấy phép môi trường", "gpmt")
        ):
            verification_status = "NEEDS_REVIEW"
        elif closing_date:
            verification_status = "VERIFIED_OPEN"
        else:
            verification_status = "INSUFFICIENT_DATA"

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
            is_excluded=is_excluded,
            exclusion_reason=exclusion_reason,
            score_breakdown=breakdown,
            relevance_score=breakdown.total(),
            ai_explanation="[Chế độ Quy tắc] Bóc tách & chấm điểm theo thang 30/25/20/15/10.",
            verification_status=verification_status,  # type: ignore[arg-type]
        )
