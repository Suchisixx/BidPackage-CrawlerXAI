from app.ai.rule_extractor import RuleBasedExtractor
from app.config import load_keywords_config
from app.models.tender import RawArticle


def test_rule_extractor_extracts_deadline_budget_and_category():
    cfg = load_keywords_config()
    extractor = RuleBasedExtractor(cfg)
    article = RawArticle(
        source_id="SRC_HCM_SNNMT",
        source_name="Sở NN&MT TP.HCM",
        priority=1,
        region="TP.HCM",
        title="Thông báo mời chào giá tư vấn lập báo cáo ĐTM dự án KCN",
        url="https://sonnmt.hochiminhcity.gov.vn/123",
        html_text=(
            "Chủ đầu tư: Ban QLDA Hạ tầng TP.HCM\n"
            "Giá gói thầu: 450.000.000 đồng\n"
            "Hạn nộp hồ sơ báo giá trước 16h30 ngày 28/11/2026.\n"
            "Phạm vi: Lập báo cáo đánh giá tác động môi trường."
        ),
        document_urls=["https://sonnmt.hochiminhcity.gov.vn/file.pdf"],
    )
    res = extractor.extract(article)
    assert "DTM" in res.category
    assert res.opportunity_type == "REQUEST_FOR_QUOTATION"
    assert res.closing_date == "2026-11-28T16:30:00"
    assert res.budget == "450.000.000 đồng"
    assert res.investor == "Ban QLDA Hạ tầng TP.HCM"
    assert res.location == "TP.HCM"
    assert res.relevance_score > 70
