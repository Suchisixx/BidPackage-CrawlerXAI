from app.ai.rule_extractor import RuleBasedExtractor
from app.config import SourceConfig, load_keywords_config
from app.crawler.playwright_crawler import parse_muasamcong_item
from app.models.tender import RawArticle
from app.validator.business_rules import evaluate_business_rules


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
    assert res.relevance_score >= 70
    assert res.is_excluded is False


def test_rule_extractor_excludes_construction_and_procurement_packages():
    cfg = load_keywords_config()
    extractor = RuleBasedExtractor(cfg)

    non_consulting_titles = [
        "Thi công hệ thống xử lý nước thải KCN X",
        "Mua sắm hóa chất xử lý nước thải năm 2026",
        "Cung cấp thiết bị thoát nước đô thị",
    ]
    for title in non_consulting_titles:
        art = RawArticle(
            source_id="SRC_NAT_MSC",
            source_name="Mua sắm công",
            priority=1,
            region="TP.HCM",
            title=title,
            url="https://muasamcong.mof.gov.vn/1",
            html_text=f"Thông báo mời thầu: {title}. Hạn nộp trước ngày 30/12/2026 14:00.",
            closing_date="2026-12-30T14:00:00",
        )
        res = extractor.extract(art)
        assert res.relevance_score < 50, f"{title} không được đạt >= 50đ (đang là {res.relevance_score})"
        assert res.is_excluded is True
        outcome = evaluate_business_rules(res, source_region="TP.HCM", raw_text=art.html_text)
        assert outcome.approval_decision == "LOẠI"


def test_muasamcong_preserves_exact_closing_hour_and_date_first_regex():
    cfg = load_keywords_config()
    extractor = RuleBasedExtractor(cfg)
    src = SourceConfig(
        id="SRC_NAT_MSC",
        name="Mạng đấu thầu Quốc gia",
        group="GROUP_1_OFFICIAL",
        priority=1,
        region="Miền Nam",
        base_url="https://muasamcong.mof.gov.vn",
        fetcher_type="playwright_api",
    )
    item = {
        "id": "abc-123",
        "notifyId": "abc-123",
        "bidName": ["Tư vấn lập báo cáo ĐTM dự án Nhà máy nước"],
        "investorName": "SAWACO",
        "locations": [{"provName": "Thành phố Hồ Chí Minh"}],
        "bidCloseDate": "2026-11-27T14:00:00",
        "publicDate": "2026-11-17T09:15:00",
        "bidPrice": [500000000.0],
        "notifyNo": "IB2600612727",
        "notifyVersion": "00",
        "bidForm": "DTRR",
    }
    art = parse_muasamcong_item(item, src)
    assert art is not None
    assert art.closing_date == "2026-11-27T14:00:00"
    res = extractor.extract(art)
    assert res.closing_date == "2026-11-27T14:00:00"
    assert res.published_date == "2026-11-17T09:15:00"

    # Kiểm tra regex ngày + giờ
    art_regex = RawArticle(
        source_id="SRC_1",
        source_name="Nguồn 1",
        priority=1,
        region="TP.HCM",
        title="Mời chào giá tư vấn lập GPMT",
        url="https://example.com/2",
        html_text="Thời điểm đóng thầu: ngày 27/11/2026 14:30.",
    )
    res_regex = extractor.extract(art_regex)
    assert res_regex.closing_date == "2026-11-27T14:30:00"
