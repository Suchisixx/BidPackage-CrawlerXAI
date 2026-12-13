import unicodedata
from dataclasses import dataclass, field

from app.models.tender import ApprovalDecision, TenderAIResult

# Danh sách tỉnh/TP khu vực Miền Nam (Đông Nam Bộ + ĐBSCL)
SOUTH_VIETNAM_KEYWORDS = (
    "tp.hcm",
    "tp hcm",
    "hồ chí minh",
    "bình dương",
    "đồng nai",
    "bà rịa",
    "vũng tàu",
    "tây ninh",
    "bình phước",
    "long an",
    "tiền giang",
    "bến tre",
    "trà vinh",
    "vĩnh long",
    "đồng tháp",
    "an giang",
    "kiên giang",
    "cần thơ",
    "hậu giang",
    "sóc trăng",
    "bạc liêu",
    "cà mau",
    "miền nam",
    "đồng bằng sông cửu long",
    "đbscl",
    "đông nam bộ",
)

CONSULTING_CORE_MARKERS = (
    "đtm",
    "đánh giá tác động môi trường",
    "gpmt",
    "giấy phép môi trường",
    "đề án bảo vệ môi trường",
    "vận hành thử nghiệm",
)


@dataclass
class ApprovalOutcome:
    approval_decision: ApprovalDecision
    verification_status: str
    is_excluded: bool
    exclusion_reason: str | None
    notes: list[str] = field(default_factory=list)


def _norm(text: str | None) -> str:
    return unicodedata.normalize("NFC", text or "").lower()


def _is_south_region(location: str | None, source_region: str) -> bool:
    combined = f"{_norm(location)} {_norm(source_region)}"
    if not combined.strip():
        return True
    return any(kw in combined for kw in SOUTH_VIETNAM_KEYWORDS)


def evaluate_business_rules(
    ai_result: TenderAIResult,
    source_region: str = "Miền Nam",
    raw_text: str = "",
) -> ApprovalOutcome:
    """
    Bộ quy tắc hậu kiểm (Rule-based Validator) kết hợp với kết quả Gemini:
    1. Kiểm tra quy tắc quan trắc (thuần quan trắc/PTN -> LOẠI; kết hợp ĐTM/GPMT -> XEM XÉT).
    2. Kiểm tra thiếu dữ liệu cốt lõi (tên gói thầu, hạn đóng thầu).
    3. Kiểm tra phạm vi khu vực Miền Nam.
    4. Xác định quyết định duyệt cuối cùng dựa trên điểm relevance_score và trạng thái.
    """
    notes: list[str] = []
    is_excluded = ai_result.is_excluded
    exclusion_reason = ai_result.exclusion_reason
    verification_status = ai_result.verification_status

    text_check = _norm(
        f"{ai_result.tender_name or ''} {ai_result.ai_explanation} {raw_text}"
    )

    # Rule 1: Bảo vệ gói ĐTM/GPMT có kèm quan trắc khỏi bị loại nhầm
    has_monitoring = "quan trắc" in text_check
    has_consulting_core = any(m in text_check for m in CONSULTING_CORE_MARKERS)
    if has_monitoring and has_consulting_core and is_excluded:
        is_excluded = False
        exclusion_reason = None
        verification_status = "NEEDS_REVIEW"
        notes.append(
            "Rule override: Gói tư vấn ĐTM/GPMT có kèm quan trắc, giữ lại để nhân viên ETC xem xét."
        )
    elif has_monitoring and not has_consulting_core and not is_excluded:
        if any(k in text_check for k in ("vilas", "phòng thí nghiệm", "định kỳ", "mua sắm thiết bị")):
            is_excluded = True
            exclusion_reason = exclusion_reason or "Thuần quan trắc định kỳ / PTN VILAS / thiết bị quan trắc."
            verification_status = "EXCLUDED"
            notes.append("Rule exclude: Phát hiện thuần quan trắc/PTN/thiết bị.")

    if is_excluded or verification_status == "EXCLUDED":
        return ApprovalOutcome(
            approval_decision="LOẠI",
            verification_status="EXCLUDED",
            is_excluded=True,
            exclusion_reason=exclusion_reason or "Bị loại theo quy tắc nghiệp vụ ETC.",
            notes=notes,
        )

    # Rule 2: Kiểm tra khu vực Miền Nam
    in_south = _is_south_region(ai_result.location, source_region)
    if not in_south:
        notes.append(
            f"Cảnh báo khu vực: '{ai_result.location}' có thể nằm ngoài Miền Nam."
        )
        verification_status = "NEEDS_REVIEW"

    # Rule 3: Kiểm tra dữ liệu cốt lõi
    if not ai_result.tender_name or not ai_result.closing_date:
        missing = []
        if not ai_result.tender_name:
            missing.append("tên gói thầu")
        if not ai_result.closing_date:
            missing.append("hạn đóng thầu")
        notes.append(f"Thiếu thông tin bắt buộc: {', '.join(missing)}.")
        return ApprovalOutcome(
            approval_decision="THIẾU DỮ LIỆU",
            verification_status="INSUFFICIENT_DATA",
            is_excluded=False,
            exclusion_reason=None,
            notes=notes,
        )

    # Rule 4: Duyệt theo ngưỡng điểm & trạng thái xác minh
    score = ai_result.score_breakdown.total()
    if score >= 70 and verification_status == "VERIFIED_OPEN" and in_south:
        decision: ApprovalDecision = "DUYỆT"
    elif score >= 50:
        decision = "XEM XÉT"
        if verification_status == "VERIFIED_OPEN" and score < 70:
            notes.append(f"Điểm phù hợp trung bình ({score}/100), cần xem xét thêm.")
    else:
        decision = "LOẠI"
        notes.append(f"Điểm phù hợp thấp ({score}/100 < 50).")

    return ApprovalOutcome(
        approval_decision=decision,
        verification_status=verification_status,
        is_excluded=False,
        exclusion_reason=None,
        notes=notes,
    )
