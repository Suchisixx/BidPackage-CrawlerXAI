from app.models.tender import ScoreBreakdown, TenderAIResult
from app.validator.business_rules import evaluate_business_rules


def _sample_ai_result(**overrides) -> TenderAIResult:
    base = dict(
        tender_name="Tư vấn lập báo cáo ĐTM dự án Nhà máy nước",
        category=["DTM"],
        opportunity_type="REQUEST_FOR_QUOTATION",
        investor="SAWACO",
        location="TP.HCM",
        closing_date="2026-12-01T17:00:00",
        source_url="https://sawaco.com.vn/1",
        score_breakdown=ScoreBreakdown(
            domain_fit=28,
            technical_fit=22,
            capacity_fit=18,
            feasibility=13,
            data_reliability=9,
        ),
        relevance_score=90,
        verification_status="VERIFIED_OPEN",
        is_excluded=False,
    )
    base.update(overrides)
    return TenderAIResult(**base)


def test_rule_approves_high_score_south_tender():
    res = _sample_ai_result()
    out = evaluate_business_rules(res, source_region="TP.HCM")
    assert out.approval_decision == "DUYỆT"
    assert out.is_excluded is False


def test_rule_protects_dtm_with_monitoring_from_exclusion():
    res = _sample_ai_result(
        tender_name="Tư vấn lập ĐTM có kèm quan trắc môi trường nền",
        is_excluded=True,
        verification_status="EXCLUDED",
    )
    out = evaluate_business_rules(res, source_region="TP.HCM")
    assert out.is_excluded is False
    assert out.verification_status == "NEEDS_REVIEW"
    assert out.approval_decision == "XEM XÉT"


def test_rule_flags_missing_closing_date():
    res = _sample_ai_result(closing_date=None)
    out = evaluate_business_rules(res, source_region="TP.HCM")
    assert out.approval_decision == "THIẾU DỮ LIỆU"
    assert out.verification_status == "INSUFFICIENT_DATA"


def test_rule_warns_non_south_location():
    res = _sample_ai_result(location="Hà Nội")
    out = evaluate_business_rules(res, source_region="Miền Bắc")
    assert out.approval_decision == "XEM XÉT"
    assert any("Miền Nam" in n for n in out.notes)
