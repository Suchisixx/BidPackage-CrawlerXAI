from app.ai.rule_extractor import RuleBasedExtractor
from app.config import load_keywords_config
from app.crawler.playwright_crawler import is_south_or_unknown_location
from app.crawler.prefilter import should_process_article
from app.models.tender import RawArticle
from app.validator.dedup import compute_fingerprint


def test_is_south_or_unknown_location():
    assert is_south_or_unknown_location([{"provName": "Thành phố Hồ Chí Minh"}]) is True
    assert is_south_or_unknown_location([{"provName": "Tỉnh Vĩnh Long"}]) is True
    assert is_south_or_unknown_location([]) is True
    assert is_south_or_unknown_location([{"provName": "Thành phố Hà Nội"}]) is False
    assert is_south_or_unknown_location([{"provName": "Tỉnh Thái Nguyên"}]) is False


def test_prefilter_blocks_it_and_microbiology_noise_but_keeps_env_consulting():
    cfg = load_keywords_config()
    it_noise = should_process_article(
        "Gói thầu: Trang bị hệ thống tủ đĩa SAN cho môi trường kiểm thử",
        "Hồ sơ mời thầu thiết bị lưu trữ",
        cfg,
    )
    assert it_noise.passed is False

    bio_noise = should_process_article(
        "Gói KH3-S05: Môi trường tăng sinh, chọn lọc định tính",
        "Gói thầu mua sắm vật tư y tế",
        cfg,
    )
    assert bio_noise.passed is False

    valid = should_process_article(
        "Thư mời báo giá dịch vụ tư vấn lập hồ sơ môi trường dự án X",
        "Đề nghị báo giá trước ngày 30/11/2026",
        cfg,
    )
    assert valid.passed is True


def test_rule_extractor_parses_vietnamese_month_word_and_dot_dates():
    cfg = load_keywords_config()
    extractor = RuleBasedExtractor(cfg)
    art = RawArticle(
        source_id="SRC_TEST",
        source_name="Sở NN&MT",
        priority=1,
        region="TP.HCM",
        title="Thư mời báo giá lập hồ sơ môi trường",
        url="https://example.com/1",
        html_text=(
            "Ngày 18.11.2026\n"
            "Thời điểm đóng thầu: 14 giờ 00 phút, ngày 27 tháng 11 năm 2026."
        ),
    )
    res = extractor.extract(art)
    assert res.published_date == "2026-11-18T00:00:00"
    assert res.closing_date == "2026-11-27T14:00:00"


def test_fingerprint_strips_tbmt_prefix():
    fp1 = compute_fingerprint("IB2600612727-00 Tư vấn lập ĐTM dự án X", "Sở NN&MT")
    fp2 = compute_fingerprint("Tư vấn lập ĐTM dự án X", "Sở NN&MT")
    assert fp1 == fp2
